
import json
import os
import uuid

from langchain_core.documents import Document
from langchain_redis import RedisVectorStore
from langchain_redis.config import RedisConfig

from core.RAG.ai_config import get_embeddings


REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379")
INDEX_NAME = "dfy_knowledge_index"
REGISTRY_PREFIX = "dfy:knowledge:registry:"


def _get_redis_client():
    import redis

    return redis.Redis.from_url(
        REDIS_URL,
        decode_responses=True,
    )


def _get_redis_client_binary():
    import redis

    return redis.Redis.from_url(
        REDIS_URL,
        decode_responses=False,
    )

def get_knowledge_store() -> RedisVectorStore:
    """获取正式知识库；索引不存在时自动创建。"""

    config = RedisConfig(
        redis_url=REDIS_URL,
        index_name=INDEX_NAME,
        metadata_schema=[
            {"name": "knowledge_id", "type": "tag"},
            {"name": "document_id", "type": "tag"},
            {"name": "chunk_index", "type": "numeric"},
            {"name": "source", "type": "tag"},
            {"name": "title", "type": "text"},
        ],
    )

    return RedisVectorStore(
        embeddings=get_embeddings(),
        config=config,
    )


def _redis_key(store: RedisVectorStore, document_id: str) -> str:
    """取文档在 RedisVL 索引中的键名。

    langchain-redis 0.3.x 没有 _redis_key 方法，统一用 _redis_keys([id])[0]，
    由索引自己生成前缀，不手拼 key_prefix，避免前缀规则变化后失效。
    """
    keys = store._redis_keys([document_id])
    if not keys:
        raise RuntimeError(f"无法生成文档键名：{document_id}")
    return keys[0]


def _registry_key(knowledge_id: str) -> str:
    return f"{REGISTRY_PREFIX}{knowledge_id}"


def _get_document_ids(knowledge_id: str) -> list[str]:
    raw = _get_redis_client().get(_registry_key(knowledge_id))

    if not raw:
        return []

    return json.loads(raw)


def _save_registry(knowledge_id: str, document_ids: list[str]) -> None:
    _get_redis_client().set(
        _registry_key(knowledge_id),
        json.dumps(document_ids),
    )


def add_knowledge(
    title: str,
    content: str,
    source: str = "manual",
    chunks: list[str] | None = None,
) -> dict:
    """新增一条正式知识及其切块。"""

    if not title.strip():
        raise ValueError("知识标题不能为空")

    if not content.strip():
        raise ValueError("知识内容不能为空")

    knowledge_id = str(uuid.uuid4())

    content_chunks = chunks or [content]
    if not content_chunks or any(not chunk.strip() for chunk in content_chunks):
        raise ValueError("知识切块不能为空")

    document_ids = [str(uuid.uuid4()) for _ in content_chunks]

    documents = [
        Document(
            id=document_id,
            page_content=chunk,
            metadata={
                "knowledge_id": knowledge_id,
                "document_id": document_id,
                "chunk_index": index,
                "source": source,
                "title": title,
            },
        )
        for index, (document_id, chunk) in enumerate(
            zip(document_ids, content_chunks)
        )
    ]

    store = get_knowledge_store()
    store.add_documents(documents)

    # 确认所有切块都已写入，再登记映射。
    client = _get_redis_client()
    missing_ids = [
        document_id
        for document_id in document_ids
        if not client.exists(_redis_key(store, document_id))
    ]

    if missing_ids:
        store.delete(ids=document_ids)
        raise RuntimeError(f"知识写入验证失败，缺少切块：{missing_ids}")

    _save_registry(knowledge_id, document_ids)

    return {
        "knowledge_id": knowledge_id,
        "document_ids": document_ids,
        "chunk_count": len(document_ids),
    }


def delete_knowledge(knowledge_id: str) -> dict:
    """按完整知识 ID 删除对应的全部切块。"""

    document_ids = _get_document_ids(knowledge_id)

    if not document_ids:
        raise ValueError(f"找不到知识记录：{knowledge_id}")

    store = get_knowledge_store()
    result = store.delete(ids=document_ids)

    if result is False:
        raise RuntimeError("知识切块删除失败")

    _get_redis_client().delete(_registry_key(knowledge_id))

    return {
        "knowledge_id": knowledge_id,
        "deleted_count": len(document_ids),
    }


def update_knowledge(
    knowledge_id: str,
    title: str,
    content: str,
    source: str = "manual",
    chunks: list[str] | None = None,
) -> dict:
    """先写入并验证新版本，再删除旧版本。"""

    old_document_ids = _get_document_ids(knowledge_id)

    if not old_document_ids:
        raise ValueError(f"找不到知识记录：{knowledge_id}")

    if not title.strip() or not content.strip():
        raise ValueError("知识标题和内容不能为空")

    content_chunks = chunks or [content]
    if not content_chunks or any(not chunk.strip() for chunk in content_chunks):
        raise ValueError("知识切块不能为空")

    new_document_ids = [str(uuid.uuid4()) for _ in content_chunks]

    documents = [
        Document(
            id=document_id,
            page_content=chunk,
            metadata={
                "knowledge_id": knowledge_id,
                "document_id": document_id,
                "chunk_index": index,
                "source": source,
                "title": title,
            },
        )
        for index, (document_id, chunk) in enumerate(
            zip(new_document_ids, content_chunks)
        )
    ]

    store = get_knowledge_store()
    store.add_documents(documents)

    client = _get_redis_client()
    missing_ids = [
        document_id
        for document_id in new_document_ids
        if not client.exists(_redis_key(store, document_id))
    ]

    if missing_ids:
        store.delete(ids=new_document_ids)
        raise RuntimeError(f"新版本写入验证失败：{missing_ids}")

    # 新版本验证成功后，才删除旧版本。
    result = store.delete(ids=old_document_ids)

    if result is False:
        store.delete(ids=new_document_ids)
        raise RuntimeError("旧版本删除失败，已尝试清理新版本")

    _save_registry(knowledge_id, new_document_ids)

    return {
        "knowledge_id": knowledge_id,
        "document_ids": new_document_ids,
        "chunk_count": len(new_document_ids),
    }


