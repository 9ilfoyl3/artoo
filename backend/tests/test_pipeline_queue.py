"""Per-KB fair ingestion queue regression coverage."""

from __future__ import annotations

import json

import fakeredis.aioredis
import pytest

from app.pipeline.fair_scheduler import inflight_key, task_stream_key
from app.pipeline.queue import QueueStats, TaskMessage, TaskQueue

pytestmark = pytest.mark.asyncio


async def _make_queue(
    *,
    lane: str = "fast",
    target_parallelism: int = 4,
    max_kb_inflight: int = 4,
    client: fakeredis.aioredis.FakeRedis | None = None,
) -> TaskQueue:
    return TaskQueue(
        redis_client=client or fakeredis.aioredis.FakeRedis(decode_responses=False),
        dlq_key="pipeline:dlq",
        group_name="pipeline-workers",
        lane=lane,
        target_parallelism=target_parallelism,
        max_kb_inflight=max_kb_inflight,
    )


def _msg(doc_id: str = "doc-1", **overrides) -> TaskMessage:
    base = dict(
        doc_id=doc_id,
        kb_id="kb-1",
        file_path="/tmp/a.pdf",
        tenant_id="tenant-1",
        object_key="kb-1/a.pdf",
    )
    base.update(overrides)
    return TaskMessage(**base)


async def _enqueue_kb(q: TaskQueue, kb_id: str) -> None:
    """Create/register an empty KB stream for malformed-entry tests."""
    await q._ensure_group(kb_id)
    await q.scheduler.register_kb(kb_id)


# ============================================================
# enqueue / consume round-trip + 序列化
# ============================================================


async def test_enqueue_fills_created_at_and_trace_id():
    """enqueue 未设置 created_at/trace_id 时自动填充。"""
    q = await _make_queue()
    msg = _msg()
    assert msg.created_at == 0.0
    assert msg.trace_id == ""

    mid = await q.enqueue(msg)

    assert isinstance(mid, str) and mid
    assert msg.created_at > 0.0
    assert msg.trace_id  # UUID4 已填充


async def test_enqueue_consume_roundtrip_preserves_all_fields():
    """enqueue → consume 往返：TaskMessage 全字段无损还原。"""
    q = await _make_queue()
    msg = _msg(doc_id="doc-42", retry_count=2)
    await q.enqueue(msg)

    lease = await q.acquire()
    assert lease is not None
    got = await q.consume("worker-1", count=10, block_ms=100, lease=lease)

    assert len(got) == 1
    mid, task = got[0]
    assert isinstance(mid, str)
    assert task.doc_id == "doc-42"
    assert task.kb_id == "kb-1"
    assert task.file_path == "/tmp/a.pdf"
    assert task.retry_count == 2
    assert task.tenant_id == "tenant-1"
    assert task.object_key == "kb-1/a.pdf"
    assert task.trace_id == msg.trace_id
    assert task.created_at == pytest.approx(msg.created_at)


async def test_consume_empty_returns_empty_list():
    """空队列 consume 返回空列表（不抛错）。"""
    q = await _make_queue()
    assert await q.acquire() is None


async def test_consume_only_delivers_new_messages_once():
    """XREADGROUP '>' 语义：已投递消息不会重复投递给新的 consume。"""
    q = await _make_queue()
    await q.enqueue(_msg("doc-a"))
    lease = await q.acquire()
    assert lease is not None
    first = await q.consume("worker-1", count=10, block_ms=100, lease=lease)
    assert len(first) == 1
    # 未 ack，但 '>' 只取未投递过的新消息 → 第二次为空
    second = await q.consume("worker-1", count=10, block_ms=100, lease=lease)
    assert second == []


async def test_claim_one_uses_generic_claim_pending_contract():
    """claim_one must not dispatch to TaskQueue's kb_id-specific wrapper."""
    q = await _make_queue()
    await q.enqueue(_msg("doc-claim"))
    lease = await q.acquire()
    assert lease is not None
    first = await q.consume("worker-1", count=1, block_ms=100, lease=lease)
    assert len(first) == 1

    claimed = await q.claim_one(
        "worker-2",
        lease=lease,
        min_idle_ms=0,
    )

    assert len(claimed) == 1
    assert claimed[0][1].doc_id == "doc-claim"


