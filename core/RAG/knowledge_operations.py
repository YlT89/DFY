
import json
import os
import uuid

from datetime import datetime, timedelta, timezone

import redis


REDIS_URL = os.getenv(
    "REDIS_URL",
    "redis://redis:6379/0",
)

OPERATION_PREFIX = "dfy:knowledge:operation:"
OPERATION_INDEX = "dfy:knowledge:operations"

OPERATION_TTL = 7 * 24 * 60 * 60


def _get_redis_client():
    return redis.Redis.from_url(
        REDIS_URL,
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=10,
    )


def _operation_key(operation_id: str) -> str:
    return f"{OPERATION_PREFIX}{operation_id}"


def create_pending_operation(
    action: str,
    payload: dict,
    knowledge_id: str | None = None,
    candidate_task_id: str | None = None,
    operation_id: str | None = None,
) -> dict:
    """
    创建待用户确认的知识操作。
    不执行正式知识库写入。

    operation_id 可以由候选任务提供，
    用于保证重复执行时不会创建重复操作。
    """

    if action not in {"add", "update", "delete"}:
        raise ValueError("不支持的知识操作类型")

    if not isinstance(payload, dict):
        raise ValueError("payload 必须是字典")

    if action in {"update", "delete"}:
        if not isinstance(knowledge_id, str) or not knowledge_id.strip():
            raise ValueError("修改或删除操作必须提供 knowledge_id")

    if action in {"add", "update"}:
        title = payload.get("title")
        content = payload.get("content")

        if not isinstance(title, str) or not title.strip():
            raise ValueError("知识标题不能为空")

        if not isinstance(content, str) or not content.strip():
            raise ValueError("知识内容不能为空")

    operation_id = operation_id or str(uuid.uuid4())

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=OPERATION_TTL)

    record = {
        "operation_id": operation_id,
        "action": action,
        "knowledge_id": knowledge_id,
        "payload": payload,
        "candidate_task_id": candidate_task_id,
        "status": "pending_confirmation",
        "created_at": now.isoformat(),
        "expires_at": expires_at.isoformat(),
    }

    client = _get_redis_client()

    try:
        key = _operation_key(operation_id)

        with client.pipeline(transaction=True) as pipe:
            pipe.set(
                key,
                json.dumps(record, ensure_ascii=False),
                ex=OPERATION_TTL,
                nx=True,
            )
            pipe.zadd(
                OPERATION_INDEX,
                {operation_id: now.timestamp()},
            )

            results = pipe.execute()

        # 如果记录已经存在，检查是否为同一项操作
        if not results[0]:
            existing_raw = client.get(key)

            if not existing_raw:
                raise RuntimeError("操作记录创建失败")

            existing = json.loads(existing_raw)

            if (
                existing.get("action") == action
                and existing.get("knowledge_id") == knowledge_id
                and existing.get("payload") == payload
                and existing.get("candidate_task_id") == candidate_task_id
            ):
                return existing

            raise ValueError(
                f"操作 ID 已存在，但内容不一致：{operation_id}"
            )

        return record

    finally:
        client.close()


def _derive_candidate_title(candidate: dict) -> str:
    """
    当前 Qwen 候选结构没有独立 title 字段。
    暂时从 content_after 的第一行提取标题。
    """

    content = candidate.get("content_after") or ""

    for line in content.splitlines():
        line = line.strip().lstrip("#").strip()

        if line:
            return line[:100]

    return str(candidate.get("knowledge_type") or "未命名知识")[:100]


