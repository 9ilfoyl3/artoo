"""Per-KB fair document-ingestion queue.

The queue owns task encoding, Stream groups, PEL recovery, retries, and DLQ
delivery. :class:`FairIngestionScheduler` owns KB selection and in-flight
accounting. This keeps scheduling concerns out of the worker's pipeline logic.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import asdict, dataclass
from typing import Any

import redis.asyncio as aioredis
from redis.backoff import ExponentialBackoff
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from redis.retry import Retry

from app.pipeline.fair_scheduler import (
    DEFAULT_LEASE_RENEW_SECONDS,
    DEFAULT_LEASE_TTL_SECONDS,
    FairIngestionScheduler,
    FairLease,
    FairLaneSnapshot,
    generation_key,
    inflight_key,
    ready_key,
    registry_key,
    task_stream_key,
)
from app.pipeline.stream_queue import QueueStats, RedisStreamQueue

__all__ = [
    "TaskMessage",
    "QueueStats",
    "TaskMessageCodec",
    "TaskQueue",
    "FairLease",
    "FairLaneSnapshot",
]

logger = logging.getLogger("pipeline.queue")


@dataclass
class TaskMessage:
    """Task payload for one document ingestion."""

    doc_id: str
    kb_id: str
    file_path: str
    retry_count: int = 0
    created_at: float = 0.0  # timestamp
    trace_id: str = ""  # UUID4
    # tenant-auth：冗余/可观测字段。Chunk 盖章的权威来源仍是所属 KB 的 tenant_id
    # （见 pipeline 与 design 显式兼容清单 C4），此处仅便于追踪与日志。
    tenant_id: str | None = None
    # 对象存储 key：源文件在 MinIO 中的 key。Worker 据此下载到临时文件处理。
    # 为空时回退使用 file_path（兼容历史消息 / 对象存储不可用的降级路径）。
    object_key: str | None = None


class TaskMessageCodec:
    """``TaskMessage`` 的 Redis Stream 编解码器（注入泛型队列以解耦）。

    - ``encode``：入队前补全 created_at / trace_id（原地修改传入消息，与历史
      行为一致），并以单一 ``data`` JSON 信封序列化。
    - ``decode``：反序列化回 ``TaskMessage``，损坏消息返回 ``None``。
    """

    def encode(self, task: TaskMessage) -> dict[str, str]:
        if task.created_at == 0.0:
            task.created_at = time.time()
        if not task.trace_id:
            task.trace_id = str(uuid.uuid4())
        # Redis Stream 要求所有值为 str/bytes
        return {"data": json.dumps(asdict(task))}

    def decode(
        self, msg_id: Any, fields: dict[Any, Any]
    ) -> tuple[str, TaskMessage] | None:
        try:
            mid = msg_id.decode() if isinstance(msg_id, bytes) else str(msg_id)
            raw_data = fields.get(b"data") or fields.get("data")
            if raw_data is None:
                return None
            if isinstance(raw_data, bytes):
                raw_data = raw_data.decode()
            data = json.loads(raw_data)
            task_msg = TaskMessage(
                doc_id=data["doc_id"],
                kb_id=data["kb_id"],
                file_path=data["file_path"],
                retry_count=int(data.get("retry_count", 0)),
                created_at=float(data.get("created_at", 0.0)),
                trace_id=data.get("trace_id", ""),
                tenant_id=data.get("tenant_id"),
                object_key=data.get("object_key"),
            )
            return (mid, task_msg)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            logger.error("Failed to parse message: %s", e)
            return None


class TaskQueue:
    """Fair per-KB ingestion queue backed by Redis Streams."""

    def __init__(
        self,
        redis_client: aioredis.Redis,
        stream_key: str = "pipeline:fair",
        dlq_key: str = "pipeline:dlq",
        group_name: str = "pipeline-workers",
        codec: TaskMessageCodec | None = None,
        *,
        lane: str = "fast",
        target_parallelism: int = 4,
        max_kb_inflight: int = 4,
        lease_ttl_seconds: float = DEFAULT_LEASE_TTL_SECONDS,
        lease_renew_seconds: float = DEFAULT_LEASE_RENEW_SECONDS,
    ):
        self._redis = redis_client
        self._codec = codec or TaskMessageCodec()
        self._stream_key = stream_key
        self._dlq_key = dlq_key
        self._group_name = group_name
        self.lane = lane
        self.scheduler = FairIngestionScheduler(
            redis_client,
            lane=lane,
            target_parallelism=target_parallelism,
            max_kb_inflight=max_kb_inflight,
            lease_ttl_seconds=lease_ttl_seconds,
            lease_renew_seconds=lease_renew_seconds,
        )

    @classmethod
    async def create(
        cls,
        redis_url: str,
        stream_key: str = "pipeline:fair",
        dlq_key: str = "pipeline:dlq",
        group_name: str = "pipeline-workers",
        *,
        lane: str = "fast",
        target_parallelism: int = 4,
        max_kb_inflight: int = 4,
        lease_ttl_seconds: float = DEFAULT_LEASE_TTL_SECONDS,
        lease_renew_seconds: float = DEFAULT_LEASE_RENEW_SECONDS,
    ) -> "TaskQueue | None":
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
            stream_key=stream_key,
            dlq_key=dlq_key,
            group_name=group_name,
            lane=lane,
            target_parallelism=target_parallelism,
            max_kb_inflight=max_kb_inflight,
            lease_ttl_seconds=lease_ttl_seconds,
            lease_renew_seconds=lease_renew_seconds,
        )

    async def _ensure_group(self, kb_id: str) -> None:
        stream = task_stream_key(self.lane, kb_id)
        try:
            await self._redis.xgroup_create(
                stream, self._group_name, id="0", mkstream=True
            )
        except aioredis.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def enqueue(self, task: TaskMessage) -> str:
        kb_id = task.kb_id
        await self._ensure_group(kb_id)
        payload = self._codec.encode(task)
        return await self.scheduler.enqueue_payload(kb_id, payload["data"])

    async def acquire(self) -> FairLease | None:
        return await self.scheduler.acquire()

    async def consume(
        self,
        consumer_name: str,
        count: int = 1,
        block_ms: int = 100,
        *,
        lease: FairLease,
    ) -> list[tuple[str, TaskMessage]]:
        """Read at most one new message from the selected KB."""
        await self._ensure_group(lease.kb_id)
        stream = task_stream_key(self.lane, lease.kb_id)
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
        parsed: list[tuple[str, TaskMessage]] = []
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
    ) -> list[tuple[str, TaskMessage]]:
        """Claim at most one PEL entry for the lease's KB."""
        claimed = await self.claim_pending(
            consumer_name,
            kb_id=lease.kb_id,
            min_idle_ms=min_idle_ms,
            max_delivery_count=max_delivery_count,
            on_poison_pill=on_poison_pill,
            count=1,
        )
        return claimed

    async def ack(self, message_id: str, *, lease: FairLease) -> None:
        stream = task_stream_key(self.lane, lease.kb_id)
        pipe = self._redis.pipeline()
        pipe.xack(stream, self._group_name, message_id)
        pipe.xdel(stream, message_id)
        await pipe.execute()

    async def release(self, lease: FairLease) -> None:
        await self.scheduler.release(lease)

    async def discard_release(self, lease: FairLease) -> None:
        await self.scheduler.discard_lease(lease)

    async def mark_empty_if_unchanged(
        self,
        kb_id: str,
        observed_generation: int | None = None,
        *,
        pending_count: int = 0,
    ) -> bool:
        return await self.scheduler.mark_empty(
            kb_id, observed_generation, pending_count=pending_count
        )

    async def remove_ready_if_drained(self, kb_id: str) -> bool:
        """Atomically detach ready only if both Stream and PEL are empty."""
        pending = await self.pending_count(kb_id)
        script = """
        if redis.call('XLEN', KEYS[2]) > 0 then return 0 end
        if tonumber(ARGV[2]) > 0 then return 0 end
        redis.call('ZREM', KEYS[1], ARGV[1])
        return 1
        """
        removed = await self._redis.eval(
            script,
            2,
            ready_key(self.lane),
            task_stream_key(self.lane, kb_id),
            kb_id,
            pending,
        )
        return bool(removed)

    async def pending_count(self, kb_id: str) -> int:
        try:
            info = await self._redis.xinfo_groups(task_stream_key(self.lane, kb_id))
        except aioredis.ResponseError:
            return 0
        for group in info:
            name = group.get("name", group.get(b"name", b""))
            if isinstance(name, bytes):
                name = name.decode()
            if name == self._group_name:
                return int(group.get("pending", group.get(b"pending", 0)) or 0)
        return 0

    async def stream_length(self, kb_id: str) -> int:
        try:
            return int(await self._redis.xlen(task_stream_key(self.lane, kb_id)))
        except aioredis.ResponseError:
            return 0

    async def has_pending(self, kb_id: str) -> bool:
        """Return True when the KB's Stream consumer group has unacked entries."""
        try:
            info = await self._redis.xinfo_groups(task_stream_key(self.lane, kb_id))
        except aioredis.ResponseError:
            return False
        for group in info:
            name = group.get("name", group.get(b"name", b""))
            if isinstance(name, bytes):
                name = name.decode()
            if name == self._group_name:
                return int(group.get("pending", group.get(b"pending", 0)) or 0) > 0
        return False

    async def has_work(self, kb_id: str) -> bool:
        """True when this KB has PEL entries or undelivered Stream entries."""
        return await self.stream_length(kb_id) > 0 or await self.has_pending(kb_id)

    async def mark_pending(self, kb_id: str) -> None:
        await self.scheduler.mark_pending(kb_id)

    async def generation(self, kb_id: str) -> int:
        return await self.scheduler.generation(kb_id)

    async def remove_kb(self, kb_id: str) -> None:
        """Remove queue and scheduler state for a deleted knowledge base."""
        pipe = self._redis.pipeline()
        pipe.delete(
            task_stream_key(self.lane, kb_id),
            inflight_key(self.lane, kb_id),
            generation_key(self.lane, kb_id),
        )
        pipe.zrem(ready_key(self.lane), kb_id)
        pipe.srem(registry_key(self.lane), kb_id)
        await pipe.execute()

    async def move_to_dlq(
        self,
        message_id: str,
        task: TaskMessage,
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
        kb_id: str,
        min_idle_ms: int = 60000,
        max_delivery_count: int | None = None,
        on_poison_pill=None,
        count: int | None = None,
    ) -> list[tuple[str, TaskMessage]]:
        generic = RedisStreamQueue[TaskMessage](
            redis_client=self._redis,
            codec=self._codec,
            stream_key=task_stream_key(self.lane, kb_id),
            dlq_key=self._dlq_key,
            group_name=self._group_name,
        )
        claimed = await generic.claim_pending(
            consumer_name,
            min_idle_ms=min_idle_ms,
            max_delivery_count=max_delivery_count,
            on_poison_pill=on_poison_pill,
            count=count,
        )
        return claimed

    async def get_stats(self) -> QueueStats:
        kbs = await self.registry_snapshot()
        stream_length = 0
        pending_count = 0
        active_workers = 0
        for kb_id in kbs:
            generic = RedisStreamQueue[TaskMessage](
                redis_client=self._redis,
                codec=self._codec,
                stream_key=task_stream_key(self.lane, kb_id),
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
        raw = await self._redis.smembers(registry_key(self.lane))
        return sorted(
            item.decode() if isinstance(item, bytes) else str(item)
            for item in raw
        )

    async def lane_snapshot(self) -> FairLaneSnapshot:
        return await self.scheduler.snapshot()
