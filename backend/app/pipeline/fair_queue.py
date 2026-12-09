"""Generic durable fair queue built on Redis Streams.

This class owns Stream delivery, PEL recovery, retries, DLQ writes, and
per-entity leases. Business queues provide a codec plus entity and tenant key
functions.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from typing import Generic, TypeVar

import redis.asyncio as aioredis
from redis.backoff import ExponentialBackoff
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from redis.retry import Retry

from app.pipeline.fair_scheduler import (
    DEFAULT_LEASE_RENEW_SECONDS,
    DEFAULT_LEASE_TTL_SECONDS,
    ROOT_KEY,
    FairIngestionScheduler,
    FairLaneSnapshot,
    FairLease,
    entity_tenant_key,
    ready_key,
    registry_key,
    task_stream_key,
)
from app.pipeline.stream_queue import QueueStats, RedisStreamQueue, StreamCodec

logger = logging.getLogger("pipeline.fair_queue")

T = TypeVar("T")


class FairStreamQueue(Generic[T]):
    """Fair Redis Stream queue with optional tenant-level admission."""

    def __init__(
        self,
        redis_client: aioredis.Redis,
        *,
        codec: StreamCodec[T],
        entity_id: Callable[[T], str],
        tenant_id: Callable[[T], str | None],
        dlq_key: str,
        group_name: str,
        lane: str,
        target_parallelism: int,
        max_entity_inflight: int,
        max_tenant_inflight: int = 0,
        lease_ttl_seconds: float = DEFAULT_LEASE_TTL_SECONDS,
        lease_renew_seconds: float = DEFAULT_LEASE_RENEW_SECONDS,
        root_key: str = ROOT_KEY,
        entity_kind: str = "kb",
        stream_key: str = "",
    ) -> None:
        self._redis = redis_client
        self._codec = codec
        self._entity_id = entity_id
        self._tenant_id = tenant_id
        self._dlq_key = dlq_key
        self._group_name = group_name
        self._stream_key = stream_key or root_key
        self.lane = lane
        self.root_key = root_key
        self.entity_kind = entity_kind
        self.scheduler = FairIngestionScheduler(
            redis_client,
            lane=lane,
            target_parallelism=target_parallelism,
            max_kb_inflight=max_entity_inflight,
            max_tenant_inflight=max_tenant_inflight,
            lease_ttl_seconds=lease_ttl_seconds,
            lease_renew_seconds=lease_renew_seconds,
            root_key=root_key,
            entity_kind=entity_kind,
        )

    @classmethod
    async def create(
        cls,
        redis_url: str,
        *,
        codec: StreamCodec[T],
        entity_id: Callable[[T], str],
        tenant_id: Callable[[T], str | None],
        dlq_key: str,
        group_name: str,
        lane: str,
        target_parallelism: int,
        max_entity_inflight: int,
        max_tenant_inflight: int = 0,
        lease_ttl_seconds: float = DEFAULT_LEASE_TTL_SECONDS,
        lease_renew_seconds: float = DEFAULT_LEASE_RENEW_SECONDS,
        root_key: str = ROOT_KEY,
        entity_kind: str = "kb",
        stream_key: str = "",
    ) -> "FairStreamQueue[T] | None":
        try:
            client = aioredis.from_url(
                redis_url,
                decode_responses=False,
                socket_connect_timeout=5,
                socket_timeout=15,
                retry=Retry(ExponentialBackoff(cap=1.0, base=0.1), retries=3),
                retry_on_error=[RedisConnectionError, RedisTimeoutError],
                health_check_interval=0,
            )
            await client.ping()
        except (
            aioredis.ConnectionError,
            aioredis.TimeoutError,
            OSError,
            ConnectionRefusedError,
        ):
            logger.warning("Redis unavailable, fair queue creation failed")
            return None
        return cls(
            redis_client=client,
            codec=codec,
            entity_id=entity_id,
            tenant_id=tenant_id,
            dlq_key=dlq_key,
            group_name=group_name,
            lane=lane,
            target_parallelism=target_parallelism,
            max_entity_inflight=max_entity_inflight,
            max_tenant_inflight=max_tenant_inflight,
            lease_ttl_seconds=lease_ttl_seconds,
            lease_renew_seconds=lease_renew_seconds,
            root_key=root_key,
            entity_kind=entity_kind,
            stream_key=stream_key,
        )

    def stream_key(self, entity_id: str) -> str:
        return task_stream_key(
            self.lane,
            entity_id,
            root_key=self.root_key,
            entity_kind=self.entity_kind,
        )

    async def _ensure_group(self, entity_id: str) -> None:
        try:
            await self._redis.xgroup_create(
                self.stream_key(entity_id), self._group_name, id="0", mkstream=True
            )
        except aioredis.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def enqueue(self, task: T) -> str:
        entity_id = self._entity_id(task)
        await self._ensure_group(entity_id)
        payload = self._codec.encode(task)
        return await self.scheduler.enqueue_payload(
            entity_id,
            payload["data"],
            tenant_id=self._tenant_id(task),
        )

    async def acquire(self) -> FairLease | None:
        return await self.scheduler.acquire()

    async def consume(
        self,
        consumer_name: str,
        count: int = 1,
        block_ms: int = 100,
        *,
        lease: FairLease,
    ) -> list[tuple[str, T]]:
        """Read at most one new message from the selected entity."""
        await self._ensure_group(lease.entity_id)
        stream = self.stream_key(lease.entity_id)
        try:
            response = await self._redis.xreadgroup(
                groupname=self._group_name,
                consumername=consumer_name,
                streams={stream: ">"},
                count=1,
                block=block_ms,
            )
        except aioredis.ResponseError:
            return []
        if not response:
            return []
        parsed: list[tuple[str, T]] = []
        for _stream_name, messages in response:
            for msg_id, fields in messages:
                item = self._codec.decode(msg_id, fields)
                if item is None:
                    mid = (
                        msg_id.decode()
                        if isinstance(msg_id, bytes)
                        else str(msg_id)
                    )
                    pipe = self._redis.pipeline()
                    pipe.xack(stream, self._group_name, mid)
                    pipe.xdel(stream, mid)
                    await pipe.execute()
                    continue
                parsed.append(item)
        return parsed

    async def claim_one(
        self,
        consumer_name: str,
        *,
        lease: FairLease,
        min_idle_ms: int,
        max_delivery_count: int | None = None,
        on_poison_pill=None,
    ) -> list[tuple[str, T]]:
        # Call the generic implementation directly. TaskQueue and
        # SessionUploadQueue override claim_pending with entity-specific
        # keyword names, so dynamic dispatch here would raise TypeError.
        return await FairStreamQueue.claim_pending(
            self,
            consumer_name,
            entity_id=lease.entity_id,
            min_idle_ms=min_idle_ms,
            max_delivery_count=max_delivery_count,
            on_poison_pill=on_poison_pill,
            count=1,
        )

    async def ack(self, message_id: str, *, lease: FairLease) -> None:
        pipe = self._redis.pipeline()
        pipe.xack(self.stream_key(lease.entity_id), self._group_name, message_id)
        pipe.xdel(self.stream_key(lease.entity_id), message_id)
        await pipe.execute()

    async def release(self, lease: FairLease) -> None:
        await self.scheduler.release(lease)

    async def discard_release(self, lease: FairLease) -> None:
        await self.scheduler.discard_lease(lease)

    async def mark_empty_if_unchanged(
        self,
        entity_id: str,
        observed_generation: int | None = None,
        *,
        pending_count: int = 0,
    ) -> bool:
        return await self.scheduler.mark_empty(
            entity_id, observed_generation, pending_count=pending_count
        )

    async def remove_ready_if_drained(self, entity_id: str) -> bool:
        """Detach ready and registry state only when Stream and PEL are empty."""
        pending = await self.pending_count(entity_id)
        script = """
        if redis.call('XLEN', KEYS[2]) > 0 then return 0 end
        if tonumber(ARGV[2]) > 0 then return 0 end
        redis.call('ZREM', KEYS[1], ARGV[1])
        redis.call('SREM', KEYS[3], ARGV[1])
        redis.call('HDEL', KEYS[4], ARGV[1])
        return 1
        """
        removed = await self._redis.eval(
            script,
            4,
            ready_key(self.lane, root_key=self.root_key),
            self.stream_key(entity_id),
            registry_key(self.lane, root_key=self.root_key),
            entity_tenant_key(self.lane, root_key=self.root_key),
            entity_id,
            pending,
        )
        return bool(removed)

    async def pending_count(self, entity_id: str) -> int:
        try:
            info = await self._redis.xinfo_groups(self.stream_key(entity_id))
        except aioredis.ResponseError:
            return 0
        for group in info:
            name = group.get("name", group.get(b"name", b""))
            if isinstance(name, bytes):
                name = name.decode()
            if name == self._group_name:
                return int(group.get("pending", group.get(b"pending", 0)) or 0)
        return 0

    async def stream_length(self, entity_id: str) -> int:
        try:
            return int(await self._redis.xlen(self.stream_key(entity_id)))
        except aioredis.ResponseError:
            return 0

    async def has_pending(self, entity_id: str) -> bool:
        return await self.pending_count(entity_id) > 0

    async def has_work(self, entity_id: str) -> bool:
        return await self.stream_length(entity_id) > 0 or await self.has_pending(
            entity_id
        )

    async def mark_pending(self, entity_id: str) -> None:
        await self.scheduler.mark_pending(entity_id)

    async def generation(self, entity_id: str) -> int:
        return await self.scheduler.generation(entity_id)

    async def remove_entity(self, entity_id: str) -> None:
        pipe = self._redis.pipeline()
        pipe.delete(self.stream_key(entity_id))
        await pipe.execute()
        await self.scheduler.remove_entity(entity_id)

    async def move_to_dlq(
        self,
        message_id: str,
        task: T,
        error: str,
        *,
        lease: FairLease,
    ) -> None:
        payload = self._codec.encode(task)
        obj = json.loads(payload["data"])
        obj["error"] = error
        obj["failed_at"] = time.time()
        await self._redis.xadd(self._dlq_key, {"data": json.dumps(obj)})
        await self.ack(message_id, lease=lease)

    async def claim_pending(
        self,
        consumer_name: str,
        *,
        entity_id: str,
        min_idle_ms: int = 60000,
        max_delivery_count: int | None = None,
        on_poison_pill=None,
        count: int | None = None,
    ) -> list[tuple[str, T]]:
        generic = RedisStreamQueue[T](
            redis_client=self._redis,
            codec=self._codec,
            stream_key=self.stream_key(entity_id),
            dlq_key=self._dlq_key,
            group_name=self._group_name,
        )
        return await generic.claim_pending(
            consumer_name,
            min_idle_ms=min_idle_ms,
            max_delivery_count=max_delivery_count,
            on_poison_pill=on_poison_pill,
            count=count,
        )

    async def get_stats(self) -> QueueStats:
        entities = await self.registry_snapshot()
        stream_length = 0
        pending_count = 0
        active_workers = 0
        for entity_id in entities:
            generic = RedisStreamQueue[T](
                redis_client=self._redis,
                codec=self._codec,
                stream_key=self.stream_key(entity_id),
                dlq_key=self._dlq_key,
                group_name=self._group_name,
            )
            stats = await generic.get_stats()
            stream_length += stats.stream_length
            pending_count += stats.pending_count
            active_workers = max(active_workers, stats.active_workers)
        dlq_length = int(await self._redis.xlen(self._dlq_key))
        lane = await self.lane_snapshot()
        return QueueStats(
            stream_length=stream_length,
            pending_count=pending_count,
            active_workers=active_workers,
            dlq_length=dlq_length,
            ready_kbs=lane.ready_kbs,
            active_leases=lane.active_leases,
            oldest_wait_ms=lane.oldest_wait_ms,
        )

    async def registry_snapshot(self) -> list[str]:
        raw = await self._redis.smembers(
            registry_key(self.lane, root_key=self.root_key)
        )
        return sorted(
            item.decode() if isinstance(item, bytes) else str(item)
            for item in raw
        )

    async def lane_snapshot(self) -> FairLaneSnapshot:
        return await self.scheduler.snapshot()
