"""Per-KB fair scheduling primitives for document ingestion.

The scheduler separates durable task delivery (Redis Streams) from scheduling
policy. It keeps a least-recently-served ready ZSET and a per-KB in-flight ZSET,
so a KB with a long folder upload cannot monopolize every worker slot.

This module contains coordination state only. Task payloads and consumer groups
remain owned by ``TaskQueue``.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import redis.asyncio as aioredis

logger = logging.getLogger("pipeline.fair_scheduler")

ROOT_KEY = "pipeline:fair"
DEFAULT_LEASE_TTL_SECONDS = 90.0
DEFAULT_LEASE_RENEW_SECONDS = 30.0


def task_stream_key(lane: str, kb_id: str) -> str:
    return f"{ROOT_KEY}:{lane}:kb:{kb_id}:tasks"


def inflight_key(lane: str, kb_id: str) -> str:
    return f"{ROOT_KEY}:{lane}:kb:{kb_id}:inflight"


def registry_key(lane: str) -> str:
    return f"{ROOT_KEY}:{lane}:registry"


def ready_key(lane: str) -> str:
    return f"{ROOT_KEY}:{lane}:ready"


def generation_key(lane: str, kb_id: str) -> str:
    return f"{ROOT_KEY}:{lane}:kb:{kb_id}:generation"


def dispatch_sequence_key(lane: str) -> str:
    """Monotonic ready-ZSET sequence, independent of wall-clock resolution."""
    return f"{ROOT_KEY}:{lane}:dispatch-sequence"


@dataclass(frozen=True)
class FairLaneSnapshot:
    """Read-only scheduler snapshot for one lane."""

    lane: str
    ready_kbs: int
    active_leases: int
    # Compatibility field: ordering uses a monotonic sequence, so exact
    # wall-clock wait time is not exposed here.
    oldest_wait_ms: int


@dataclass(frozen=True)
class FairLease:
    """A reserved per-KB in-flight slot."""

    lane: str
    kb_id: str
    token: str
    scheduler: "FairIngestionScheduler"


_ACQUIRE_SCRIPT = """
local now = tonumber(ARGV[1])
local lease_expiry = tonumber(ARGV[2])
local lease_ttl_ms = tonumber(ARGV[3])
local token = ARGV[4]
local target_parallelism = tonumber(ARGV[5])
local max_kb_inflight = tonumber(ARGV[6])
local sequence_key = KEYS[3]

local ready_count = redis.call('ZCARD', KEYS[1])
local cap = math.floor(target_parallelism / math.max(ready_count, 1))
if cap < 1 then cap = 1 end
if cap > max_kb_inflight then cap = max_kb_inflight end
local candidates = redis.call('ZRANGE', KEYS[1], 0, -1)
for _, kb_id in ipairs(candidates) do
  local kb_inflight = KEYS[2] .. ':' .. kb_id .. ':inflight'
  redis.call('ZREMRANGEBYSCORE', kb_inflight, 0, now)
  local active = redis.call('ZCARD', kb_inflight)
  if active < cap then
    redis.call('ZADD', kb_inflight, lease_expiry, token)
    redis.call('PEXPIRE', kb_inflight, lease_ttl_ms)
    -- Advance only the selected KB. This is the round-robin decision point;
    -- other ready KBs keep their older scores and are selected next.
    local sequence = redis.call('INCR', sequence_key)
    redis.call('ZADD', KEYS[1], sequence, kb_id)
    return kb_id
  end
end
return nil
"""


_RELEASE_SCRIPT = """
redis.call('ZREM', KEYS[1], ARGV[1])
return 1
"""

_ENQUEUE_SCRIPT = """
local message_id = redis.call('XADD', KEYS[1], '*', 'data', ARGV[1])
redis.call('INCR', KEYS[4])
redis.call('SADD', KEYS[2], ARGV[2])
if not redis.call('ZSCORE', KEYS[3], ARGV[2]) then
  local sequence = redis.call('INCR', KEYS[5])
  redis.call('ZADD', KEYS[3], sequence, ARGV[2])
