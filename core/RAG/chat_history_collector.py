import hashlib
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone

import redis
from redis.exceptions import LockNotOwnedError
from sqlmodel import Session, select

from db.session import engine
from models.chat import ChatMessage
from crud.chat import cleanup_chat_messages_before
from core.RAG.celery_app import celery_app
from core.RAG.tasks import (
    organize_knowledge_task,
    MAX_SOURCE_CONTENT_LENGTH,
    MAX_SOURCE_IDS,
)


logger = logging.getLogger(__name__)


# ============================================================
# 基础配置
# ============================================================

# Redis DB0：知识候选区
REDIS_URL = os.getenv(
    "REDIS_URL",
    "redis://redis:6379/0",
)

redis_client = redis.Redis.from_url(
    REDIS_URL,
    decode_responses=True,
)

# 每次从数据库最多读取的消息数
DB_SCAN_LIMIT = 1000

# 历史消息采集游标
CURSOR_KEY = (
    "dfy:knowledge:chat_history:last_processed_id"
)

# 采集任务全局锁
LOCK_KEY = (
    "dfy:knowledge:chat_history:collector_lock"
)

# 锁租约时间：120 秒
LOCK_TTL = 120

# 每 30 秒续期一次
LOCK_RENEW_INTERVAL = 30

# 任务状态记录
TASK_STATE_PREFIX = (
    "dfy:knowledge:chat_history:task:"
)

# 任务状态保留 30 天
TASK_STATE_TTL = 30 * 24 * 3600

# processing 状态超过 6 小时才允许恢复
# 防止长时间运行的 Qwen 任务被重复执行
RECOVERY_GRACE_SECONDS = 6 * 3600

# 失败任务至少等待 5 分钟再重试
FAILED_RETRY_DELAY_SECONDS = 300

# 单个批次最多自动尝试 5 次
MAX_TASK_ATTEMPTS = 5


# ============================================================
# 时间与任务状态
# ============================================================

def _now():
    return datetime.now(timezone.utc).isoformat()


def _state_key(task_id: str) -> str:
    return f"{TASK_STATE_PREFIX}{task_id}"


def _read_task_state(task_id: str):
    raw = redis_client.get(_state_key(task_id))

    if not raw:
        return None

    try:
        state = json.loads(raw)

    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError(
            f"采集任务状态 JSON 损坏：{task_id}"
        ) from exc

    if not isinstance(state, dict):
        raise ValueError(
            f"采集任务状态格式错误：{task_id}"
        )

    return state


def _write_task_state(task_id: str, state: dict):
    redis_client.set(
        _state_key(task_id),
        json.dumps(
            state,
            ensure_ascii=False,
        ),
        ex=TASK_STATE_TTL,
    )


# ============================================================
# Redis 锁与自动续期
# ============================================================

def _lock_is_valid(lock, lost_event) -> bool:
    """
    检查当前任务是否仍持有 Redis 锁。
    """

    if lost_event.is_set():
        return False

    try:
        return lock.owned()

    except Exception:
        return False


def _start_lock_heartbeat(lock):
    """
    在独立线程中定期续期 Redis 锁。

    使用 thread_local=False 创建锁，
    确保主线程和续期线程共享同一个 token。
    """

    stop_event = threading.Event()
    lost_event = threading.Event()

    def heartbeat():

        while not stop_event.wait(
            LOCK_RENEW_INTERVAL
        ):

            try:
                lock.extend(
                    LOCK_TTL,
                    replace_ttl=True,
                )

            except LockNotOwnedError:
                logger.error(
                    "历史采集锁已经丢失，停止续期。"
                )

                lost_event.set()
                break

            except Exception:
                logger.exception(
                    "历史采集锁续期失败。"
                )

                lost_event.set()
                break

    thread = threading.Thread(
        target=heartbeat,
        name="chat-history-lock-heartbeat",
        daemon=True,
    )

    thread.start()

    return stop_event, lost_event, thread


def _stop_lock_heartbeat(
    stop_event,
    thread,
):
    stop_event.set()

    thread.join(timeout=5)


# ============================================================
# 数据库读取
# ============================================================

def _load_messages_after_id(cursor: int):
    """
    根据消息 ID 增量读取历史记录。

    不调用只返回最近 31 条消息的历史接口。
    """

    with Session(engine) as session:

        statement = (
            select(ChatMessage)
            .where(ChatMessage.id > cursor)
            .order_by(ChatMessage.id.asc())
            .limit(DB_SCAN_LIMIT)
        )

        return session.exec(statement).all()


