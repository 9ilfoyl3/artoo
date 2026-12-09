"""Regression coverage for the one-shot fair-ingestion queue migration."""

from __future__ import annotations

import argparse
import json
import os

os.environ.setdefault("JWT_SECRET", "unit-test-jwt-secret-please-use-32bytes-min")

import fakeredis.aioredis
import pytest

from app.pipeline.queue import TaskMessage, TaskMessageCodec
from app.pipeline.stream_queue import RedisStreamQueue
from scripts import migrate_fair_ingestion_queues as migration
from app.session_upload.queue import SessionUploadTask, SessionUploadTaskCodec

pytestmark = pytest.mark.asyncio


def _params(
    *,
    dry_run: bool = False,
    cleanup: bool = False,
    yes: bool = True,
    target: str = "document",
) -> argparse.Namespace:
    return argparse.Namespace(
        redis_url="redis://unused",
        dry_run=dry_run,
        cleanup=cleanup,
        yes=yes,
        target=target,
    )


def _task(doc_id: str, kb_id: str, filename: str = "a.pdf") -> TaskMessage:
    return TaskMessage(
        doc_id=doc_id,
        kb_id=kb_id,
        file_path=f"/tmp/{filename}",
        tenant_id="tenant-1",
        object_key=f"{kb_id}/{filename}",
    )


async def _add_legacy(
    redis,
    spec: migration._LegacySpec,
    task: TaskMessage,
    *,
    consume: bool = False,
) -> str:
    queue = RedisStreamQueue[TaskMessage](
        redis_client=redis,
        codec=TaskMessageCodec(),
        stream_key=spec.stream_key,
        dlq_key="pipeline:dlq",
        group_name=spec.group_name,
    )
    await queue._ensure_group()
    message_id = await queue.enqueue(task)
    if consume:
        await queue.consume("legacy-worker", count=1, block_ms=50)
    return message_id


def _session_task(
    file_id: str, session_id: str, tenant_id: str = "tenant-1"
) -> SessionUploadTask:
    return SessionUploadTask(
        file_id=file_id,
        session_id=session_id,
        tenant_id=tenant_id,
        owner_user_id="user-1",
        object_key=f"sessions/{session_id}/{file_id}.pdf",
        ext="pdf",
        filename=f"{file_id}.pdf",
    )


async def _add_legacy_session(redis, task: SessionUploadTask) -> str:
    queue = RedisStreamQueue[SessionUploadTask](
        redis_client=redis,
        codec=SessionUploadTaskCodec(),
        stream_key=migration._SESSION_LEGACY_SPEC.stream_key,
        dlq_key="session_upload:dlq",
        group_name=migration._SESSION_LEGACY_SPEC.group_name,
    )
    await queue._ensure_group()
    return await queue.enqueue(task)


async def _fair_entries(redis, lane: str, kb_id: str):
    task_stream, _inflight, _generation = migration._fair_keys(lane, kb_id)
    return await redis.xrange(task_stream)


async def _decode_fair_doc_ids(redis, lane: str, kb_id: str) -> list[str]:
    entries = await _fair_entries(redis, lane, kb_id)
    out: list[str] = []
    for _mid, fields in entries:
        raw = fields.get(b"data") or fields.get("data")
        data = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
        out.append(data["doc_id"])
    return out


async def test_read_legacy_entries_ignores_acked_history(monkeypatch):
    """ACKed history remains in the Stream but must not be replayed."""
    redis = fakeredis.aioredis.FakeRedis(decode_responses=False)
    fast = migration._LegacySpec("fast", "pipeline:tasks", "pipeline-workers")

    await _add_legacy(redis, fast, _task("done-1", "kb-a"))
    queue = RedisStreamQueue[TaskMessage](
        redis_client=redis,
        codec=TaskMessageCodec(),
        stream_key=fast.stream_key,
        dlq_key="pipeline:dlq",
        group_name=fast.group_name,
    )
    await queue._ensure_group()
    first = await queue.consume("legacy-worker", count=1, block_ms=50)
    await queue.ack(first[0][0])
    await _add_legacy(redis, fast, _task("new-2", "kb-a"))

    entries, counts = await migration._read_legacy_entries(redis, fast)
    assert counts["stream"] == 1
    assert counts["pel"] == 0
    assert [e[1] for e in entries] == ["new-2"]


async def test_read_legacy_entries_includes_new_and_pel(monkeypatch):
    """Never-delivered and unacknowledged entries are migrated."""
    redis = fakeredis.aioredis.FakeRedis(decode_responses=False)
    fast = migration._LegacySpec("fast", "pipeline:tasks", "pipeline-workers")

    await _add_legacy(redis, fast, _task("pel-1", "kb-a"), consume=True)
    await _add_legacy(redis, fast, _task("new-1", "kb-b"))

    entries, counts = await migration._read_legacy_entries(redis, fast)
    assert counts["pel"] == 1
    assert counts["stream"] == 1
    assert sorted(e[1] for e in entries) == ["new-1", "pel-1"]


