"""Redis-backed fair scheduling primitives for durable ingestion queues.

The scheduler separates delivery from scheduling policy. It maintains a
least-recently-served ready ZSET, per-entity in-flight leases, and optional
per-tenant in-flight caps. Document ingestion uses ``kb_id`` as the entity;
interactive session uploads use ``session_id``.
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
_ANONYMOUS_TENANT = "__anonymous__"


def task_stream_key(
    lane: str,
    entity_id: str,
    *,
    root_key: str = ROOT_KEY,
    entity_kind: str = "kb",
) -> str:
    return f"{root_key}:{lane}:{entity_kind}:{entity_id}:tasks"


def inflight_key(
    lane: str,
    entity_id: str,
    *,
    root_key: str = ROOT_KEY,
    entity_kind: str = "kb",
) -> str:
    return f"{root_key}:{lane}:{entity_kind}:{entity_id}:inflight"


def registry_key(lane: str, *, root_key: str = ROOT_KEY) -> str:
    return f"{root_key}:{lane}:registry"


def ready_key(lane: str, *, root_key: str = ROOT_KEY) -> str:
    return f"{root_key}:{lane}:ready"


def generation_key(
    lane: str,
    entity_id: str,
    *,
    root_key: str = ROOT_KEY,
    entity_kind: str = "kb",
) -> str:
    return f"{root_key}:{lane}:{entity_kind}:{entity_id}:generation"


def dispatch_sequence_key(lane: str, *, root_key: str = ROOT_KEY) -> str:
    """Monotonic ready-ZSET sequence, independent of wall-clock resolution."""
    return f"{root_key}:{lane}:dispatch-sequence"


def tenant_inflight_key(
    lane: str, tenant_id: str, *, root_key: str = ROOT_KEY
) -> str:
    return f"{root_key}:{lane}:tenant:{tenant_id}:inflight"


def entity_tenant_key(lane: str, *, root_key: str = ROOT_KEY) -> str:
    return f"{root_key}:{lane}:entity-tenants"


@dataclass(frozen=True)
class FairLaneSnapshot:
    """Read-only scheduler snapshot for one lane."""

    lane: str
    ready_kbs: int
    active_leases: int
    oldest_wait_ms: int


@dataclass(frozen=True)
class FairLease:
    """A reserved in-flight slot.

    ``kb_id`` is retained as the compatibility field name from the document
    scheduler. For session uploads it contains the session id.
    """

    lane: str
    kb_id: str
    token: str
    scheduler: "FairIngestionScheduler"
    tenant_id: str | None = None

    @property
    def entity_id(self) -> str:
        return self.kb_id


_ACQUIRE_SCRIPT = """
local now = tonumber(ARGV[1])
local lease_expiry = tonumber(ARGV[2])
local lease_ttl_ms = tonumber(ARGV[3])
local token = ARGV[4]
local target_parallelism = tonumber(ARGV[5])
local max_entity_inflight = tonumber(ARGV[6])
local max_tenant_inflight = tonumber(ARGV[7])
local sequence_key = KEYS[3]
local tenant_prefix = KEYS[4]
local entity_tenants = KEYS[5]

local candidates = redis.call('ZRANGE', KEYS[1], 0, -1)
local ready_count = #candidates
if ready_count == 0 then
  return nil
end

local entity_cap = math.floor(target_parallelism / ready_count)
if entity_cap < 1 then entity_cap = 1 end
if max_entity_inflight > 0 and entity_cap > max_entity_inflight then
  entity_cap = max_entity_inflight
end

local tenant_counts = {}
local tenant_count = 0
for _, entity_id in ipairs(candidates) do
  local tenant_id = redis.call('HGET', entity_tenants, entity_id)
  if not tenant_id or tenant_id == '' then
    tenant_id = '__anonymous__'
  end
  if not tenant_counts[tenant_id] then
    tenant_counts[tenant_id] = true
    tenant_count = tenant_count + 1
  end
end