def create_candidate_operations(
    task_id: str,
    result: dict,
) -> list[dict]:
    """
    将 Qwen 生成的知识候选转换为待确认操作。

    add/update/delete -> 待确认操作
    keep -> 不创建操作

    相同 task_id 和候选序号生成相同 operation_id。
    """

    if not isinstance(result, dict):
        raise ValueError("知识整理结果必须是字典")

    if result.get("task_id") != task_id:
        raise ValueError("候选任务 ID 不一致")

    candidates = result.get("knowledge_candidates")

    if not isinstance(candidates, list):
        raise ValueError("知识候选必须是列表")

    created_operations = []

    for index, candidate in enumerate(candidates):

        if not isinstance(candidate, dict):
            raise ValueError(f"第 {index} 条候选不是字典")

        action = candidate.get("operation")

        if action == "keep":
            continue

        if action not in {"add", "update", "delete"}:
            raise ValueError(
                f"第 {index} 条候选操作类型无效：{action}"
            )

        target_id = candidate.get("target_id")

        if action == "add":
            knowledge_id = None

        else:
            if target_id is None:
                raise ValueError(
                    f"第 {index} 条 {action} 候选缺少 target_id"
                )

            knowledge_id = str(target_id)

        payload = {}

        if action in {"add", "update"}:

            content = candidate.get("content_after")

            if not isinstance(content, str) or not content.strip():
                raise ValueError(
                    f"第 {index} 条候选缺少有效的 content_after"
                )

            payload = {
                "title": _derive_candidate_title(candidate),
                "content": content,
                "source": "chat_history",
                "reason": candidate.get("reason", ""),
                "knowledge_type": candidate.get("knowledge_type", ""),
                "sources": candidate.get("sources", []),
            }

        # 稳定 ID：相同任务、相同候选始终对应同一操作
        operation_id = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"dfy-knowledge:{task_id}:{index}:{action}",
            )
        )

        record = create_pending_operation(
            action=action,
            payload=payload,
            knowledge_id=knowledge_id,
            candidate_task_id=task_id,
            operation_id=operation_id,
        )

        created_operations.append(record)

    return created_operations


def list_pending_knowledge_operations(limit: int = 20) -> str:
    """
    只读查询等待用户确认的知识操作建议。
    """

    if isinstance(limit, bool) or not isinstance(limit, int):
        return "查询失败：limit 必须是整数"

    if not 1 <= limit <= 50:
        return "查询失败：limit 必须在 1 到 50 之间"

    client = _get_redis_client()

    try:
        operation_ids = client.zrevrange(
            OPERATION_INDEX,
            0,
            limit - 1,
        )

        records = []

        for operation_id in operation_ids:

            key = _operation_key(operation_id)
            raw = client.get(key)

            if raw is None:
                client.zrem(OPERATION_INDEX, operation_id)
                continue

            record = json.loads(raw)

            if not isinstance(record, dict):
                continue

            if record.get("status") == "pending_confirmation":
                records.append(record)

        return json.dumps(
            {
                "status": "success",
                "count": len(records),
                "operations": records,
            },
            ensure_ascii=False,
            indent=2,
        )

    except Exception as exc:
        return (
            f"查询待确认操作失败："
            f"{type(exc).__name__}: {exc}"
        )

    finally:
        client.close()