async def test_consume_malformed_message_is_acked_and_skipped():
    """反序列化失败的消息被自动 ACK 跳过，不阻塞队列且不出现在结果中。"""
    q = await _make_queue()
    # 直接写入结构损坏的消息（缺 data 字段）
    await _enqueue_kb(q, "kb-1")
    await q._redis.xadd(task_stream_key("fast", "kb-1"), {"garbage": "no-data"})

    lease = await q.acquire()
    assert lease is not None
    got = await q.consume("worker-1", count=10, block_ms=100, lease=lease)

    assert got == []
    stats = await q.get_stats()
    # 已被 ACK，pending 为 0
    assert stats.pending_count == 0


# ============================================================
# ack
# ============================================================


async def test_ack_removes_from_pending():
    """ack 后消息从 PEL 移除，pending_count 归零。"""
    q = await _make_queue()
    await q.enqueue(_msg())
    lease = await q.acquire()
    assert lease is not None
    got = await q.consume("worker-1", count=10, block_ms=100, lease=lease)
    mid, _ = got[0]

    before = await q.get_stats()
    assert before.pending_count == 1

    await q.ack(mid, lease=lease)

    after = await q.get_stats()
    assert after.pending_count == 0


# ============================================================
# DLQ move
# ============================================================


async def test_move_to_dlq_writes_dlq_and_acks_original():
    """move_to_dlq：写入 DLQ（含 error/failed_at）并 ACK 原消息。"""
    q = await _make_queue()
    await q.enqueue(_msg("doc-dlq"))
    lease = await q.acquire()
    assert lease is not None
    got = await q.consume("worker-1", count=10, block_ms=100, lease=lease)
    mid, task = got[0]

    await q.move_to_dlq(mid, task, "boom", lease=lease)

    stats = await q.get_stats()
    assert stats.dlq_length == 1
    assert stats.pending_count == 0  # 原消息已 ACK

    # 校验 DLQ 内容
    entries = await q._redis.xrange(q._dlq_key)
    assert len(entries) == 1
    _dlq_id, fields = entries[0]
    raw = fields.get(b"data") or fields.get("data")
    data = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
    assert data["doc_id"] == "doc-dlq"
    assert data["error"] == "boom"
    assert "failed_at" in data


# ============================================================
# claim_pending（XAUTOCLAIM 崩溃恢复）
# ============================================================


async def test_claim_pending_recovers_orphaned_messages():
    """崩溃恢复：consumer 消费但未 ACK 的消息，可被另一 consumer 认领。"""
    q = await _make_queue()
    await q.enqueue(_msg("doc-orphan"))
    # worker-dead 消费后"崩溃"（未 ack）
    lease = await q.acquire()
    assert lease is not None
    dead = await q.consume("worker-dead", count=10, block_ms=100, lease=lease)
    assert len(dead) == 1

    # worker-recover 认领 idle >= 0 的 pending 消息
    claimed = await q.claim_pending(
        "worker-recover", kb_id="kb-1", min_idle_ms=0
    )

    assert len(claimed) == 1
    _mid, task = claimed[0]
    assert task.doc_id == "doc-orphan"


async def test_claim_pending_no_orphans_returns_empty():
    """无孤儿消息时 claim_pending 返回空。"""
    q = await _make_queue()
    await q.enqueue(_msg())
    lease = await q.acquire()
    assert lease is not None
    got = await q.consume("worker-1", count=10, block_ms=100, lease=lease)
    await q.ack(got[0][0], lease=lease)

    claimed = await q.claim_pending(
        "worker-recover", kb_id="kb-1", min_idle_ms=0
    )
    assert claimed == []


async def test_claim_pending_poison_pill_moves_to_dlq_and_calls_callback():
    """毒消息兜底：投递次数超过 max_delivery_count → 进 DLQ + 回调，且不返回给调用方。"""
    q = await _make_queue()
    await q.enqueue(_msg("doc-poison"))
    # 首投：consume 使 delivery_count = 1
    lease = await q.acquire()
    assert lease is not None
    await q.consume("worker-dead", count=10, block_ms=100, lease=lease)

    poison_calls: list[tuple[str, str]] = []

    async def on_poison(task: TaskMessage, reason: str) -> None:
        poison_calls.append((task.doc_id, reason))

    # max_delivery_count=1：认领会使投递次数变为 2 > 1 → 判定毒消息
    claimed = await q.claim_pending(
        "worker-recover",
        kb_id="kb-1",
        min_idle_ms=0,
        max_delivery_count=1,
        on_poison_pill=on_poison,
    )

    assert claimed == []  # 毒消息被剔除，不交给调用方处理
    stats = await q.get_stats()
    assert stats.dlq_length == 1
    assert len(poison_calls) == 1
    assert poison_calls[0][0] == "doc-poison"
    assert "poison-pill" in poison_calls[0][1]


