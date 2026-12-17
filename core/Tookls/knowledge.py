import json
import os

import redis
from langchain.tools import tool
from core.RAG.knowledge_store import (
    get_knowledge as get_knowledge_record,
    search_knowledge_docs,
)


CANDIDATE_PREFIX = "dfy:knowledge:candidate:"
DEFAULT_REDIS_URL = "redis://redis:6379/0"


def _get_redis_client():
    """连接存放候选知识的 Redis DB 0。"""
    return redis.Redis.from_url(
        os.getenv("REDIS_URL", DEFAULT_REDIS_URL),
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=10,
    )


@tool
def read_knowledge_candidates(
    task_id: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> str:
    """
    只读查询 Qwen 知识管理员生成的候选记录。

    不提供 task_id 时，查询待主路由评估的候选记录。
    提供 task_id 时，查询指定任务的候选记录。

    limit 和 offset 仅用于未指定 task_id 时的分页。
    本工具不批准、不修改、不删除、不执行任何候选操作。
    """
    if task_id is not None:
        if not isinstance(task_id, str) or not task_id.strip():
            return "查询失败：task_id 必须是非空字符串"
        if len(task_id) > 200:
            return "查询失败：task_id 超出长度限制"

    if isinstance(limit, bool) or not isinstance(limit, int):
        return "查询失败：limit 必须是整数"

    if not 1 <= limit <= 50:
        return "查询失败：limit 必须在 1 到 50 之间"

    if isinstance(offset, bool) or not isinstance(offset, int):
        return "查询失败：offset 必须是整数"

    if offset < 0:
        return "查询失败：offset 不能小于 0"

    client = _get_redis_client()

    try:
        # 指定任务：直接读取对应记录
        if task_id is not None:
            key = f"{CANDIDATE_PREFIX}{task_id.strip()}"
            raw_data = client.get(key)

            if raw_data is None:
                return json.dumps(
                    {
                        "status": "not_found",
                        "task_id": task_id,
                        "message": "没有找到该任务的候选记录",
                    },
                    ensure_ascii=False,
                )

            record = json.loads(raw_data)

            if not isinstance(record, dict):
                raise ValueError("候选记录不是 JSON 对象")

            if record.get("task_id") != task_id.strip():
                raise ValueError("候选记录 task_id 与查询目标不一致")

            return json.dumps(record, ensure_ascii=False, indent=2)

        # 未指定任务：只读取等待主路由评估的记录
        records = []

        for key in client.scan_iter(
            match=f"{CANDIDATE_PREFIX}*",
            count=100,
        ):
            raw_data = client.get(key)

            if raw_data is None:
                continue

            record = json.loads(raw_data)

            if not isinstance(record, dict):
                raise ValueError(f"候选记录格式错误：{key}")

            if record.get("review_status") != "pending_main_review":
                continue

            if not isinstance(record.get("task_id"), str):
                raise ValueError(f"候选记录缺少有效 task_id：{key}")

            if key != f"{CANDIDATE_PREFIX}{record['task_id']}":
                raise ValueError(f"候选记录 ID 与 Redis 键不一致：{key}")

            records.append(record)

        # 按创建时间倒序排列
        records.sort(
            key=lambda item: item.get("created_at", ""),
            reverse=True,
        )

        total = len(records)
        page = records[offset:offset + limit]

        result = {
            "status": "success",
            "total": total,
            "offset": offset,
            "limit": limit,
            "has_more": offset + len(page) < total,
            "candidates": page,
        }

        return json.dumps(result, ensure_ascii=False, indent=2)

    except Exception as exc:
        return f"读取候选知识失败：{type(exc).__name__}: {exc}"

    finally:
        client.close()

@tool
def search_knowledge(
    query: str,
    top_k: int = 5,
    min_score: float = 0.42,
) -> str:
    """按语义或关键词只读搜索正式知识库，返回匹配的 knowledge_id、标题、来源、摘要片段和相关度。"""
    if not isinstance(query, str) or not query.strip():
        return json.dumps(
            {"status": "error", "message": "query 必须是非空字符串"},
            ensure_ascii=False,
        )

    if isinstance(top_k, bool) or not isinstance(top_k, int):
        top_k = 5
    top_k = max(1, min(10, top_k))

    try:
        hits = search_knowledge_docs(
            query.strip(),
            top_k=top_k,
            min_score=min_score,
        )

        results = []
        for doc, score in hits:
            meta = getattr(doc, "metadata", {}) or {}
            snippet = (
                (getattr(doc, "page_content", "") or "")
                .strip()
                .replace("\n", " ")
            )
            if len(snippet) > 300:
                snippet = snippet[:300] + "..."

            results.append(
                {
                    "knowledge_id": meta.get("knowledge_id", ""),
                    "title": meta.get("title", ""),
                    "source": meta.get("source", ""),
                    "score": score,
                    "snippet": snippet,
                }
            )

        return json.dumps(
            {
                "status": "success",
                "count": len(results),
                "results": results,
            },
            ensure_ascii=False,
            indent=2,
        )
    except Exception as exc:
        return json.dumps(
            {"status": "error", "message": f"{type(exc).__name__}: {exc}"},
            ensure_ascii=False,
        )


@tool
def get_knowledge(knowledge_id: str) -> str:
    """按 knowledge_id 读取一条正式知识的完整内容与元数据，用于修改前核对。"""
    if not isinstance(knowledge_id, str) or not knowledge_id.strip():
        return json.dumps(
            {"status": "error", "message": "knowledge_id 必须是非空字符串"},
            ensure_ascii=False,
        )

    kid = knowledge_id.strip()
    if len(kid) > 200:
        return json.dumps(
            {"status": "error", "message": "knowledge_id 过长"},
            ensure_ascii=False,
        )

    try:
        chunks = get_knowledge_record(kid)
        if not chunks:
            return json.dumps(
                {
                    "status": "not_found",
                    "knowledge_id": kid,
                    "message": "未找到对应知识",
                },
                ensure_ascii=False,
            )

        def _chunk_index(item: dict) -> int:
            meta = item.get("metadata") or {}
            idx = meta.get("chunk_index", 0)
            return idx if isinstance(idx, int) else 0

        sorted_chunks = sorted(chunks, key=_chunk_index)
        meta = sorted_chunks[0].get("metadata") or {}

        content = "\n".join(
            (c.get("page_content") or c.get("content") or "")
            for c in sorted_chunks
        )

        return json.dumps(
            {
                "status": "success",
                "knowledge_id": kid,
                "title": meta.get("title", ""),
                "source": meta.get("source", ""),
                "chunk_count": len(sorted_chunks),
                "content": content,
            },
            ensure_ascii=False,
        )
    except Exception as exc:
        return json.dumps(
            {"status": "error", "message": f"{type(exc).__name__}: {exc}"},
            ensure_ascii=False,
        )
