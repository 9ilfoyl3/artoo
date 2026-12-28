"""Best-effort persistence for durable execution events."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select

from app.schema.db import ExecutionEvent
from app.storage.database import async_session


async def record_event(*, session_id: str, event_type: str, payload: dict, execution_id: str | None = None) -> None:
    if not session_id:
        return
    try:
        async with async_session() as db:
            last = (await db.execute(select(func.coalesce(func.max(ExecutionEvent.sequence), 0)).where(ExecutionEvent.session_id == session_id))).scalar_one()
            db.add(ExecutionEvent(
                id=str(uuid.uuid4()), session_id=session_id, execution_id=execution_id,
                sequence=int(last or 0) + 1, event_type=event_type, payload=payload,
            ))
            await db.commit()
    except Exception:
        # Event persistence must never break the user-facing tool call. The
        # live SSE event and chat message remain available when the DB is down.
        return