local tenant_cap = 0
if max_tenant_inflight > 0 then
  tenant_cap = math.floor(target_parallelism / math.max(tenant_count, 1))
  if tenant_cap < 1 then tenant_cap = 1 end
  if tenant_cap > max_tenant_inflight then
    tenant_cap = max_tenant_inflight
  end
end

for _, entity_id in ipairs(candidates) do
  local entity_inflight = KEYS[2] .. ':' .. entity_id .. ':inflight'
  redis.call('ZREMRANGEBYSCORE', entity_inflight, 0, now)
  local active = redis.call('ZCARD', entity_inflight)
  if active < entity_cap then
    local tenant_id = redis.call('HGET', entity_tenants, entity_id)
    if not tenant_id or tenant_id == '' then
      tenant_id = '__anonymous__'
    end
    local tenant_inflight = tenant_prefix .. ':' .. tenant_id .. ':inflight'
    redis.call('ZREMRANGEBYSCORE', tenant_inflight, 0, now)
    local tenant_allowed = true
    if tenant_cap > 0 and redis.call('ZCARD', tenant_inflight) >= tenant_cap then
      tenant_allowed = false
    end
    if tenant_allowed then
      redis.call('ZADD', entity_inflight, lease_expiry, token)
      redis.call('PEXPIRE', entity_inflight, lease_ttl_ms)
      redis.call('ZADD', tenant_inflight, lease_expiry, token)
      redis.call('PEXPIRE', tenant_inflight, lease_ttl_ms)
      local sequence = redis.call('INCR', sequence_key)
      redis.call('ZADD', KEYS[1], sequence, entity_id)
      if tenant_id == '__anonymous__' then
        return {entity_id, ''}
      end
      return {entity_id, tenant_id}
    end
  end
end
return nil
"""


_RELEASE_SCRIPT = """
redis.call('ZREM', KEYS[1], ARGV[1])
redis.call('ZREM', KEYS[2], ARGV[1])
return 1
"""

_RENEW_SCRIPT = """
local score = tonumber(redis.call('ZSCORE', KEYS[1], ARGV[1]))
local now = tonumber(ARGV[3])
if not score or score < now then
  return 0
end
redis.call('ZADD', KEYS[1], ARGV[2], ARGV[1])
redis.call('PEXPIRE', KEYS[1], ARGV[4])
redis.call('ZADD', KEYS[2], ARGV[2], ARGV[1])
redis.call('PEXPIRE', KEYS[2], ARGV[4])
return 1
"""

_ENQUEUE_SCRIPT = """
local message_id = redis.call('XADD', KEYS[1], '*', 'data', ARGV[1])
redis.call('INCR', KEYS[4])
redis.call('SADD', KEYS[2], ARGV[2])
if ARGV[3] ~= '' then
  redis.call('HSET', KEYS[6], ARGV[2], ARGV[3])
end
if not redis.call('ZSCORE', KEYS[3], ARGV[2]) then
  local sequence = redis.call('INCR', KEYS[5])
  redis.call('ZADD', KEYS[3], sequence, ARGV[2])