end
return message_id
"""


class FairIngestionScheduler:
    """Redis-backed work-conserving per-KB scheduler."""

    def __init__(
        self,
        redis_client: aioredis.Redis,
        *,
        lane: str,
        target_parallelism: int,
        max_kb_inflight: int = 4,
        lease_ttl_seconds: float = DEFAULT_LEASE_TTL_SECONDS,
        lease_renew_seconds: float = DEFAULT_LEASE_RENEW_SECONDS,
    ) -> None:
        self._redis = redis_client
        self.lane = lane
        self.target_parallelism = max(1, target_parallelism)
        self.max_kb_inflight = max(1, max_kb_inflight)
        self.lease_ttl_seconds = max(1.0, float(lease_ttl_seconds))
        self.lease_renew_seconds = max(
            0.1, min(float(lease_renew_seconds), self.lease_ttl_seconds / 2)
        )

    def stream_key(self, kb_id: str) -> str:
        return task_stream_key(self.lane, kb_id)

    async def register_kb(self, kb_id: str) -> None:
        await self._redis.sadd(registry_key(self.lane), kb_id)
        sequence = await self._redis.incr(dispatch_sequence_key(self.lane))
        await self._redis.incr(generation_key(self.lane, kb_id))
        # Add membership without changing an existing ready score. NX cannot
        # re-add a KB whose drained cleanup raced with this enqueue, so add
        # missing membership after the generation bump.
        await self._redis.zadd(ready_key(self.lane), {kb_id: sequence}, nx=True)

    async def enqueue_payload(self, kb_id: str, payload: str) -> str:
        """Atomically append a task and make its KB ready for scheduling."""
        message_id = await self._redis.eval(
            _ENQUEUE_SCRIPT,
            5,
            task_stream_key(self.lane, kb_id),
            registry_key(self.lane),
            ready_key(self.lane),
            generation_key(self.lane, kb_id),
            dispatch_sequence_key(self.lane),
            payload,
            kb_id,
        )
        return (
            message_id.decode()
            if isinstance(message_id, bytes)
            else str(message_id)
        )

    async def mark_empty(
        self,
        kb_id: str,
        observed_generation: int | None = None,
        *,
        pending_count: int = 0,
    ) -> bool:
        """Remove a KB from ready if its queue is still empty.

        The generation check prevents an enqueue racing with the empty check from
        losing readiness.
        """
        script = """
        local current = tonumber(redis.call('GET', KEYS[2]) or '0')
        local observed = tonumber(ARGV[2])
        local pending = tonumber(ARGV[3])
        if pending > 0 then
          return 0
        end
        if observed >= 0 and current ~= observed then
          return 0
        end
        redis.call('ZREM', KEYS[1], ARGV[1])
        return 1
        """
        removed = await self._redis.eval(
            script,
            2,
            ready_key(self.lane),
            generation_key(self.lane, kb_id),
            kb_id,
            observed_generation if observed_generation is not None else -1,
            pending_count,
        )
        return bool(removed)

    async def mark_pending(self, kb_id: str) -> None:
        """Keep/re-add a KB whose new Stream is empty but PEL still needs recovery."""
        await self._redis.sadd(registry_key(self.lane), kb_id)
        existing = await self._redis.zscore(ready_key(self.lane), kb_id)
        if existing is not None:
            return
        sequence = await self._redis.incr(dispatch_sequence_key(self.lane))
        await self._redis.zadd(ready_key(self.lane), {kb_id: sequence})

    async def discard_lease(self, lease: FairLease) -> None:
        """Drop a lease without advancing least-recently-served order.

        Used when a selected KB has no new message but still has PEL work held by
        another consumer. Advancing its ready score would let a hot empty KB
        repeatedly jump ahead of KBs with new work.
        """
        await self._redis.eval(
            _RELEASE_SCRIPT,
            1,
            inflight_key(self.lane, lease.kb_id),
            lease.token,
        )

    async def generation(self, kb_id: str) -> int:
        return int(await self._redis.get(generation_key(self.lane, kb_id)) or 0)

    async def acquire(self) -> FairLease | None:
        """Select and reserve the least-recently-served eligible KB."""
        if int(await self._redis.zcard(ready_key(self.lane))) == 0:
            return None
        token = uuid.uuid4().hex
        now_ms = int(time.time() * 1000)
        expiry_ms = now_ms + int(self.lease_ttl_seconds * 1000)
        try:
            kb_id = await self._redis.eval(
                _ACQUIRE_SCRIPT,
                3,
                ready_key(self.lane),
                f"{ROOT_KEY}:{self.lane}:kb",
                dispatch_sequence_key(self.lane),
                now_ms,
                expiry_ms,
                int(self.lease_ttl_seconds * 1000),
                token,
                self.target_parallelism,
                self.max_kb_inflight,
            )
        except aioredis.ResponseError as exc:
            # fakeredis without Lua support is a test-only limitation. Production
            # Redis executes the script; refusing to fall back keeps scheduling
            # semantics identical in tests and deployments.
            logger.warning("fair scheduler Lua unavailable: %s", exc)
            raise
        if kb_id is None:
            return None
        return FairLease(
            lane=self.lane,
            kb_id=kb_id.decode() if isinstance(kb_id, bytes) else str(kb_id),
            token=token,
            scheduler=self,
        )

    async def release(self, lease: FairLease) -> None:
        await self._redis.eval(
            _RELEASE_SCRIPT,
            1,
            inflight_key(self.lane, lease.kb_id),
            lease.token,
        )

    async def renew(self, lease: FairLease) -> bool:
        """Renew a lease only when the token still owns its in-flight slot."""
        expiry_ms = int((time.time() + self.lease_ttl_seconds) * 1000)
        script = """
        local score = tonumber(redis.call('ZSCORE', KEYS[1], ARGV[1]))
        local now = tonumber(ARGV[3])
        if not score or score < now then
          return 0
        end
        redis.call('ZADD', KEYS[1], ARGV[2], ARGV[1])
        redis.call('PEXPIRE', KEYS[1], ARGV[4])
        return 1
        """
        lease_ttl_ms = int(self.lease_ttl_seconds * 1000)
        still_owned = await self._redis.eval(
            script,
            1,
            inflight_key(self.lane, lease.kb_id),
            lease.token,
            expiry_ms,
            int(time.time() * 1000),
            lease_ttl_ms,
        )
        if not still_owned:
            logger.warning(
                "fair lease lost before renewal lane=%s kb_id=%s token=%s",
                lease.lane,
                lease.kb_id,
                lease.token,
            )
        return bool(still_owned)

    @asynccontextmanager
    async def hold(self, lease: FairLease) -> AsyncIterator[FairLease]:
        """Keep a lease alive and always release it on exit."""
        task = asyncio.create_task(self._renew_loop(lease))
        try:
            yield lease
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await self.release(lease)

    async def _renew_loop(self, lease: FairLease) -> None:
        while True:
            await asyncio.sleep(self.lease_renew_seconds)
            try:
                if not await self.renew(lease):
                    return
            except Exception as exc:  # noqa: BLE001 - lease expiry is the fallback
                logger.warning(
                    "failed to renew fair lease lane=%s kb_id=%s: %s",
                    lease.lane,
                    lease.kb_id,
                    exc,
                )

    async def snapshot(self) -> FairLaneSnapshot:
        ready = int(await self._redis.zcard(ready_key(self.lane)))
        active = 0
        kbs = await self._redis.zrange(ready_key(self.lane), 0, -1)
        for raw_kb in kbs:
            kb_id = raw_kb.decode() if isinstance(raw_kb, bytes) else str(raw_kb)
            count = int(await self._redis.zcard(inflight_key(self.lane, kb_id)))
            active += count
        return FairLaneSnapshot(
            lane=self.lane,
            ready_kbs=ready,
            active_leases=active,
            oldest_wait_ms=0,
        )