def confirm_knowledge_operation(operation_id: str) -> dict:
    """
    用户明确确认后，执行正式知识库操作。

    使用独立 Redis 锁防止同一操作并发执行。
    """

    if not isinstance(operation_id, str) or not operation_id.strip():
        raise ValueError("operation_id 无效")

    client = _get_redis_client()

    lock = client.lock(
        f"dfy:knowledge:operation:lock:{operation_id}",
        timeout=900,
        blocking=False,
        thread_local=False,
    )

    try:

        if not lock.acquire(blocking=False):
            raise ValueError("该知识操作正在执行，请勿重复确认")

        key = _operation_key(operation_id)
        raw = client.get(key)

        if not raw:
            raise ValueError("知识操作不存在或已经过期")

        record = json.loads(raw)

        if record.get("status") != "pending_confirmation":
            raise ValueError(
                f"当前操作状态不允许执行：{record.get('status')}"
            )

        expires_at = datetime.fromisoformat(
            record["expires_at"]
        )

        if datetime.now(timezone.utc) >= expires_at:
            raise ValueError("知识操作已经过期")

        # 在执行正式操作前先写入 executing 状态
        record["status"] = "executing"
        record["executing_at"] = datetime.now(
            timezone.utc
        ).isoformat()

        client.set(
            key,
            json.dumps(record, ensure_ascii=False),
            keepttl=True,
        )

        try:
            # 延迟导入，避免模块循环依赖
            from core.RAG.knowledge_store import (
                add_knowledge,
                update_knowledge,
                delete_knowledge,
                get_knowledge,
            )

            action = record["action"]
            payload = record["payload"]
            knowledge_id = record.get("knowledge_id")

            if action == "add":

                result = add_knowledge(
                    title=payload["title"],
                    content=payload["content"],
                    source=payload.get("source", "manual"),
                )

            elif action == "update":

                # 保留原知识的标题和来源
                old_chunks = get_knowledge(knowledge_id)

                if not old_chunks:
                    raise ValueError("找不到需要修改的知识")

                old_metadata = old_chunks[0]["metadata"]

                result = update_knowledge(
                    knowledge_id=knowledge_id,
                    title=payload.get("title") or old_metadata.get("title", ""),
                    content=payload["content"],
                    source=old_metadata.get(
                        "source",
                        payload.get("source", "manual"),
                    ),
                )

            elif action == "delete":

                result = delete_knowledge(
                    knowledge_id=knowledge_id,
                )

            else:
                raise ValueError("未知的知识操作类型")

            record["status"] = "confirmed"
            record["result"] = result
            record["confirmed_at"] = datetime.now(
                timezone.utc
            ).isoformat()

            client.set(
                key,
                json.dumps(record, ensure_ascii=False),
                keepttl=True,
            )

            return record

        except Exception as exc:

            record["status"] = "failed"
            record["error"] = (
                f"{type(exc).__name__}: {exc}"
            )[:1000]

            record["failed_at"] = datetime.now(
                timezone.utc
            ).isoformat()

            client.set(
                key,
                json.dumps(record, ensure_ascii=False),
                keepttl=True,
            )

            raise

    finally:

        try:
            if lock.owned():
                lock.release()
        finally:
            client.close()

def reject_knowledge_operation(operation_id: str) -> dict:
    """
    用户拒绝后，只更新待确认操作状态，不写正式知识库。
    幂等：重复拒绝直接返回当前记录。
    """
    if not isinstance(operation_id, str) or not operation_id.strip():
        raise ValueError("operation_id 无效")

    client = _get_redis_client()

    lock = client.lock(
        f"dfy:knowledge:operation:lock:{operation_id}",
        timeout=900,
        blocking=False,
        thread_local=False,
    )

    try:
        if not lock.acquire(blocking=False):
            raise ValueError("该知识操作正在执行，请勿重复操作")

        key = _operation_key(operation_id)
        raw = client.get(key)

        if not raw:
            raise ValueError("知识操作不存在或已经过期")

        record = json.loads(raw)

        # 幂等：已经拒绝过，直接返回
        if record.get("status") == "rejected":
            return record

        if record.get("status") != "pending_confirmation":
            raise ValueError(
                f"当前操作状态不允许拒绝：{record.get('status')}"
            )

        expires_at = datetime.fromisoformat(record["expires_at"])
        if datetime.now(timezone.utc) >= expires_at:
            raise ValueError("知识操作已经过期")

        record["status"] = "rejected"
        record["rejected_at"] = datetime.now(timezone.utc).isoformat()

        with client.pipeline(transaction=True) as pipe:
            pipe.set(
                key,
                json.dumps(record, ensure_ascii=False),
                keepttl=True,
            )
            # 从待确认索引移除，避免占满 pending 查询名额
            pipe.zrem(OPERATION_INDEX, operation_id)
            pipe.execute()

        return record

    finally:
        try:
            if lock.owned():
                lock.release()
        finally:
            client.close()

def propose_knowledge_operation(
    action,
    payload,
    knowledge_id=None,
    candidate_task_id=None,
    operation_id=None,
):
    return create_pending_operation(
        action=action,
        payload=payload,
        knowledge_id=knowledge_id,
        candidate_task_id=candidate_task_id,
        operation_id=operation_id,
    )