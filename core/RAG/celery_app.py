# pip install celery redis

from celery import Celery

import os


broker_url = os.getenv(
    "CELERY_BROKER_URL",
    "redis://localhost:6379/1",
)

backend_url = os.getenv(
    "CELERY_RESULT_BACKEND",
    "redis://localhost:6379/1",
)


celery_app = Celery(
    main="sass_worker",
    broker=broker_url,
    backend=backend_url,
    include=[
        "core.RAG.tasks",
    #     "core.RAG.chat_history_collector",
    ],
)


celery_app.conf.update(

    # 启动时持续重试连接
    broker_connection_retry_on_startup=True,
    broker_connection_max_retries=None,

    # 结果后端重试
    result_backend_always_retry=True,
    result_backend_max_retries=30,

    # Redis 连接保活
    broker_transport_options={
        "health_check_interval": 30,
        "socket_keepalive": True,
    },

    result_backend_transport_options={
        "health_check_interval": 30,
        "socket_keepalive": True,
    },

    # 定时调度
    beat_schedule={
        # "collect-chat-history-every-five-minutes": {
        #     "task": (
        #         "core.RAG.chat_history_collector."
        #         "collect_chat_history_batch"
        #     ),
        #     "schedule": 300.0,
        # },
    },

    timezone="Asia/Shanghai",
    enable_utc=True,
)

