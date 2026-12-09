"""Migrate legacy ingestion Streams into per-KB fair scheduling queues.

This is a one-shot deployment helper for fair-queue cutovers. It supports the
document KB lanes (``--target document``, default) and the interactive session
attachment lane (``--target session``). It assumes the old worker has been
stopped and the corresponding new worker has not started.

The migration is deliberately copy-then-switch:

1. Read every undelivered legacy Stream entry after the group's
   ``last-delivered-id``.
2. Read residual consumer-group PEL entries through ``XPENDING``.
3. Decode each task with the existing ``TaskMessageCodec``.
4. Rebuild entries into ``pipeline:fair:{lane}:kb:{kb_id}:tasks`` using a
   deterministic target ID derived from the legacy message ID.
5. Register KBs and rebuild the ready ZSET.
6. Verify per-entity counts, then optionally delete legacy Streams/groups.

Recreating messages is intentional: legacy delivery counts and PEL ownership
must not leak into the new scheduler, otherwise an old retried message can be
treated as a poison pill immediately after cutover. Deterministic target IDs
make interrupted migrations safe to rerun without duplicating tasks.

Usage::

    # Stop API enqueue and the old worker first.
    python -m scripts.migrate_fair_ingestion_queues --dry-run
    python -m scripts.migrate_fair_ingestion_queues --yes

    # Session attachments use the same script with an explicit target.
    python -m scripts.migrate_fair_ingestion_queues --target session --dry-run
    python -m scripts.migrate_fair_ingestion_queues --target session --yes

    # After the new worker starts and the new queues pass acceptance checks:
    python -m scripts.migrate_fair_ingestion_queues --cleanup --yes
    python -m scripts.migrate_fair_ingestion_queues --target session --cleanup --yes

Use ``--redis-url`` or ``REDIS_URL`` to override the configured Redis.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import sys
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import redis.asyncio as aioredis

_backend_dir = Path(__file__).resolve().parent.parent
if str(_backend_dir) not in sys.path:
    sys.path.insert(0, str(_backend_dir))

from app.config import get_settings  # noqa: E402
from app.pipeline.fair_scheduler import (  # noqa: E402
    dispatch_sequence_key,
    entity_tenant_key,
    generation_key,
    inflight_key,
    ready_key,
    registry_key,
    task_stream_key,
)
from app.pipeline.queue import TaskMessage, TaskMessageCodec  # noqa: E402
from app.session_upload.queue import (  # noqa: E402
    SESSION_UPLOAD_ENTITY_KIND,
    SESSION_UPLOAD_GROUP_NAME,
    SESSION_UPLOAD_LANE,
    SESSION_UPLOAD_ROOT_KEY,
    SessionUploadTaskCodec,
)

logger = logging.getLogger("migrate_fair_ingestion_queues")

@dataclass(frozen=True)
class _LegacySpec:
    lane: str
    stream_key: str
    group_name: str


_LEGACY_SPECS = (
    _LegacySpec("fast", "pipeline:tasks", "pipeline-workers"),
    _LegacySpec("slow", "pipeline:tasks:slow", "pipeline-workers"),
)
_SESSION_LEGACY_SPEC = _LegacySpec(
    SESSION_UPLOAD_LANE,
    "session_upload:tasks",
    SESSION_UPLOAD_GROUP_NAME,
)
MIGRATION_MARKER_KEY = "pipeline:fair:migration:legacy-v1"
MIGRATION_JOURNAL_KEY = "pipeline:fair:migration:legacy-v1:journal"
SESSION_MIGRATION_MARKER_KEY = (
    "session_upload:fair:migration:legacy-v1"
)
SESSION_MIGRATION_JOURNAL_KEY = (
    "session_upload:fair:migration:legacy-v1:journal"
)


def _fair_keys(lane: str, kb_id: str) -> tuple[str, str, str]:
    """Return task stream, inflight ZSET, and generation key."""
    return (
        task_stream_key(lane, kb_id),
        inflight_key(lane, kb_id),
        generation_key(lane, kb_id),
    )


def _registry_key(lane: str) -> str:
    return registry_key(lane)


def _ready_key(lane: str) -> str:
    return ready_key(lane)


def _decode_fields(raw_fields: dict[Any, Any]) -> dict[str, str]:
    """Normalize Redis field keys/values to strings for XADD."""
    out: dict[str, str] = {}
    for key, value in raw_fields.items():
        k = key.decode() if isinstance(key, bytes) else str(key)
        v = value.decode() if isinstance(value, bytes) else str(value)
        out[k] = v
    return out


def _payload_identity(raw_fields: dict[str, str], field: str) -> str:
    """Return a stable identity field from a legacy JSON payload."""
    raw = raw_fields.get("data")
    if raw is None:
        raise ValueError("legacy entry has no data field")
    obj = json.loads(raw)
    identity = obj.get(field)
    if not identity:
        raise ValueError(f"legacy payload has no {field}")
    return str(identity)


def _payload_doc_id(raw_fields: dict[str, str]) -> str:
    return _payload_identity(raw_fields, "doc_id")


def _payload_file_id(raw_fields: dict[str, str]) -> str:
    return _payload_identity(raw_fields, "file_id")


def _entry_stream_id(raw_id: Any) -> str:
    return raw_id.decode() if isinstance(raw_id, bytes) else str(raw_id)


def _stream_id_sort_key(stream_id: str) -> tuple[int, int]:
    ms, _, seq = stream_id.partition("-")
    return int(ms), int(seq or 0)


def _fair_message_id(legacy_message_id: str) -> str:
    """Derive a deterministic, monotonically safe Stream ID.

    Redis requires IDs to increase within a Stream. Keep the legacy millisecond
    and sequence ordering; fold a digest into the low bits only to distinguish
    entries that share both components.
    """
    legacy_ms, _, legacy_seq = legacy_message_id.partition("-")
    digest = hashlib.blake2b(
        legacy_message_id.encode(), digest_size=4
    ).digest()
    low = int.from_bytes(digest, "big") & ((1 << 22) - 1)
    if low == 0:
        low = 1
    # Redis Stream IDs have exactly two components. Keep the legacy sequence in
    # the high bits so differing source entries remain ordered; use the digest
    # only to disambiguate entries sharing both millisecond and sequence.
    derived_seq = (int(legacy_seq or 0) << 20) | (low & ((1 << 20) - 1))
    if derived_seq == 0:
        derived_seq = 1
    return f"{int(legacy_ms)}-{derived_seq}"


def _info_value(info: dict[Any, Any], key: str) -> Any:
    return info.get(key, info.get(key.encode()))


async def _group_last_delivered_id(
    redis: aioredis.Redis, spec: _LegacySpec
) -> tuple[str | None, int]:
    """Return ``(last_delivered_id, pending_count)`` for the legacy group."""
    try:
        groups = await redis.xinfo_groups(spec.stream_key)
    except aioredis.ResponseError:
        return None, 0
    for group in groups:
        name = _info_value(group, "name")
        if isinstance(name, bytes):
            name = name.decode()
        if name != spec.group_name:
            continue
        last_id = _info_value(group, "last-delivered-id")
        return (
            _entry_stream_id(last_id) if last_id is not None else "0-0",
            int(_info_value(group, "pending") or 0),
        )
    return None, 0


def _pending_entry_id(entry: Any) -> str:
    if isinstance(entry, dict):
        raw_id = (
            entry.get("message_id")
            or entry.get(b"message_id")
            or entry.get("id")
            or entry.get(b"id")
        )
    else:
        raw_id = entry[0]
    if raw_id is None:
        raise RuntimeError(f"cannot read pending message id from {entry!r}")
    return _entry_stream_id(raw_id)


async def _pending_ids(
    redis: aioredis.Redis, spec: _LegacySpec, pending_count: int
) -> set[str]:
    """Enumerate PEL ids without changing ownership (safe for dry-run)."""
    if pending_count <= 0:
        return set()
    ids: set[str] = set()
    cursor = "-"
    while len(ids) < pending_count:
        rows = await redis.xpending_range(
            name=spec.stream_key,
            groupname=spec.group_name,
            min=cursor,
            max="+",
            count=min(500, pending_count - len(ids)),
        )
        if not rows:
            break
        for row in rows:
            mid = _pending_entry_id(row)
            if mid == cursor:
                continue
            ids.add(mid)
        next_cursor = f"({_pending_entry_id(rows[-1])}"
        if next_cursor == cursor:
            break
        cursor = next_cursor
    return ids


async def _read_entries_by_id(
    redis: aioredis.Redis, stream_key: str, ids: set[str]
) -> dict[str, dict[str, str]]:
    """Read exact Stream entries for a set of message ids."""
    out: dict[str, dict[str, str]] = {}
    for mid in sorted(ids, key=_stream_id_sort_key):
        rows = await redis.xrange(stream_key, min=mid, max=mid, count=1)
        for entry_id, raw_fields in rows:
            out[_entry_stream_id(entry_id)] = _decode_fields(raw_fields)
    return out


async def _read_legacy_entries(
    redis: aioredis.Redis,
    spec: _LegacySpec,
    *,
    identity_field: str = "doc_id",
) -> tuple[list[tuple[str, str, dict[str, str], str]], Counter[str]]:
    """Read pending and never-delivered entries for one legacy lane.

    Historical entries at or before ``last-delivered-id`` are intentionally
    ignored unless they remain in the PEL. The current queue ACKs without
    deleting entries, so copying the whole Stream would replay completed work.

    Returns ``(entries, source_counts)`` where each entry is
    ``(legacy_message_id, doc_id, fields, source)`` and source is ``stream`` or
    ``pel``.
    """
    entries: list[tuple[str, str, dict[str, str], str]] = []
    by_message_id: dict[str, tuple[str, str, dict[str, str], str]] = {}
    source_counts: Counter[str] = Counter()

    last_delivered, pending_count = await _group_last_delivered_id(redis, spec)
    min_id = f"({last_delivered}" if last_delivered else "-"
    rows = await redis.xrange(spec.stream_key, min=min_id, max="+")
    for msg_id, raw_fields in rows:
        mid = _entry_stream_id(msg_id)
        fields = _decode_fields(raw_fields)
        identity = _payload_identity(fields, identity_field)
        by_message_id[mid] = (mid, identity, fields, "stream")
        source_counts["stream"] += 1

    pending_ids = await _pending_ids(redis, spec, pending_count)
    pending_rows = await _read_entries_by_id(redis, spec.stream_key, pending_ids)
    missing_pending = pending_ids - pending_rows.keys()
    if missing_pending:
        logger.warning(
            "lane %s has %d PEL entries no longer present in the Stream: %s",
            spec.lane,
            len(missing_pending),
            ", ".join(sorted(missing_pending, key=_stream_id_sort_key)[:10]),
        )
    for mid, fields in pending_rows.items():
        identity = _payload_identity(fields, identity_field)
        by_message_id.setdefault(mid, (mid, identity, fields, "pel"))
        source_counts["pel"] += 1

    entries.extend(
        by_message_id[mid]
        for mid in sorted(by_message_id, key=_stream_id_sort_key)
    )
    return entries, source_counts


async def _expected_fair_counts(
    redis: aioredis.Redis,
    entries_by_lane: dict[
        str, list[tuple[str, str, dict[str, str], str]]
    ],
) -> dict[tuple[str, str], int]:
    expected: Counter[tuple[str, str]] = Counter()
    for lane, entries in entries_by_lane.items():
        for _mid, _doc_id, fields, _source in entries:
            task = TaskMessageCodec().decode("migration", fields)
            if task is None:
                raise RuntimeError(f"cannot decode legacy task in lane={lane}")
            expected[(lane, task[1].kb_id)] += 1
    return dict(expected)


async def _enqueue_fair_task(
    redis: aioredis.Redis,
    lane: str,
    legacy_message_id: str,
    task: TaskMessage,
    fields: dict[str, str],
) -> bool:
    """Add one task and make its KB ready for scheduling.

    The deterministic ID makes reruns idempotent when the script runs as a
    single instance, as required by the cutover procedure.
    """
    task_stream, _inflight, _generation = _fair_keys(lane, task.kb_id)
    fair_id = _fair_message_id(legacy_message_id)
    journal_member = f"{lane}:{legacy_message_id}"
    if await redis.sismember(MIGRATION_JOURNAL_KEY, journal_member):
        return False
    existing = await redis.xrange(task_stream, min=fair_id, max=fair_id, count=1)
    if existing:
        await redis.sadd(_registry_key(lane), task.kb_id)
        if await redis.zscore(_ready_key(lane), task.kb_id) is None:
            sequence = await redis.incr(dispatch_sequence_key(lane))
            await redis.zadd(_ready_key(lane), {task.kb_id: sequence})
        await redis.incr(generation_key(lane, task.kb_id))
        await redis.sadd(MIGRATION_JOURNAL_KEY, journal_member)
        return False
    # The script is single-instance and runs with the old worker stopped, so
    # this check-then-add has no competing producer. The deterministic ID makes
    # reruns idempotent under that operational contract.
    await redis.xadd(task_stream, fields, id=fair_id)
    await redis.sadd(_registry_key(lane), task.kb_id)
    sequence = await redis.incr(dispatch_sequence_key(lane))
    await redis.zadd(_ready_key(lane), {task.kb_id: sequence})
    await redis.incr(generation_key(lane, task.kb_id))
    # Journal last: a crash before this point is repaired by the existing-entry
    # branch above, while a consumed entry after this point is never replayed.
    await redis.sadd(MIGRATION_JOURNAL_KEY, journal_member)
    return True


async def _migrate_lane(
    redis: aioredis.Redis,
    spec: _LegacySpec,
    entries: list[tuple[str, str, dict[str, str], str]],
    *,
    dry_run: bool,
) -> tuple[dict[str, int], int]:
    counts: Counter[str] = Counter()
    inserted = 0
    for legacy_message_id, doc_id, fields, source in entries:
        parsed = TaskMessageCodec().decode("migration", fields)
        if parsed is None:
            raise RuntimeError(f"cannot decode task doc_id={doc_id}")
        task = parsed[1]
        if not task.kb_id:
            raise RuntimeError(f"task {doc_id} has empty kb_id")
        counts[task.kb_id] += 1
        if not dry_run:
            if await _enqueue_fair_task(
                redis, spec.lane, legacy_message_id, task, fields
            ):
                inserted += 1
    return dict(counts), inserted


def _session_fair_keys(session_id: str) -> tuple[str, str, str]:
    return (
        task_stream_key(
            SESSION_UPLOAD_LANE,
            session_id,
            root_key=SESSION_UPLOAD_ROOT_KEY,
            entity_kind=SESSION_UPLOAD_ENTITY_KIND,
        ),
        inflight_key(
            SESSION_UPLOAD_LANE,
            session_id,
            root_key=SESSION_UPLOAD_ROOT_KEY,
            entity_kind=SESSION_UPLOAD_ENTITY_KIND,
        ),
        generation_key(
            SESSION_UPLOAD_LANE,
            session_id,
            root_key=SESSION_UPLOAD_ROOT_KEY,
            entity_kind=SESSION_UPLOAD_ENTITY_KIND,
        ),
    )


def _session_registry_key() -> str:
    return registry_key(
        SESSION_UPLOAD_LANE, root_key=SESSION_UPLOAD_ROOT_KEY
    )


def _session_ready_key() -> str:
    return ready_key(SESSION_UPLOAD_LANE, root_key=SESSION_UPLOAD_ROOT_KEY)


async def _enqueue_session_fair_task(
    redis: aioredis.Redis,
    legacy_message_id: str,
    task,
    fields: dict[str, str],
) -> bool:
    task_stream, _inflight, _generation = _session_fair_keys(task.session_id)
    fair_id = _fair_message_id(legacy_message_id)
    journal_member = f"{SESSION_UPLOAD_LANE}:{legacy_message_id}"
    tenant_scope = (
        task.tenant_id or task.owner_user_id or "__anonymous__"
    )
    if await redis.sismember(SESSION_MIGRATION_JOURNAL_KEY, journal_member):
        return False
    existing = await redis.xrange(task_stream, min=fair_id, max=fair_id, count=1)
    if existing:
        await redis.sadd(_session_registry_key(), task.session_id)
        await redis.hset(
            entity_tenant_key(
                SESSION_UPLOAD_LANE, root_key=SESSION_UPLOAD_ROOT_KEY
            ),
            task.session_id,
            tenant_scope,
        )
        if await redis.zscore(_session_ready_key(), task.session_id) is None:
            sequence = await redis.incr(
                dispatch_sequence_key(
                    SESSION_UPLOAD_LANE, root_key=SESSION_UPLOAD_ROOT_KEY
                )
            )
            await redis.zadd(
                _session_ready_key(), {task.session_id: sequence}
            )
        await redis.incr(
            generation_key(
                SESSION_UPLOAD_LANE,
                task.session_id,
                root_key=SESSION_UPLOAD_ROOT_KEY,
                entity_kind=SESSION_UPLOAD_ENTITY_KIND,
            )
        )
        await redis.sadd(SESSION_MIGRATION_JOURNAL_KEY, journal_member)
        return False

    await redis.xadd(task_stream, fields, id=fair_id)
    await redis.sadd(_session_registry_key(), task.session_id)
    await redis.hset(
        entity_tenant_key(
            SESSION_UPLOAD_LANE, root_key=SESSION_UPLOAD_ROOT_KEY
        ),
        task.session_id,
        tenant_scope,
    )
    sequence = await redis.incr(
        dispatch_sequence_key(
            SESSION_UPLOAD_LANE, root_key=SESSION_UPLOAD_ROOT_KEY
        )
    )
    await redis.zadd(_session_ready_key(), {task.session_id: sequence})
    await redis.incr(
        generation_key(
            SESSION_UPLOAD_LANE,
            task.session_id,
            root_key=SESSION_UPLOAD_ROOT_KEY,
            entity_kind=SESSION_UPLOAD_ENTITY_KIND,
        )
    )
    await redis.sadd(SESSION_MIGRATION_JOURNAL_KEY, journal_member)
    return True


async def _migrate_session_lane(
    redis: aioredis.Redis,
    entries: list[tuple[str, str, dict[str, str], str]],
    *,
    dry_run: bool,
) -> tuple[dict[str, int], int]:
    counts: Counter[str] = Counter()
    inserted = 0
    codec = SessionUploadTaskCodec()
    for legacy_message_id, file_id, fields, _source in entries:
        parsed = codec.decode("migration", fields)
        if parsed is None:
            raise RuntimeError(
                f"cannot decode legacy session task file_id={file_id}"
            )
        task = parsed[1]
        if not task.session_id:
            raise RuntimeError(
                f"session task {file_id} has empty session_id"
            )
        counts[task.session_id] += 1
        if not dry_run and await _enqueue_session_fair_task(
            redis, legacy_message_id, task, fields
        ):
            inserted += 1
    return dict(counts), inserted


async def _verify_session_migration(
    redis: aioredis.Redis,
    expected: dict[str, int],
) -> list[str]:
    problems: list[str] = []
    tenant_map = entity_tenant_key(
        SESSION_UPLOAD_LANE, root_key=SESSION_UPLOAD_ROOT_KEY
    )
    for session_id, count in expected.items():
        task_stream, _inflight, _generation = _session_fair_keys(session_id)
        actual = await redis.xlen(task_stream)
        if actual != count:
            problems.append(
                f"session/{session_id}: expected {count} entries, "
                f"found {actual} in {task_stream}"
            )
        if not await redis.sismember(_session_registry_key(), session_id):
            problems.append(
                f"session/{session_id}: missing from fair registry"
            )
        if await redis.zscore(_session_ready_key(), session_id) is None:
            problems.append(
                f"session/{session_id}: missing from fair ready ZSET"
            )
        if not await redis.hexists(tenant_map, session_id):
            problems.append(
                f"session/{session_id}: missing tenant mapping"
            )
    return problems


async def _session_migration_is_verified(redis: aioredis.Redis) -> bool:
    status = await redis.hget(SESSION_MIGRATION_MARKER_KEY, "status")
    if isinstance(status, bytes):
        status = status.decode()
    return status == "verified"


async def _record_verified_session_migration(
    redis: aioredis.Redis,
    expected: dict[str, int],
    inserted: int,
) -> None:
    await redis.hset(
        SESSION_MIGRATION_MARKER_KEY,
        mapping={
            "status": "verified",
            "verified_at": str(time.time()),
            "inserted_total": str(inserted),
            "expected": json.dumps(dict(sorted(expected.items()))),
        },
    )


async def _cleanup_legacy_session(redis: aioredis.Redis) -> None:
    await redis.delete(_SESSION_LEGACY_SPEC.stream_key)
    logger.info(
        "deleted legacy session Stream %s",
        _SESSION_LEGACY_SPEC.stream_key,
    )


async def _verify(
    redis: aioredis.Redis,
    expected: dict[tuple[str, str], int],
) -> list[str]:
    problems: list[str] = []
    for (lane, kb_id), count in expected.items():
        task_stream, _inflight, _generation = _fair_keys(lane, kb_id)
        actual = await redis.xlen(task_stream)
        if actual != count:
            problems.append(
                f"{lane}/{kb_id}: expected {count} entries, found {actual} in {task_stream}"
            )
        if not await redis.sismember(_registry_key(lane), kb_id):
            problems.append(f"{lane}/{kb_id}: KB missing from registry")
        if await redis.zscore(_ready_key(lane), kb_id) is None:
            problems.append(f"{lane}/{kb_id}: KB missing from ready ZSET")
    return problems


async def _migration_is_verified(redis: aioredis.Redis) -> bool:
    status = await redis.hget(MIGRATION_MARKER_KEY, "status")
    if isinstance(status, bytes):
        status = status.decode()
    return status == "verified"


async def _record_verified_migration(
    redis: aioredis.Redis,
    expected: dict[tuple[str, str], int],
    inserted: int,
) -> None:
    await redis.hset(
        MIGRATION_MARKER_KEY,
        mapping={
            "status": "verified",
            "verified_at": str(time.time()),
            "inserted_total": str(inserted),
            "expected": json.dumps(
                {
                    f"{lane}:{kb_id}": count
                    for (lane, kb_id), count in sorted(expected.items())
                }
            ),
        },
    )


async def _cleanup_legacy(redis: aioredis.Redis) -> None:
    for spec in _LEGACY_SPECS:
        await redis.delete(spec.stream_key)
        logger.info("deleted legacy Stream %s", spec.stream_key)


async def _run_session_migration(
    redis: aioredis.Redis, args: argparse.Namespace
) -> int:
    if args.cleanup:
        if args.dry_run:
            logger.error("--cleanup cannot be combined with --dry-run")
            return 2
        if not await _session_migration_is_verified(redis):
            logger.error(
                "refusing session cleanup: no verified migration marker"
            )
            return 4
        if not args.yes:
            if not sys.stdin.isatty():
                logger.error("refusing non-interactive cleanup without --yes")
                return 2
            answer = input("Delete legacy session upload Stream? [y/N] ")
            if answer.strip().lower() not in {"y", "yes"}:
                logger.info("session cleanup cancelled")
                return 1
        await _cleanup_legacy_session(redis)
        return 0

    if await _session_migration_is_verified(redis):
        logger.info(
            "session fair-queue migration is already verified; run with "
            "--target session --cleanup after acceptance"
        )
        return 0

    entries, source_counts = await _read_legacy_entries(
        redis,
        _SESSION_LEGACY_SPEC,
        identity_field="file_id",
    )
    logger.info(
        "legacy session lane: stream=%d pel=%d unique=%d",
        source_counts["stream"],
        source_counts["pel"],
        len(entries),
    )
    expected: Counter[str] = Counter()
    codec = SessionUploadTaskCodec()
    for _mid, file_id, fields, _source in entries:
        parsed = codec.decode("migration", fields)
        if parsed is None:
            raise RuntimeError(
                f"cannot decode legacy session task file_id={file_id}"
            )
        expected[parsed[1].session_id] += 1
    expected_dict = dict(expected)

    if args.dry_run:
        logger.info(
            "dry-run: would migrate %d session task(s) across %d session(s)",
            sum(expected_dict.values()),
            len(expected_dict),
        )
        for session_id, count in sorted(expected_dict.items()):
            logger.info("dry-run: session/%s -> %d task(s)", session_id, count)
        return 0

    if not args.yes:
        if not sys.stdin.isatty():
            logger.error("refusing non-interactive migration without --yes")
            return 2
        answer = input(
            "Migrate legacy session upload queue into fair queues? [y/N] "
        )
        if answer.strip().lower() not in {"y", "yes"}:
            logger.info("session migration cancelled")
            return 1

    _counts, inserted = await _migrate_session_lane(
        redis, entries, dry_run=False
    )
    problems = await _verify_session_migration(redis, expected_dict)
    if problems:
        for problem in problems:
            logger.error("verification failed: %s", problem)
        return 3
    await _record_verified_session_migration(
        redis, expected_dict, inserted
    )
    logger.info(
        "session fair-queue migration verification passed (inserted=%d)",
        inserted,
    )
    logger.info(
        "legacy session key retained for rollback; rerun with --target "
        "session --cleanup after acceptance"
    )
    return 0


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    redis_url = args.redis_url or settings.redis_url
    redis = aioredis.from_url(redis_url, decode_responses=False)
    try:
        await redis.ping()
        logger.info("connected to Redis for fair-queue migration")
        if getattr(args, "target", "document") == "session":
            return await _run_session_migration(redis, args)
        if args.cleanup:
            if args.dry_run:
                logger.error("--cleanup cannot be combined with --dry-run")
                return 2
            if not await _migration_is_verified(redis):
                logger.error(
                    "refusing cleanup: no verified fair-queue migration marker"
                )
                return 4
            if not args.yes:
                if not sys.stdin.isatty():
                    logger.error("refusing non-interactive cleanup without --yes")
                    return 2
                answer = input("Delete legacy ingestion Streams? [y/N] ")
                if answer.strip().lower() not in {"y", "yes"}:
                    logger.info("cleanup cancelled")
                    return 1
            await _cleanup_legacy(redis)
            logger.info("legacy keys removed after operator-accepted cutover")
            return 0
        if await _migration_is_verified(redis):
            logger.info(
                "fair-queue migration is already verified; run with --cleanup "
                "after new-worker acceptance"
            )
            return 0
        legacy_specs = [
            spec if isinstance(spec, _LegacySpec) else _LegacySpec(*spec)
            for spec in _LEGACY_SPECS
        ]
        entries_by_lane: dict[
            str, list[tuple[str, str, dict[str, str], str]]
        ] = {}
        source_counts_by_lane: dict[str, Counter[str]] = {}
        for spec in legacy_specs:
            entries, source_counts = await _read_legacy_entries(redis, spec)
            entries_by_lane[spec.lane] = entries
            source_counts_by_lane[spec.lane] = source_counts
            logger.info(
                "legacy lane %s: stream=%d pel=%d unique=%d",
                spec.lane,
                source_counts["stream"],
                source_counts["pel"],
                len(entries),
            )

        expected = await _expected_fair_counts(redis, entries_by_lane)
        if args.dry_run:
            total = sum(expected.values())
            logger.info("dry-run: would migrate %d unique task(s)", total)
            for (lane, kb_id), count in sorted(expected.items()):
                logger.info("dry-run: %s/%s -> %d task(s)", lane, kb_id, count)
            return 0

        if not args.yes:
            if not sys.stdin.isatty():
                logger.error("refusing non-interactive migration without --yes")
                return 2
            answer = input("Migrate legacy ingestion queues into fair queues? [y/N] ")
            if answer.strip().lower() not in {"y", "yes"}:
                logger.info("migration cancelled")
                return 1

        migrated: dict[str, dict[str, int]] = {}
        inserted_total = 0
        for spec in legacy_specs:
            migrated[spec.lane], inserted = await _migrate_lane(
                redis,
                spec,
                entries_by_lane[spec.lane],
                dry_run=False,
            )
            inserted_total += inserted
            logger.info(
                "migrated lane %s: inserted=%d already_migrated=%d",
                spec.lane,
                inserted,
                len(entries_by_lane[spec.lane]) - inserted,
            )

        problems = await _verify(redis, expected)
        if problems:
            for problem in problems:
                logger.error("verification failed: %s", problem)
            return 3
        logger.info(
            "fair-queue migration verification passed (inserted=%d)",
            inserted_total,
        )
        await _record_verified_migration(redis, expected, inserted_total)
        logger.info(
            "legacy keys retained for rollback; rerun with --cleanup after "
            "new-worker acceptance"
        )
        return 0
    finally:
        await redis.aclose()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Migrate legacy Streams into fair document/session queues"
    )
    parser.add_argument(
        "--target",
        choices=("document", "session"),
        default="document",
        help="queue family to migrate (default: document)",
    )
    parser.add_argument("--redis-url", default="", help="override REDIS_URL")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="read and report only; writes nothing",
    )
    parser.add_argument(
        "--cleanup",
        action="store_true",
        help="cleanup-only: delete legacy Streams after a verified migration",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="skip interactive confirmation",
    )
    return parser


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return asyncio.run(run(build_parser().parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
