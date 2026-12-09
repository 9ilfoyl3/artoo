"""Per-session fair upload queue regression coverage."""

from __future__ import annotations

import fakeredis.aioredis
import pytest

from app.pipeline.fair_scheduler import (
    entity_tenant_key,
    ready_key,
    registry_key,
    task_stream_key,
)
from app.session_upload.queue import (
    SESSION_UPLOAD_ENTITY_KIND,
    SESSION_UPLOAD_LANE,
    SESSION_UPLOAD_ROOT_KEY,
    SessionUploadQueue,
    SessionUploadTask,
)

pytestmark = pytest.mark.asyncio


def _queue(
    *,
    target: int = 4,
    max_session: int = 1,
    max_tenant: int = 4,
    client=None,
) -> SessionUploadQueue:
    return SessionUploadQueue(
        redis_client=client
        or fakeredis.aioredis.FakeRedis(decode_responses=False),
        target_parallelism=target,
        max_session_inflight=max_session,
        max_tenant_inflight=max_tenant,
    )


def _task(
    file_id: str = "file-1",
    *,
    session_id: str = "sess-1",
    tenant_id: str | None = "tenant-1",
    owner_user_id: str | None = "user-1",
) -> SessionUploadTask:
    return SessionUploadTask(
        file_id=file_id,
        session_id=session_id,
        tenant_id=tenant_id,
        owner_user_id=owner_user_id,
        object_key=f"sessions/{session_id}/{file_id}.pdf",
        ext="pdf",
        filename=f"{file_id}.pdf",
    )


async def _consume_one(queue: SessionUploadQueue):
    lease = await queue.acquire()
    assert lease is not None
    messages = await queue.consume("worker-1", lease=lease, block_ms=10)
    assert len(messages) == 1
    return lease, messages[0]


async def test_enqueue_roundtrip_and_fair_keys():
    queue = _queue()
    task = _task("file-42", session_id="sess-42", tenant_id="tenant-x")

    message_id = await queue.enqueue(task)

    assert message_id
    assert task.created_at > 0
    assert task.trace_id
    lease, (mid, decoded) = await _consume_one(queue)
    assert mid == message_id
    assert decoded.file_id == "file-42"
    assert decoded.session_id == "sess-42"
    assert lease.entity_id == "sess-42"
    assert lease.tenant_id == "tenant-x"

    stream = task_stream_key(
        SESSION_UPLOAD_LANE,
        "sess-42",
        root_key=SESSION_UPLOAD_ROOT_KEY,
        entity_kind=SESSION_UPLOAD_ENTITY_KIND,
    )
    assert await queue._redis.xlen(stream) == 1
    assert await queue._redis.sismember(
        registry_key(SESSION_UPLOAD_LANE, root_key=SESSION_UPLOAD_ROOT_KEY),
        "sess-42",
    )
    assert await queue._redis.zscore(
        ready_key(SESSION_UPLOAD_LANE, root_key=SESSION_UPLOAD_ROOT_KEY),
        "sess-42",
    ) is not None
    tenant_key = entity_tenant_key(
        SESSION_UPLOAD_LANE, root_key=SESSION_UPLOAD_ROOT_KEY
    )
    assert await queue._redis.hget(tenant_key, "sess-42") == b"tenant-x"

    await queue.ack(mid, lease=lease)
    await queue.release(lease)


async def test_large_session_does_not_block_later_session():
    queue = _queue(target=2, max_session=1)
    for idx in range(20):
        await queue.enqueue(_task(f"a-{idx}", session_id="sess-a"))
    await queue.enqueue(_task("b-0", session_id="sess-b"))

    lease_a, (mid_a, task_a) = await _consume_one(queue)
    assert task_a.session_id == "sess-a"
    await queue.ack(mid_a, lease=lease_a)
    await queue.release(lease_a)

    lease_b, (mid_b, task_b) = await _consume_one(queue)
    assert task_b.session_id == "sess-b"
    await queue.ack(mid_b, lease=lease_b)
    await queue.release(lease_b)


async def test_claim_one_uses_generic_claim_pending_contract():
    """claim_one must bypass SessionUploadQueue's session_id-specific wrapper."""
    queue = _queue(target=2, max_session=1)
    await queue.enqueue(_task("file-claim", session_id="sess-claim"))

    lease, (mid, _task_msg) = await _consume_one(queue)
    claimed = await queue.claim_one(
        "worker-recover",
        lease=lease,
        min_idle_ms=0,
    )

    assert len(claimed) == 1
    assert claimed[0][0] == mid
    assert claimed[0][1].file_id == "file-claim"


async def test_single_session_cap_is_one_by_default():
    queue = _queue(target=4, max_session=1)
    await queue.enqueue(_task("a-0", session_id="sess-a"))
    await queue.enqueue(_task("a-1", session_id="sess-a"))

    lease = await queue.acquire()
    assert lease is not None
    assert await queue.acquire() is None
    await queue.release(lease)


async def test_tenant_cap_rotates_when_multiple_tenants_are_ready():
    queue = _queue(target=2, max_session=1, max_tenant=1)
    await queue.enqueue(
        _task("a-0", session_id="sess-a1", tenant_id="tenant-a")
    )
    await queue.enqueue(
        _task("a-1", session_id="sess-a2", tenant_id="tenant-a")
    )
    await queue.enqueue(
        _task("b-0", session_id="sess-b1", tenant_id="tenant-b")
    )

    leases = [await queue.acquire() for _ in range(2)]
    assert all(lease is not None for lease in leases)
    assert {lease.tenant_id for lease in leases if lease} == {
        "tenant-a",
        "tenant-b",
    }
    assert await queue.acquire() is None


async def test_remove_session_cleans_fair_metadata():
    queue = _queue()
    await queue.enqueue(_task("file-1", session_id="sess-delete"))

    await queue.remove_session("sess-delete")

    stream = task_stream_key(
        SESSION_UPLOAD_LANE,
        "sess-delete",
        root_key=SESSION_UPLOAD_ROOT_KEY,
        entity_kind=SESSION_UPLOAD_ENTITY_KIND,
    )
    assert await queue._redis.xlen(stream) == 0
    assert "sess-delete" not in await queue.registry_snapshot()
    assert await queue.acquire() is None


async def test_session_fair_queue_is_isolated_from_document_fair_queue():
    client = fakeredis.aioredis.FakeRedis(decode_responses=False)
    queue = _queue(client=client)
    await queue.enqueue(_task("session-file", session_id="sess-1"))

    assert await client.zcard("pipeline:fair:fast:ready") == 0
    assert await client.zcard(
        ready_key(SESSION_UPLOAD_LANE, root_key=SESSION_UPLOAD_ROOT_KEY)
    ) == 1