# ============================================================
# 消息转换与完整问答单元分组
# ============================================================

def _message_to_dict(message):
    """
    转换聊天记录。

    不传递 image_url 中的 Data URI，
    只保留是否包含图片的信息。
    """

    create_time = message.create_time

    return {
        "message_id": message.id,
        "role": message.role_type,
        "create_time": (
            create_time.isoformat()
            if create_time is not None
            else None
        ),
        "content": message.content or "",
        "has_image": bool(message.image_url),
    }


def _group_messages_into_turns(messages):
    """
    将连续 user 消息合并，
    与后续一条 assistant 消息组成完整分析单元。

    最后尚未得到 assistant 回复的 user 消息，
    暂时不处理。
    """

    turns = []
    pending_users = []

    for message in messages:

        role = message.role_type

        if role == "user":

            pending_users.append(message)
            continue

        if role == "assistant":

            if not pending_users:

                raise ValueError(
                    "发现没有对应用户消息的 assistant 记录："
                    f"id={message.id}"
                )

            turn_messages = (
                pending_users + [message]
            )

            turns.append([
                _message_to_dict(item)
                for item in turn_messages
            ])

            pending_users = []
            continue

        raise ValueError(
            f"发现未知消息角色："
            f"id={message.id}, role={role}"
        )

    # 不处理尚未得到回复的用户消息
    return turns


# ============================================================
# 对话序列化
# ============================================================