async def test_claim_pending_within_delivery_limit_is_returned():
    """投递次数未超限的消息被正常认领返回（不误判为毒消息）。"""
    q = await _make_queue()
    await q.enqueue(_msg("doc-ok"))
    lease = await q.acquire()
    assert lease is not None
    await q.consume("worker-dead", count=10, block_ms=100, lease=lease)

    # 认领后 delivery_count = 2，max=5 未超限
    claimed = await q.claim_pending(
        "worker-recover", kb_id="kb-1", min_idle_ms=0, max_delivery_count=5
    )

    assert len(claimed) == 1
    assert claimed[0][1].doc_id == "doc-ok"


async def test_claim_pending_poison_callback_failure_does_not_break():
    """毒消息回调抛错不影响主流程：消息仍进 DLQ，claim_pending 正常返回。"""
    q = await _make_queue()
    await q.enqueue(_msg("doc-poison"))
    lease = await q.acquire()
    assert lease is not None
    await q.consume("worker-dead", count=10, block_ms=100, lease=lease)

    async def bad_callback(task: TaskMessage, reason: str) -> None:
        raise RuntimeError("callback boom")

    claimed = await q.claim_pending(
        "worker-recover",
        kb_id="kb-1",
        min_idle_ms=0,
        max_delivery_count=1,
        on_poison_pill=bad_callback,
    )

    assert claimed == []
    stats = await q.get_stats()
    assert stats.dlq_length == 1


# ============================================================
# get_stats
# ============================================================


async def test_get_stats_reports_stream_pending_and_dlq():
    """get_stats 汇总 stream 长度、pending 数、活跃 consumer 与 DLQ 长度。"""
    q = await _make_queue()
    await q.enqueue(_msg("d1", kb_id="kb-a"))
    await q.enqueue(_msg("d2", kb_id="kb-b"))

    # 消费一条不 ack → pending=1
    lease = await q.acquire()
    assert lease is not None
    got = await q.consume("worker-1", count=1, block_ms=100, lease=lease)
    assert len(got) == 1

    stats = await q.get_stats()
    assert isinstance(stats, QueueStats)
    assert stats.stream_length == 2
    assert stats.pending_count == 1
    assert stats.active_workers >= 1
    assert stats.dlq_length == 0


async def test_get_stats_empty_queue():
    """空队列统计全 0。"""
    q = await _make_queue()
    stats = await q.get_stats()
    assert stats.stream_length == 0
    assert stats.pending_count == 0
    assert stats.dlq_length == 0


async def test_remove_ready_if_drained_removes_empty_kb():
    """Drain cleanup must use the same ready-key namespace as the scheduler."""
    q = await _make_queue()
    await q.enqueue(_msg("doc-drain", kb_id="kb-drain"))
    lease = await q.acquire()
    assert lease is not None
    got = await q.consume("worker-1", lease=lease)
    await q.ack(got[0][0], lease=lease)
    assert await q.remove_ready_if_drained("kb-drain") is True
    assert await q._redis.zscore("pipeline:fair:fast:ready", "kb-drain") is None


async def test_remove_kb_clears_fair_queue_state():
    """Deleting a KB removes its Stream, registry entry, and scheduling keys."""
    q = await _make_queue()
    await q.enqueue(_msg("doc-delete", kb_id="kb-delete"))

    await q.remove_kb("kb-delete")

    assert await q._redis.xlen(task_stream_key("fast", "kb-delete")) == 0
    assert "kb-delete" not in await q.registry_snapshot()
    assert await q._redis.zscore("pipeline:fair:fast:ready", "kb-delete") is None
    assert await q._redis.exists(inflight_key("fast", "kb-delete")) == 0