async def test_migrate_lane_rerun_is_idempotent(monkeypatch):
    """A rerun skips copied IDs instead of replaying duplicate tasks."""
    redis = fakeredis.aioredis.FakeRedis(decode_responses=False)
    fast = migration._LegacySpec("fast", "pipeline:tasks", "pipeline-workers")

    await _add_legacy(redis, fast, _task("doc-1", "kb-a"))
    await _add_legacy(redis, fast, _task("doc-2", "kb-a"))
    entries, _ = await migration._read_legacy_entries(redis, fast)

    first, inserted_first = await migration._migrate_lane(
        redis, fast, entries, dry_run=False
    )
    second, inserted_second = await migration._migrate_lane(
        redis, fast, entries, dry_run=False
    )

    assert first == {"kb-a": 2}
    assert second == {"kb-a": 2}
    assert inserted_first == 2
    assert inserted_second == 0
    assert sorted(await _decode_fair_doc_ids(redis, "fast", "kb-a")) == [
        "doc-1",
        "doc-2",
    ]


async def test_existing_entry_repairs_ready_state_after_interrupted_migration():
    """A copy followed by a crash before journaling must not strand the KB."""
    redis = fakeredis.aioredis.FakeRedis(decode_responses=False)
    fast = migration._LegacySpec("fast", "pipeline:tasks", "pipeline-workers")
    await _add_legacy(redis, fast, _task("doc-1", "kb-a"))
    entries, _ = await migration._read_legacy_entries(redis, fast)

    await migration._migrate_lane(redis, fast, entries, dry_run=False)
    await redis.srem(migration.MIGRATION_JOURNAL_KEY, f"fast:{entries[0][0]}")
    await redis.srem(migration._registry_key("fast"), "kb-a")
    await redis.zrem(migration._ready_key("fast"), "kb-a")

    _, inserted = await migration._migrate_lane(redis, fast, entries, dry_run=False)

    assert inserted == 0
    assert await redis.sismember(migration._registry_key("fast"), "kb-a")
    assert await redis.zscore(migration._ready_key("fast"), "kb-a") is not None
    assert await redis.xlen(migration._fair_keys("fast", "kb-a")[0]) == 1


async def test_cleanup_keeps_legacy_keys_by_default(monkeypatch):
    """The default migration retains legacy keys for rollback."""
    redis = fakeredis.aioredis.FakeRedis(decode_responses=False)
    fast = migration._LegacySpec("fast", "pipeline:tasks", "pipeline-workers")
    await _add_legacy(redis, fast, _task("doc-1", "kb-a"))

    args = _params(dry_run=False, cleanup=False, yes=True)
    monkeypatch.setattr(migration, "_LEGACY_SPECS", (fast,))
    monkeypatch.setattr(
        migration,
        "get_settings",
        lambda: type("S", (), {"redis_url": "redis://unused"})(),
    )
    original_from_url = migration.aioredis.from_url

    def fake_from_url(_url: str, **_kwargs):
        return redis

    monkeypatch.setattr(migration.aioredis, "from_url", fake_from_url)
    try:
        rc = await migration.run(args)
    finally:
        monkeypatch.setattr(migration.aioredis, "from_url", original_from_url)

    assert rc == 0
    assert await redis.exists(fast.stream_key)
    assert await redis.xlen(migration._fair_keys("fast", "kb-a")[0]) == 1


async def test_cleanup_is_a_separate_verified_phase(monkeypatch):
    """Explicit cleanup removes legacy keys only after a verified migration."""
    redis = fakeredis.aioredis.FakeRedis(decode_responses=False)
    fast = migration._LegacySpec("fast", "pipeline:tasks", "pipeline-workers")
    await _add_legacy(redis, fast, _task("doc-1", "kb-a"))

    monkeypatch.setattr(migration, "_LEGACY_SPECS", (fast,))
    monkeypatch.setattr(
        migration,
        "get_settings",
        lambda: type("S", (), {"redis_url": "redis://unused"})(),
    )

    def fake_from_url(_url: str, **_kwargs):
        return redis

    monkeypatch.setattr(migration.aioredis, "from_url", fake_from_url)
    assert await migration.run(_params()) == 0
    assert await redis.exists(fast.stream_key)
    assert await migration._migration_is_verified(redis)

    assert await migration.run(_params(cleanup=True)) == 0
    assert not await redis.exists(fast.stream_key)
    assert await redis.xlen(migration._fair_keys("fast", "kb-a")[0]) == 1


