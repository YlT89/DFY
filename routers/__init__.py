from fastapi import APIRouter
from .chat_router import chat_router
from .history_router import history_router
from .knowledge_router import knowledge_router


api_v2 = APIRouter(prefix='/api')
api_v2.include_router(chat_router)
api_v2.include_router(history_router)
api_v2.include_router(knowledge_router)
