
import json

from fastapi import APIRouter, HTTPException

from core.RAG.knowledge_operations import (
    confirm_knowledge_operation,
    list_pending_knowledge_operations,
    reject_knowledge_operation,
)


knowledge_router = APIRouter(
    prefix="/knowledge",
    tags=["知识管理"],
)


@knowledge_router.post(
    "/operations/{operation_id}/confirm"
)
def confirm_operation(operation_id: str):
    """
    用户明确确认后，执行对应的正式知识库操作。
    """

    try:
        result = confirm_knowledge_operation(
            operation_id
        )

        return {
            "status": "success",
            "message": "知识库操作执行成功",
            "operation": result,
        }

    except ValueError as exc:

        message = str(exc)

        if "不存在" in message or "过期" in message:
            raise HTTPException(
                status_code=404,
                detail=message,
            )

        raise HTTPException(
            status_code=409,
            detail=message,
        )

    except Exception as exc:

        raise HTTPException(
            status_code=500,
            detail=(
                f"知识库操作执行失败："
                f"{type(exc).__name__}: {exc}"
            ),
        )


@knowledge_router.get("/operations/pending")
def get_pending_operations(limit: int = 20):
    """
    查询所有等待用户确认的知识操作。
    """

    if not 1 <= limit <= 50:
        raise HTTPException(
            status_code=400,
            detail="limit 必须在 1 到 50 之间",
        )

    try:

        result = list_pending_knowledge_operations(
            limit=limit
        )

        if isinstance(result, str):
            result = json.loads(result)

        if result.get("status") != "success":
            raise RuntimeError(
                result.get("message", "查询失败")
            )

        return {
            "status": "success",
            "operations": result.get(
                "operations",
                [],
            ),
            "count": result.get("count", 0),
        }

    except HTTPException:
        raise

    except Exception as exc:

        raise HTTPException(
            status_code=500,
            detail=(
                f"查询待确认知识操作失败："
                f"{type(exc).__name__}: {exc}"
            ),
        )

# 拒绝接口

@knowledge_router.post("/operations/{operation_id}/reject")
def reject_operation(operation_id: str):
    try:
        result = reject_knowledge_operation(operation_id)
        return {
            "status": "success",
            "message": "已拒绝该知识库操作",
            "operation": result,
        }
    except ValueError as exc:
        message = str(exc)
        if "不存在" in message or "过期" in message:
            raise HTTPException(status_code=404, detail=message)
        raise HTTPException(status_code=409, detail=message)
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"拒绝知识库操作失败: {type(exc).__name__}: {exc}",
        )