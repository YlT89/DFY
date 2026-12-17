
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import SQLModel, Field


class KnowledgeSourceState(SQLModel, table=True):
    """记录不同知识来源的采集进度。"""

    __tablename__ = "knowledge_source_state"

    __table_args__ = (
        UniqueConstraint(
            "source_type",
            "source_key",
            name="uq_knowledge_source",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    # 来源类型：chat / prompt
    source_type: str = Field(index=True, max_length=32)

    # 来源标识：聊天记录类型或正式提示词文件相对路径
    source_key: str = Field(max_length=512)

    # 聊天记录增量采集游标
    last_processed_id: int = Field(default=0)

    # 提示词文件最后修改时间
    last_modified: Optional[datetime] = Field(default=None)

    # pending / processing / completed / failed
    status: str = Field(default="pending", max_length=32)

    # 最近更新时间
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
