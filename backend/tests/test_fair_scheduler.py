"""Fair ingestion scheduler regression coverage."""

from __future__ import annotations

import asyncio

import fakeredis.aioredis
import pytest

from app.pipeline.fair_scheduler import FairIngestionScheduler, inflight_key

pytestmark = pytest.mark.asyncio


def _scheduler(
    *,
    target_parallelism: int = 4,
    max_kb_inflight: int = 4,
    lane: str = "fast",
) -> FairIngestionScheduler:
    return FairIngestionScheduler(
        fakeredis.aioredis.FakeRedis(decode_responses=False),
        lane=lane,
        target_parallelism=target_parallelism,
        max_kb_inflight=max_kb_inflight,
        lease_ttl_seconds=1.0,
        lease_renew_seconds=0.1,
    )


async def test_round_robin_across_ready_kbs():
    scheduler = _scheduler(target_parallelism=1, max_kb_inflight=1)
    await scheduler.register_kb("kb-a")
    await scheduler.register_kb("kb-b")

    first = await scheduler.acquire()
    assert first is not None
    await scheduler.release(first)
    second = await scheduler.acquire()
    assert second is not None
    assert {first.kb_id, second.kb_id} == {"kb-a", "kb-b"}


async def test_single_kb_borrows_all_available_slots():
    scheduler = _scheduler(target_parallelism=3, max_kb_inflight=3)
    await scheduler.register_kb("kb-a")

    leases = [await scheduler.acquire() for _ in range(3)]
    assert all(lease is not None for lease in leases)
    assert await scheduler.acquire() is None


async def test_multiple_kbs_split_slots_evenly():
    scheduler = _scheduler(target_parallelism=2, max_kb_inflight=2)
    await scheduler.register_kb("kb-a")
    await scheduler.register_kb("kb-b")

    first = await scheduler.acquire()
    second = await scheduler.acquire()
    assert first is not None and second is not None
    assert {first.kb_id, second.kb_id} == {"kb-a", "kb-b"}
    assert await scheduler.acquire() is None


async def test_expired_lease_is_reclaimed():
    scheduler = _scheduler(target_parallelism=1, max_kb_inflight=1)
    await scheduler.register_kb("kb-a")
    lease = await scheduler.acquire()
    assert lease is not None
    assert await scheduler.acquire() is None
    await asyncio.sleep(1.1)
    replacement = await scheduler.acquire()
    assert replacement is not None
    assert replacement.kb_id == "kb-a"


async def test_generation_guard_preserves_new_enqueue():
    scheduler = _scheduler()
    await scheduler.register_kb("kb-a")
    observed = await scheduler.generation("kb-a")
    await scheduler.register_kb("kb-a")
    assert not await scheduler.mark_empty("kb-a", observed)
    assert (await scheduler.snapshot()).ready_kbs == 1


async def test_snapshot_reports_ready_and_active():
    scheduler = _scheduler(target_parallelism=2, max_kb_inflight=2)
    await scheduler.register_kb("kb-a")
    await scheduler.register_kb("kb-b")
    lease = await scheduler.acquire()
    assert lease is not None
    snap = await scheduler.snapshot()
    assert snap.ready_kbs == 2
    assert snap.active_leases == 1
    assert snap.oldest_wait_ms == 0


async def test_renew_extends_inflight_key_ttl():
    scheduler = _scheduler(target_parallelism=1, max_kb_inflight=1)
    await scheduler.register_kb("kb-a")
    lease = await scheduler.acquire()
    assert lease is not None

    key = inflight_key("fast", "kb-a")
    await scheduler._redis.pexpire(key, 50)
    assert await scheduler.renew(lease)
    assert await scheduler._redis.pttl(key) > 500


async def test_acquire_advances_only_selected_kb():
    scheduler = _scheduler(target_parallelism=2, max_kb_inflight=2)
    await scheduler.register_kb("kb-a")
    await scheduler.register_kb("kb-b")
    first = await scheduler.acquire()
    second = await scheduler.acquire()
    assert first is not None and second is not None
    assert {first.kb_id, second.kb_id} == {"kb-a", "kb-b"}
    await scheduler.release(first)
    third = await scheduler.acquire()
    assert third is not None
    assert third.kb_id == first.kb_id
