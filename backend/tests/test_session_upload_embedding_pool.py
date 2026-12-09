"""Interactive and batch Embedding gates must not share process-local slots."""

from __future__ import annotations

import asyncio

import pytest

from app.pipeline import concurrency

pytestmark = pytest.mark.asyncio


async def test_document_and_session_embedding_pools_are_independent(monkeypatch):
    concurrency.reset_for_tests()
    monkeypatch.setattr(
        concurrency,
        "get_settings",
        lambda: type(
            "S",
            (),
            {
                "pipeline_embed_concurrency": 1,
                "session_upload_embed_concurrency": 1,
                "pipeline_ocr_concurrency": 1,
                "pipeline_asr_concurrency": 1,
            },
        )(),
    )

    document = concurrency.get_embed_semaphore("document")
    session = concurrency.get_embed_semaphore("session")
    await document.acquire()
    await session.acquire()

    async def wait_session_slot():
        async with session:
            return True

    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(wait_session_slot(), timeout=0.02)

    document.release()
    session.release()

    async with document:
        async with session:
            assert True
