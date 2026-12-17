from sqlmodel import Session, delete, select
from models.chat import ChatMessage


def cleanup_chat_messages_before(session: Session, safe_id: int) -> int:
    if safe_id <= 0:
        return 0
    result = session.exec(
        delete(ChatMessage).where(ChatMessage.id <= safe_id)
    )
    session.commit()
    return result.rowcount or 0

def trim_chat_messages(session: Session, max_keep: int = 333) -> int:
    if max_keep <= 0:
        return 0

    keep_ids = session.exec(
        select(ChatMessage.id)
        .order_by(ChatMessage.id.desc())
        .limit(max_keep)
    ).all()

    if len(keep_ids) < max_keep:
        return 0

    min_keep_id = min(keep_ids)

    result = session.exec(
        delete(ChatMessage).where(ChatMessage.id < min_keep_id)
    )
    session.commit()
    return result.rowcount or 0