end
return message_id
"""


class FairIngestionScheduler:
    """Redis-backed work-conserving entity scheduler."""

    def __init__(
        self,
        redis_client: aioredis.Redis,
        *,
        lane: str,
        target_parallelism: int,
        max_kb_inflight: int = 4,
        max_tenant_inflight: int = 0,
        lease_ttl_seconds: float = DEFAULT_LEASE_TTL_SECONDS,
        lease_renew_seconds: float = DEFAULT_LEASE_RENEW_SECONDS,
        root_key: str = ROOT_KEY,
        entity_kind: str = "kb",
    ) -> None:
        self._redis = redis_client
        self.lane = lane
        self.target_parallelism = max(1, target_parallelism)
        self.max_kb_inflight = max(1, max_kb_inflight)
        self.max_entity_inflight = self.max_kb_inflight
        self.max_tenant_inflight = max(0, int(max_tenant_inflight))
        self.lease_ttl_seconds = max(1.0, float(lease_ttl_seconds))
        self.lease_renew_seconds = max(
            0.1, min(float(lease_renew_seconds), self.lease_ttl_seconds / 2)
        )
        self.root_key = root_key
        self.entity_kind = entity_kind

    def stream_key(self, entity_id: str) -> str:
        return task_stream_key(
            self.lane,
            entity_id,
            root_key=self.root_key,
            entity_kind=self.entity_kind,
        )

    def _entity_inflight_key(self, entity_id: str) -> str:
        return inflight_key(
            self.lane,
            entity_id,
            root_key=self.root_key,
            entity_kind=self.entity_kind,
        )

    def _tenant_inflight_key(self, tenant_id: str | None) -> str:
        return tenant_inflight_key(
            self.lane,
            tenant_id or _ANONYMOUS_TENANT,
            root_key=self.root_key,
        )

    def _registry_key(self) -> str:
        return registry_key(self.lane, root_key=self.root_key)

    def _ready_key(self) -> str:
        return ready_key(self.lane, root_key=self.root_key)

    def _generation_key(self, entity_id: str) -> str:
        return generation_key(
            self.lane,
            entity_id,
            root_key=self.root_key,
            entity_kind=self.entity_kind,
        )

    def _sequence_key(self) -> str:
        return dispatch_sequence_key(self.lane, root_key=self.root_key)

    def _entity_tenant_key(self) -> str:
        return entity_tenant_key(self.lane, root_key=self.root_key)

    async def register_entity(
        self, entity_id: str, tenant_id: str | None = None
    ) -> None:
        await self._redis.sadd(self._registry_key(), entity_id)
        sequence = await self._redis.incr(self._sequence_key())
        await self._redis.incr(self._generation_key(entity_id))
        if tenant_id:
            await self._redis.hset(
                self._entity_tenant_key(), entity_id, tenant_id
            )
        await self._redis.zadd(
            self._ready_key(), {entity_id: sequence}, nx=True
        )

    async def register_kb(self, kb_id: str, tenant_id: str | None = None) -> None:
        """Compatibility alias for document migration and tests."""
        await self.register_entity(kb_id, tenant_id)

    async def enqueue_payload(
        self,
        entity_id: str,
        payload: str,
        *,
        tenant_id: str | None = None,
    ) -> str:
        """Atomically append a task and make its entity ready for scheduling."""
        message_id = await self._redis.eval(
            _ENQUEUE_SCRIPT,
            6,
            self.stream_key(entity_id),
            self._registry_key(),
            self._ready_key(),
            self._generation_key(entity_id),
            self._sequence_key(),
            self._entity_tenant_key(),
            payload,
            entity_id,
            tenant_id or "",
        )
        return (
            message_id.decode()
            if isinstance(message_id, bytes)
            else str(message_id)
        )

    async def mark_empty(
        self,
        entity_id: str,
        observed_generation: int | None = None,
        *,
        pending_count: int = 0,
    ) -> bool:
        """Remove an entity from ready if its queue is still empty."""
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
            self._ready_key(),
            self._generation_key(entity_id),
            entity_id,
            observed_generation if observed_generation is not None else -1,
            pending_count,
        )
        return bool(removed)

    async def mark_pending(self, entity_id: str) -> None:
        """Keep/re-add an entity whose Stream is empty but PEL needs recovery."""
        await self._redis.sadd(self._registry_key(), entity_id)
        existing = await self._redis.zscore(self._ready_key(), entity_id)
        if existing is not None:
            return
        sequence = await self._redis.incr(self._sequence_key())
        await self._redis.zadd(self._ready_key(), {entity_id: sequence})

    async def generation(self, entity_id: str) -> int:
        return int(await self._redis.get(self._generation_key(entity_id)) or 0)

    async def remove_entity(self, entity_id: str) -> None:
        """Remove scheduler metadata for a deleted entity."""
        pipe = self._redis.pipeline()
        pipe.zrem(self._ready_key(), entity_id)
        pipe.srem(self._registry_key(), entity_id)
        pipe.hdel(self._entity_tenant_key(), entity_id)
        pipe.delete(self._entity_inflight_key(entity_id))
        pipe.delete(self._generation_key(entity_id))
        await pipe.execute()

    async def acquire(self) -> FairLease | None:
        """Select and reserve the least-recently-served eligible entity."""
        if int(await self._redis.zcard(self._ready_key())) == 0:
            return None
        token = uuid.uuid4().hex
        now_ms = int(time.time() * 1000)
        expiry_ms = now_ms + int(self.lease_ttl_seconds * 1000)
        try:
            selected = await self._redis.eval(
                _ACQUIRE_SCRIPT,
                5,
                self._ready_key(),
                f"{self.root_key}:{self.lane}:{self.entity_kind}",
                self._sequence_key(),
                f"{self.root_key}:{self.lane}:tenant",
                self._entity_tenant_key(),
                now_ms,
                expiry_ms,
                int(self.lease_ttl_seconds * 1000),
                token,
                self.target_parallelism,
                self.max_entity_inflight,
                self.max_tenant_inflight,
            )
        except aioredis.ResponseError as exc:
            logger.warning("fair scheduler Lua unavailable: %s", exc)
            raise
        if not selected:
            return None
        raw_entity = selected[0]
        raw_tenant = selected[1] if len(selected) > 1 else b""
        entity_id = (
            raw_entity.decode()
            if isinstance(raw_entity, bytes)
            else str(raw_entity)
        )
        tenant_id = (
            raw_tenant.decode()
            if isinstance(raw_tenant, bytes)
            else str(raw_tenant)
        ) or None
        return FairLease(
            lane=self.lane,
            kb_id=entity_id,
            token=token,
            scheduler=self,
            tenant_id=tenant_id,
        )

    async def discard_lease(self, lease: FairLease) -> None:
        """Drop a lease without changing least-recently-served ordering."""
        await self._redis.eval(
            _RELEASE_SCRIPT,
            2,
            self._entity_inflight_key(lease.entity_id),
            self._tenant_inflight_key(lease.tenant_id),
            lease.token,
        )

    async def release(self, lease: FairLease) -> None:
        await self._redis.eval(
            _RELEASE_SCRIPT,
            2,
            self._entity_inflight_key(lease.entity_id),
            self._tenant_inflight_key(lease.tenant_id),
            lease.token,
        )

    async def renew(self, lease: FairLease) -> bool:
        """Renew a lease only when the token still owns its in-flight slot."""
        expiry_ms = int((time.time() + self.lease_ttl_seconds) * 1000)
        lease_ttl_ms = int(self.lease_ttl_seconds * 1000)
        still_owned = await self._redis.eval(
            _RENEW_SCRIPT,
            2,
            self._entity_inflight_key(lease.entity_id),
            self._tenant_inflight_key(lease.tenant_id),
            lease.token,
            expiry_ms,
            int(time.time() * 1000),
            lease_ttl_ms,
        )
        if not still_owned:
            logger.warning(
                "fair lease lost before renewal lane=%s entity=%s token=%s",
                lease.lane,
                lease.entity_id,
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
                    "failed to renew fair lease lane=%s entity=%s: %s",
                    lease.lane,
                    lease.entity_id,
                    exc,
                )

    async def snapshot(self) -> FairLaneSnapshot:
        entities = await self._redis.zrange(self._ready_key(), 0, -1)
        active = 0
        for raw_entity in entities:
            entity_id = (
                raw_entity.decode()
                if isinstance(raw_entity, bytes)
                else str(raw_entity)
            )
            active += int(
                await self._redis.zcard(self._entity_inflight_key(entity_id))
            )
        return FairLaneSnapshot(
            lane=self.lane,
            ready_kbs=len(entities),
            active_leases=active,
            oldest_wait_ms=0,
        )
