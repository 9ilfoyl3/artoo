"""Upload handlers must release authorization reads before storage I/O."""

from __future__ import annotations

import os
from datetime import datetime

os.environ.setdefault("JWT_SECRET", "unit-test-jwt-secret-please-use-32bytes-min")

import pytest
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.api import session_upload as session_upload_api
from app.schema.db import Base, ChatSession
from app.session_upload.service import SessionFileVO

pytestmark = pytest.mark.asyncio


class _Identity:
    acting_subject_id = "user-1"
    tenant_id = "tenant-1"


class _ObservingUpload:
    filename = "case.md"
    content_type = "text/markdown"

    def __init__(self, db: AsyncSession, timeline: list[str]):
        self._db = db
        self._timeline = timeline

    async def read(self) -> bytes:
        self._timeline.append(
            "read:in_tx" if self._db.in_transaction() else "read:no_tx"
        )
        return b"case material"


class _Service:
    async def enqueue_upload(self, **kwargs) -> SessionFileVO:
        return SessionFileVO(
            id="file-1",
            session_id=kwargs["session_id"],
            filename=kwargs["filename"],
            file_type="md",
            file_size=len(kwargs["content"]),
            chunk_count=0,
            status="queued",
            created_at=datetime(2026, 1, 1),
        )


class _Resolver:
    async def resolve(self, tenant_id):
        from app.session_upload.limits import UploadLimits

        return UploadLimits(upload_max_file_bytes=1024 * 1024, kb_chunk_cap=10000)


async def test_session_upload_commits_auth_before_file_read(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        session.add(
            ChatSession(
                id="session-1",
                owner_user_id="user-1",
                tenant_id="tenant-1",
            )
        )
        await session.commit()

    monkeypatch.setattr(
        session_upload_api, "get_session_upload_service", lambda: _Service()
    )
    monkeypatch.setattr(
        session_upload_api, "get_upload_limit_resolver", lambda: _Resolver()
    )
    timeline: list[str] = []
    async with factory() as db:
        response = await session_upload_api.upload_session_file(
            session_id="session-1",
            file=_ObservingUpload(db, timeline),
            identity=_Identity(),
            db=db,
            _upload_slot=None,
        )

    assert response.status == "queued"
    assert timeline == ["read:no_tx"]
