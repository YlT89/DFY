
from functools import lru_cache

from langchain_ollama import OllamaEmbeddings, ChatOllama
from langchain.chat_models import init_chat_model
from langchain_core.prompts import PromptTemplate

from core.config import settings


# 本地 Ollama 配置
OLLAMA_BASE_URL = "http://host.docker.internal:11434"
EMBEDDING_MODEL = "bge-m3"


# ============================================================
# 知识管理员 JSON Schema
# 使用 Ollama 原生结构化输出约束 Qwen 返回格式
# ============================================================

SOURCE_ID_SCHEMA = {
    "anyOf": [
        {"type": "string"},
        {"type": "integer"}
    ]
}

KNOWLEDGE_RESULT_SCHEMA = {
    "type": "object",
    "properties": {
        "task_id": {
            "type": "string"
        },
        "status": {
            "type": "string",
            "enum": ["completed", "partial", "failed"]
        },
        "source_summary": {
            "type": "object",
            "properties": {
                "source_type": {
                    "type": "string"
                },
                "source_ids": {
                    "type": "array",
                    "items": SOURCE_ID_SCHEMA
                },
                "processed_range": {
                    "type": "string"
                }
            },
            "required": [
                "source_type",
                "source_ids",
                "processed_range"
            ],
            "additionalProperties": False
        },
        "analysis_summary": {
            "type": "string"
        },
        "knowledge_candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "operation": {
                        "type": "string",
                        "enum": ["add", "update", "delete", "keep"]
                    },
                    "target_id": {
                        "anyOf": [
                            {"type": "string"},
                            {"type": "integer"},
                            {"type": "null"}
                        ]
                    },
                    "knowledge_type": {
                        "type": "string"
                    },
                    "content_before": {
                        "type": ["string", "null"]
                    },
                    "content_after": {
                        "type": ["string", "null"]
                    },
                    "reason": {
                        "type": "string"
                    },
                    "sources": {
                        "type": "array",
                        "items": SOURCE_ID_SCHEMA,
                        "minItems": 1
                    },
                    "confidence": {
                        "type": "string",
                        "enum": ["high", "medium", "low"]
                    }
                },
                "required": [
                    "operation",
                    "target_id",
                    "knowledge_type",
                    "content_before",
                    "content_after",
                    "reason",
                    "sources",
                    "confidence"
                ],
                "additionalProperties": False
            }
        },
        "conflicts": {
            "type": "array",
            "items": {
                "type": "string"
            }
        },
        "unresolved_questions": {
            "type": "array",
            "items": {
                "type": "string"
            }
        },
        "warnings": {
            "type": "array",
            "items": {
                "type": "string"
            }
        }
    },
    "required": [
        "task_id",
        "status",
        "source_summary",
        "analysis_summary",
        "knowledge_candidates",
        "conflicts",
        "unresolved_questions",
        "warnings"
    ],
    "additionalProperties": False
}


# ============================================================
# RAG 提示词模板
# ============================================================

prompt_template = """
你是一个专业的企业客服助手。请严格根据下面提供的参考内容回答用户问题。
如果你不知道答案，请直接说“抱歉，提供的资料中没有相关信息”，不要编造。

【参考内容】
{context}

【用户问题】
{question}
"""

prompt = PromptTemplate(
    template=prompt_template,
    input_variables=["context", "question"]
)


# ============================================================
# 本地 Embedding 模型，全局懒加载
# ============================================================

@lru_cache()
def get_embeddings() -> OllamaEmbeddings:
    return OllamaEmbeddings(
        model=EMBEDDING_MODEL,
        base_url=OLLAMA_BASE_URL
    )


# ============================================================
# 对话模型：继续使用 DeepSeek
# ============================================================

@lru_cache()
def get_llm():
    return init_chat_model(
        model="deepseek-flash",
        model_provider="openai",
        api_key=settings.api_key,
        base_url="https://api.deepseek.com"
    )


# ============================================================
# 本地知识管理员模型：Qwen3:8B
# 使用 JSON Schema 强制约束输出结构
# ============================================================

@lru_cache()
def get_knowledge_llm() -> ChatOllama:
    return ChatOllama(
        model="qwen3:8b",
        base_url=OLLAMA_BASE_URL,
        temperature=0,
        format=KNOWLEDGE_RESULT_SCHEMA,
    )