def _serialize_turns(turns):
    return json.dumps(
        {
            "source_description": (
                "DFY 历史聊天记录。"
                "连续的用户消息与其后对应的 assistant 回复"
                "组成一个完整分析单元。"
            ),
            "conversation_units": turns,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


# ============================================================
# 稳定任务 ID
# ============================================================

def _make_task_id(source_ids):
    """
    根据来源消息 ID 生成稳定任务 ID。

    相同来源消息始终生成相同 task_id，
    保证任务异常重试时可以识别原批次。
    """

    if not source_ids:
        raise ValueError(
            "不能使用空 source_ids 生成任务 ID"
        )

    raw = ",".join(
        str(item)
        for item in source_ids
    )

    fingerprint = hashlib.sha256(
        raw.encode("utf-8")
    ).hexdigest()[:16]

    return (
        f"chat-history-{source_ids[0]}-"
        f"{source_ids[-1]}-{fingerprint}"
    )


# ============================================================
# 批次构建
# ============================================================

def _build_batch(turns):
    """
    按知识整理任务的限制构造批次。

    不截断消息内容。
    不拆分单个完整问答单元。
    """

    selected_turns = []

    for turn in turns:

        trial_turns = (
            selected_turns + [turn]
        )

        trial_ids = [
            message["message_id"]
            for item in trial_turns
            for message in item
        ]

        trial_content = _serialize_turns(
            trial_turns
        )

        # 来源 ID 数量限制
        if len(trial_ids) > MAX_SOURCE_IDS:

            if not selected_turns:

                raise ValueError(
                    "单个完整对话单元超过来源 ID 数量限制，"
                    "不能安全拆分。"
                )

            break

        # 内容长度限制
        if len(trial_content) > MAX_SOURCE_CONTENT_LENGTH:

            if not selected_turns:

                raise ValueError(
                    "单个完整对话单元超过 source_content "
                    "长度限制，没有自动截断。"
                )

            break

        selected_turns = trial_turns

    if not selected_turns:
        return None

    source_ids = [
        message["message_id"]
        for turn in selected_turns
        for message in turn
    ]

    source_content = _serialize_turns(
        selected_turns
    )

    first_id = source_ids[0]
    last_id = source_ids[-1]

    # tasks.py 要求 processed_range 是字符串
    processed_range = (
        f"message_id:{first_id}-{last_id}"
    )

    task_id = _make_task_id(source_ids)

    return {
        "task_id": task_id,
        "source_ids": source_ids,
        "source_content": source_content,
        "processed_range": processed_range,
        "first_id": first_id,
        "last_id": last_id,
    }


# ============================================================
# 检查是否已经生成知识候选
# ============================================================

def _existing_candidate_status(
    client,
    task_id,
):
    """
    检查当前批次是否已经生成候选。

    依据 tasks.py 的实际保存结构读取：

    {
        "task_id": "...",
        "review_status": "...",
        "created_at": "...",
        "task_result": {
            "task_id": "...",
            "status": "completed"
        }
    }

    completed / partial：允许恢复游标。
    failed：不允许自动推进游标。
    """

    key = (
        f"dfy:knowledge:candidate:{task_id}"
    )

    raw = client.get(key)

    if not raw:
        return None

    try:
        candidate = json.loads(raw)

    except json.JSONDecodeError as exc:

        raise ValueError(
            f"候选记录 JSON 损坏：{task_id}"
        ) from exc

    if not isinstance(candidate, dict):

        raise ValueError(
            f"候选记录格式错误：{task_id}"
        )

    result = candidate.get("task_result")

    if not isinstance(result, dict):

        raise ValueError(
            f"候选记录缺少 task_result：{task_id}"
        )

    status = result.get("status")

    if status not in (
        "completed",
        "partial",
        "failed",
    ):

        raise ValueError(
            f"候选记录状态异常：{task_id}"
        )

    if result.get("task_id") != task_id:

        raise ValueError(
            f"候选记录 task_id 不一致：{task_id}"
        )

    return status


# ============================================================
# 恢复已完成任务
# ============================================================

def _recover_completed_batch(
    task_id,
    batch,
    cursor,
):
    """
    候选已经成功保存，但采集游标尚未更新时，
    直接恢复游标，不重复调用 Qwen。
    """

    last_id = int(batch["last_id"])

    _write_task_state(
        task_id,
        {
            "status": "completed",
            "task_id": task_id,
            "first_id": batch["first_id"],
            "last_id": last_id,
            "recovered": True,
            "completed_at": _now(),
        },
    )

    redis_client.set(
        CURSOR_KEY,
        max(cursor, last_id),
    )

    logger.info(
        "已恢复完成批次：%s，游标：%s",
        task_id,
        last_id,
    )

    return {
        "status": "completed",
        "reason": "recovered_completed_batch",
        "task_id": task_id,
        "cursor": last_id,
    }


# ============================================================
# Celery 历史采集任务
# ============================================================

@celery_app.task(
    bind=True,
    name=(
        "core.RAG.chat_history_collector."
        "collect_chat_history_batch"
    ),
    max_retries=0,
)
def collect_chat_history_batch(self):
    """
    历史聊天记录自动采集任务。

    工作流程：

    1. 获取 Redis 全局锁。
    2. 自动续期锁。
    3. 根据游标增量读取聊天记录。
    4. 将消息组合成完整问答单元。
    5. 按任务限制构造批次。
    6. 检查是否已经生成候选。
    7. 调用本地 Qwen 知识管理员。
    8. 保存任务完成状态。
    9. 推进采集游标。

    不删除历史消息。
    不修改正式知识库。
    不执行候选知识的新增、修改或删除。
    """

    # --------------------------------------------------------
    # 1. 获取 Redis 锁
    # --------------------------------------------------------

    lock = redis_client.lock(
        LOCK_KEY,
        timeout=LOCK_TTL,
        blocking=False,
        thread_local=False,
    )

    if not lock.acquire(blocking=False):

        logger.info(
            "已有历史采集任务运行，本次跳过。"
        )

        return {
            "status": "skipped",
            "reason": "another_collector_is_running",
        }

    stop_event = None
    heartbeat_thread = None
    lost_event = threading.Event()

    task_id = None
    batch = None

    # --------------------------------------------------------
    # 2. 启动锁续期线程
    # --------------------------------------------------------

    try:

        (
            stop_event,
            lost_event,
            heartbeat_thread,
        ) = _start_lock_heartbeat(lock)

        # ----------------------------------------------------
        # 3. 获取当前游标
        # ----------------------------------------------------

        cursor = int(
            redis_client.get(CURSOR_KEY) or 0
        )

        logger.info(
            "开始采集历史消息，当前游标：%s",
            cursor,
        )

        # ----------------------------------------------------
        # 4. 增量读取数据库
        # ----------------------------------------------------

        messages = _load_messages_after_id(
            cursor
        )

        if not messages:

            return {
                "status": "completed",
                "reason": "no_new_messages",
                "cursor": cursor,
            }

        # ----------------------------------------------------
        # 5. 组合完整问答单元
        # ----------------------------------------------------

        turns = _group_messages_into_turns(
            messages
        )

        if not turns:

            return {
                "status": "skipped",
                "reason": (
                    "no_complete_conversation_units"
                ),
                "cursor": cursor,
            }

        # ----------------------------------------------------
        # 6. 构造批次
        # ----------------------------------------------------

        batch = _build_batch(turns)

        if not batch:

            return {
                "status": "skipped",
                "reason": "no_valid_batch",
                "cursor": cursor,
            }

        task_id = batch["task_id"]

        source_ids = batch["source_ids"]

        source_content = batch["source_content"]

        processed_range = batch["processed_range"]

        batch_last_id = batch["last_id"]

        if not source_ids:

            return {
                "status": "skipped",
                "reason": "empty_source_ids",
                "cursor": cursor,
            }

        # ----------------------------------------------------
        # 7. 检查锁是否仍然有效
        # ----------------------------------------------------

        if not _lock_is_valid(
            lock,
            lost_event,
        ):

            raise RuntimeError(
                "执行知识整理前，Redis 采集锁已经丢失。"
            )

        # ----------------------------------------------------
        # 8. 首先检查候选区
        # ----------------------------------------------------

        candidate_status = (
            _existing_candidate_status(
                redis_client,
                task_id,
            )
        )

        # 候选已经完成，恢复游标即可
        if candidate_status in (
            "completed",
            "partial",
        ):

            if not _lock_is_valid(
                lock,
                lost_event,
            ):

                raise RuntimeError(
                    "恢复游标前，Redis 采集锁已经丢失。"
                )

            return _recover_completed_batch(
                task_id,
                batch,
                cursor,
            )

        # 候选已经标记 failed
        # 不覆盖候选，也不推进游标
        if candidate_status == "failed":

            _write_task_state(
                task_id,
                {
                    "status": "failed",
                    "task_id": task_id,
                    "first_id": batch["first_id"],
                    "last_id": batch_last_id,
                    "error": (
                        "知识管理员任务已经保存 failed 候选，"
                        "需要人工检查。"
                    ),
                    "failed_at": _now(),
                    "failed_at_epoch": time.time(),
                },
            )

            return {
                "status": "blocked",
                "reason": "existing_candidate_failed",
                "task_id": task_id,
                "cursor": cursor,
            }

        # ----------------------------------------------------
        # 9. 检查采集任务状态
        # ----------------------------------------------------

        state = _read_task_state(task_id)

        if state:

            previous_status = state.get(
                "status"
            )

            # 已完成状态：恢复游标
            if previous_status == "completed":

                if not _lock_is_valid(
                    lock,
                    lost_event,
                ):

                    raise RuntimeError(
                        "恢复已完成任务时 Redis 锁已经丢失。"
                    )

                redis_client.set(
                    CURSOR_KEY,
                    max(
                        cursor,
                        int(state["last_id"]),
                    ),
                )

                return {
                    "status": "completed",
                    "reason": "recovered_task_state",
                    "task_id": task_id,
                    "cursor": int(state["last_id"]),
                }

            # 上一次任务还处于 processing
            if previous_status == "processing":

                started_at = float(
                    state.get("started_at", 0)
                )

                age = (
                    time.time() - started_at
                )

                if age < RECOVERY_GRACE_SECONDS:

                    return {
                        "status": "skipped",
                        "reason": (
                            "previous_batch_still_processing"
                        ),
                        "task_id": task_id,
                        "age_seconds": int(age),
                    }

            # 上一次任务失败，检查重试时间和次数
            if previous_status == "failed":

                attempt = int(
                    state.get("attempt", 0)
                )

                failed_at = float(
                    state.get(
                        "failed_at_epoch",
                        0,
                    )
                )

                failed_age = (
                    time.time() - failed_at
                )

                if attempt >= MAX_TASK_ATTEMPTS:

                    return {
                        "status": "blocked",
                        "reason": "max_attempts_reached",
                        "task_id": task_id,
                        "attempt": attempt,
                    }

                if failed_age < FAILED_RETRY_DELAY_SECONDS:

                    return {
                        "status": "skipped",
                        "reason": "retry_delay_not_elapsed",
                        "task_id": task_id,
                        "retry_after_seconds": int(
                            FAILED_RETRY_DELAY_SECONDS
                            - failed_age
                        ),
                    }

        # ----------------------------------------------------
        # 10. 写入 processing 状态
        # ----------------------------------------------------

        previous_attempt = (
            int(state.get("attempt", 0))
            if state
            else 0
        )

        attempt = previous_attempt + 1

        _write_task_state(
            task_id,
            {
                "status": "processing",
                "task_id": task_id,
                "first_id": batch["first_id"],
                "last_id": batch_last_id,
                "attempt": attempt,
                "started_at": time.time(),
                "updated_at": _now(),
            },
        )

        logger.info(
            "开始处理历史批次：%s，第 %s 次尝试，"
            "来源消息数：%s",
            task_id,
            attempt,
            len(source_ids),
        )

        # ----------------------------------------------------
        # 11. 调用现有知识管理员任务
        # ----------------------------------------------------

        if not _lock_is_valid(
            lock,
            lost_event,
        ):

            raise RuntimeError(
                "调用 Qwen 前，Redis 采集锁已经丢失。"
            )

        result = organize_knowledge_task.run(
            task_id=task_id,
            source_type="chat_history",
            source_ids=source_ids,
            processed_range=processed_range,
            source_content=source_content,
        )

        if not isinstance(result, dict):

            raise ValueError(
                "知识管理员任务返回值不是字典。"
            )

        status = result.get("status")

        if status not in (
            "completed",
            "partial",
        ):

            raise RuntimeError(
                "知识管理员任务没有成功完成，"
                f"返回状态：{status}"
            )

        # ----------------------------------------------------
        # 12. 检查锁
        # ----------------------------------------------------

        if not _lock_is_valid(
            lock,
            lost_event,
        ):

            raise RuntimeError(
                "Qwen 执行结束后，Redis 采集锁已经丢失。"
            )

        # ----------------------------------------------------
        # 13. 写入 completed 状态
        # ----------------------------------------------------

        _write_task_state(
            task_id,
            {
                "status": "completed",
                "task_id": task_id,
                "first_id": batch["first_id"],
                "last_id": batch_last_id,
                "attempt": attempt,
                "result_status": status,
                "completed_at": _now(),
            },
        )

        # ----------------------------------------------------
        # 14. 再次检查锁
        # ----------------------------------------------------

        if not _lock_is_valid(
            lock,
            lost_event,
        ):

            raise RuntimeError(
                "更新游标前，Redis 采集锁已经丢失。"
            )

        # ----------------------------------------------------
        # 15. 最后推进游标
        # ----------------------------------------------------
        # 15. 最后推进游标
        new_cursor = max(cursor, int(batch_last_id or 0))

        redis_client.set(
            CURSOR_KEY,
            str(new_cursor),
        )

        logger.info(
            "历史批次处理完成: %s, 状态: %s, "
            "处理消息数: %s, 最新游标: %s",
            task_id,
            status,
            len(source_ids),
            new_cursor,
        )

        # 16. 自动化清理历史消息（仅在批次真正完成后执行）
        if status == "completed":
            retention_buffer = 100
            safe_id = new_cursor - retention_buffer

            if safe_id > 0:
                try:
                    with Session(engine) as cleanup_db:
                        deleted = cleanup_chat_messages_before(
                            cleanup_db,
                            safe_id,
                        )

                    logger.info(
                        "历史消息清理完成: 删除 id <= %s，共 %s 条",
                        safe_id,
                        deleted,
                    )
                except Exception as exc:
                    logger.warning(
                        "历史消息清理失败(不影响主任务): %s: %s",
                        type(exc).__name__,
                        exc,
                    )

        return {
            "status": status,
            "task_id": task_id,
            "processed_count": len(source_ids),
            "cursor": new_cursor,
        }

    # ========================================================
    # 异常处理
    # ========================================================

    except Exception as exc:

        logger.exception(
            "历史聊天采集任务异常：%s",
            exc,
        )

        # 只有仍持有锁时，才允许写入失败状态
        try:

            if (
                task_id
                and _lock_is_valid(
                    lock,
                    lost_event,
                )
            ):

                previous = (
                    _read_task_state(task_id)
                    or {}
                )

                _write_task_state(
                    task_id,
                    {
                        **previous,
                        "status": "failed",
                        "task_id": task_id,
                        "error": str(exc)[:1000],
                        "failed_at": _now(),
                        "failed_at_epoch": time.time(),
                    },
                )

        except Exception:

            logger.exception(
                "写入历史采集失败状态时发生异常。"
            )

        # 不推进游标
        raise

    # ========================================================
    # 清理锁与续期线程
    # ========================================================

    finally:

        if (
            stop_event is not None
            and heartbeat_thread is not None
        ):

            _stop_lock_heartbeat(
                stop_event,
                heartbeat_thread,
            )

        try:

            if lock.owned():
                lock.release()

        except LockNotOwnedError:

            logger.warning(
                "采集任务结束时，Redis 锁已经失效。"
            )

        except Exception:

            logger.exception(
                "释放 Redis 采集锁时发生异常。"
            )