async def test_cleanup_refuses_without_verified_marker(monkeypatch):
    """Cleanup must not delete legacy backlog before a successful migration."""
    redis = fakeredis.aioredis.FakeRedis(decode_responses=False)
    fast = migration._LegacySpec("fast", "pipeline:tasks", "pipeline-workers")
    await _add_legacy(redis, fast, _task("doc-1", "kb-a"))

    monkeypatch.setattr(migration, "_LEGACY_SPECS", (fast,))
    monkeypatch.setattr(
        migration,
        "get_settings",
        lambda: type("S", (), {"redis_url": "redis://unused"})(),
    )
    monkeypatch.setattr(
        migration.aioredis,
        "from_url",
        lambda _url, **_kwargs: redis,
    )

    assert await migration.run(_params(cleanup=True)) == 4
    assert await redis.exists(fast.stream_key)


async def test_cleanup_never_replays_consumed_fair_tasks(monkeypatch):
    """The cleanup phase must not recreate tasks already drained by the worker."""
    redis = fakeredis.aioredis.FakeRedis(decode_responses=False)
    fast = migration._LegacySpec("fast", "pipeline:tasks", "pipeline-workers")
    await _add_legacy(redis, fast, _task("doc-1", "kb-a"))

    monkeypatch.setattr(migration, "_LEGACY_SPECS", (fast,))
    monkeypatch.setattr(
        migration,
        "get_settings",
        lambda: type("S", (), {"redis_url": "redis://unused"})(),
    )
    monkeypatch.setattr(
        migration.aioredis,
        "from_url",
        lambda _url, **_kwargs: redis,
    )

    assert await migration.run(_params()) == 0
    fair_stream = migration._fair_keys("fast", "kb-a")[0]
    await redis.delete(fair_stream)

    assert await migration.run(_params(cleanup=True)) == 0
    assert await redis.xlen(fair_stream) == 0


async def test_migration_sets_fair_generation(monkeypatch):
    """Migrated KBs must be schedulable by the production fair scheduler."""
    redis = fakeredis.aioredis.FakeRedis(decode_responses=False)
    fast = migration._LegacySpec("fast", "pipeline:tasks", "pipeline-workers")
    await _add_legacy(redis, fast, _task("doc-1", "kb-a"))

    monkeypatch.setattr(migration, "_LEGACY_SPECS", (fast,))
    monkeypatch.setattr(
        migration,
        "get_settings",
        lambda: type("S", (), {"redis_url": "redis://unused"})(),
    )
    monkeypatch.setattr(
        migration.aioredis,
        "from_url",
        lambda _url, **_kwargs: redis,
    )

    rc = await migration.run(_params(yes=True))
    assert rc == 0
    generation = await redis.get("pipeline:fair:fast:kb:kb-a:generation")
    assert int(generation) >= 1


async def test_session_migration_builds_fair_queues(monkeypatch):
    redis = fakeredis.aioredis.FakeRedis(decode_responses=False)
    await _add_legacy_session(redis, _session_task("file-a1", "session-a"))
    await _add_legacy_session(redis, _session_task("file-a2", "session-a"))
    await _add_legacy_session(
        redis,
        _session_task("file-b1", "session-b", tenant_id="tenant-b"),
    )

    monkeypatch.setattr(
        migration,
        "get_settings",
        lambda: type("S", (), {"redis_url": "redis://unused"})(),
    )
    monkeypatch.setattr(
        migration.aioredis,
        "from_url",
        lambda _url, **_kwargs: redis,
    )

    assert await migration.run(_params(target="session")) == 0
    assert await migration._session_migration_is_verified(redis)
    assert await redis.xlen(
        migration._session_fair_keys("session-a")[0]
    ) == 2
    assert await redis.xlen(
        migration._session_fair_keys("session-b")[0]
    ) == 1
    tenant_map = migration.entity_tenant_key(
        migration.SESSION_UPLOAD_LANE,
        root_key=migration.SESSION_UPLOAD_ROOT_KEY,
    )
    assert await redis.hget(tenant_map, "session-b") == b"tenant-b"


async def test_session_cleanup_does_not_replay_consumed_tasks(monkeypatch):
    redis = fakeredis.aioredis.FakeRedis(decode_responses=False)
    await _add_legacy_session(redis, _session_task("file-a1", "session-a"))

    monkeypatch.setattr(
        migration,
        "get_settings",
        lambda: type("S", (), {"redis_url": "redis://unused"})(),
    )
    monkeypatch.setattr(
        migration.aioredis,
        "from_url",
        lambda _url, **_kwargs: redis,
    )

    assert await migration.run(_params(target="session")) == 0
    fair_stream = migration._session_fair_keys("session-a")[0]
    await redis.delete(fair_stream)

    assert await migration.run(
        _params(target="session", cleanup=True)
    ) == 0
    assert await redis.xlen(fair_stream) == 0
    assert not await redis.exists(
        migration._SESSION_LEGACY_SPEC.stream_key
    )