def get_knowledge(knowledge_id: str) -> list[dict]:
    """根据知识 ID 读取完整知识的全部切块。

    使用二进制安全的 Redis 客户端，避免连同 embedding 一起解码。
    """

    document_ids = _get_document_ids(knowledge_id)

    if not document_ids:
        raise ValueError(f"找不到知识记录：{knowledge_id}")

    store = get_knowledge_store()
    client = _get_redis_client_binary()

    fields = [b"text", b"_metadata_json"]

    results = []

    for document_id in document_ids:
        key = _redis_key(store, document_id)
        values = client.hmget(key, fields)

        if all(value is None for value in values):
            raise RuntimeError(f"知识切块不存在：{document_id}")

        data = {
            field.decode("utf-8"): (value or b"").decode("utf-8")
            for field, value in zip(fields, values)
        }

        try:
            metadata = json.loads(data.get("_metadata_json") or "{}")
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"知识切块元数据损坏：{document_id}"
            ) from exc

        results.append(
            {
                "document_id": document_id,
                "page_content": data.get("text", ""),
                "metadata": metadata,
            }
        )

    return results

import re

def search_knowledge_docs(
    query: str,
    top_k: int = 5,
    min_score: float = 0.42,
) -> list[tuple[Document, float]]:
    """
    检索正式知识库：
    1. 扩大召回后按 knowledge_id 去重，保留最高分块；
    2. 对英文/代码标识符关键词命中加权，弥补向量对代码变量不敏感；
    3. 相对阈值过滤，避免固定 top_k 硬凑无关条目；
    4. 过滤标题与正文几乎相同的明显噪音。
    """
    if not isinstance(query, str) or not query.strip():
        return []

    query = query.strip()

    if isinstance(top_k, bool) or not isinstance(top_k, int):
        top_k = 5
    top_k = max(1, min(10, top_k))

    try:
        min_score_val = float(min_score)
    except (TypeError, ValueError):
        min_score_val = 0.42

    store = get_knowledge_store()
    recall_k = max(top_k * 2, 10)

    raw_results = store.similarity_search_with_score(
        query,
        k=recall_k,
    )

    # 提取英文/代码标识符（如 VITE_API_BASE、RedisVectorStore）
    STOP_TOKENS = {
        "DFY", "AI", "API", "RAG", "LLM", "AGENT", "REACT", "FASTAPI",
        "NGINX", "REDIS", "DOCKER", "PENDING", "UPDATE", "DELETE",
        "ADD", "KEEP", "SEARCH", "KNOWLEDGE", "CONTENT", "TITLE",
    }

    def _is_code_token(token: str) -> bool:
        if token in STOP_TOKENS:
            return False
        if len(token) >= 6:
            return True
        if "_" in token or any(ch.isdigit() for ch in token):
            return True
        # 驼峰如 RedisVectorStore
        if any(ch.isupper() for ch in token[1:]) and any(ch.islower() for ch in token):
            return True
        return False

    raw_tokens = re.findall(r"[A-Za-z][A-Za-z0-9_]{2,}", query)
    code_tokens = [
        token.upper()
        for token in raw_tokens
        if _is_code_token(token.upper())
    ]

    best_by_kid: dict[str, tuple[Document, float]] = {}

    for doc, distance in raw_results:
        try:
            score = 1.0 - float(distance)
        except (TypeError, ValueError):
            continue

        meta = getattr(doc, "metadata", {}) or {}
        kid = meta.get("knowledge_id") or "unknown"
        title = str(meta.get("title") or "").strip()
        content = str(getattr(doc, "page_content", "") or "").strip()

        # 过滤明显噪音：标题和正文几乎完全一样
        if title and content:
            norm_title = re.sub(r"\s+", "", title)
            norm_content = re.sub(r"\s+", "", content)
            if norm_title and norm_title == norm_content[: len(norm_title)] and len(norm_content) <= len(norm_title) + 20:
                # 只有标题重复、无额外信息，分数压低
                score -= 0.12

        # 代码/英文标识符命中加权
        haystack = f"{title}\n{content}".upper()
        if code_tokens and any(tok in haystack for tok in code_tokens):
            score += 0.09

        prev = best_by_kid.get(kid)
        if prev is None or score > prev[1]:
            best_by_kid[kid] = (doc, round(score, 4))

    candidates = list(best_by_kid.values())
    if not candidates:
        return []

    candidates.sort(key=lambda item: item[1], reverse=True)
    top_score = candidates[0][1]

    # 相对阈值 + 绝对下限
    threshold = max(min_score_val, top_score - 0.04)

    filtered = [
        (doc, score)
        for doc, score in candidates
        if score >= threshold
    ]

    return filtered[:top_k]