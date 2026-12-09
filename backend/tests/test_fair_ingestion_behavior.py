"""End-to-end scheduling behavior for per-KB fair ingestion."""

from __future__ import annotations

import asyncio

import fakeredis.aioredis
import pytest

from app.pipeline.queue import TaskMessage, TaskQueue

pytestmark = pytest.mark.asyncio


async def _queue(*, target: int = 4) -> TaskQueue:
    return TaskQueue(
        redis_client=fakeredis.aioredis.FakeRedis(decode_responses=False),
        lane="fast",
        target_parallelism=target,
        max_kb_inflight=4,
    )


def _task(doc_id: str, kb_id: str) -> TaskMessage:
    return TaskMessage(
        doc_id=doc_id,
        kb_id=kb_id,
        file_path=f"/tmp/{doc_id}.pdf",
        object_key=f"{kb_id}/{doc_id}.pdf",
    )


async def test_large_kb_does_not_block_second_kb():
    """A 130-doc KB must not finish before a later single-doc KB starts."""
    queue = await _queue(target=2)
    for idx in range(130):
        await queue.enqueue(_task(f"a-{idx}", "kb-a"))
    await queue.enqueue(_task("b-0", "kb-b"))

    order: list[str] = []
    for _ in range(2):
        lease = await queue.acquire()
        assert lease is not None
        messages = await queue.consume("worker-1", lease=lease, block_ms=10)
        assert len(messages) == 1
        order.append(messages[0][1].kb_id)
        await queue.release(lease)

    assert order == ["kb-a", "kb-b"]


async def test_single_kb_remains_parallel():
    """With one KB ready, all available slots may be used by that KB."""
    queue = await _queue(target=4)
    for idx in range(4):
        await queue.enqueue(_task(f"a-{idx}", "kb-a"))

    leases = [await queue.acquire() for _ in range(4)]
    assert all(lease is not None for lease in leases)
    assert all(lease.kb_id == "kb-a" for lease in leases if lease)
    assert await queue.acquire() is None


async def test_two_kbs_interleave_when_slots_free():
    """Two backlogged KBs share slots instead of one draining first."""
    queue = await _queue(target=2)
    for idx in range(6):
        await queue.enqueue(_task(f"a-{idx}", "kb-a"))
        await queue.enqueue(_task(f"b-{idx}", "kb-b"))

    order: list[str] = []
    for _ in range(6):
        lease = await queue.acquire()
        assert lease is not None
        messages = await queue.consume("worker-1", lease=lease, block_ms=10)
        assert len(messages) == 1
        order.append(messages[0][1].kb_id)
        await queue.release(lease)

    assert order == ["kb-a", "kb-b", "kb-a", "kb-b", "kb-a", "kb-b"]
