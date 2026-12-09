"""Per-KB fair document-ingestion queue."""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import asdict, dataclass
from typing import Any

import redis.asyncio as aioredis

from app.pipeline.fair_queue import FairStreamQueue
from app.pipeline.fair_scheduler import (
    DEFAULT_LEASE_RENEW_SECONDS,
    DEFAULT_LEASE_TTL_SECONDS,
    ROOT_KEY,
    FairLaneSnapshot,
    FairLease,
)
from app.pipeline.stream_queue import QueueStats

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
    created_at: float = 0.0
    trace_id: str = ""
    tenant_id: str | None = None
    object_key: str | None = None


class TaskMessageCodec:
    """Redis Stream codec for document ingestion tasks."""

    def encode(self, task: TaskMessage) -> dict[str, str]:
        if task.created_at == 0.0:
            task.created_at = time.time()
        if not task.trace_id:
            task.trace_id = str(uuid.uuid4())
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
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            logger.error("Failed to parse message: %s", exc)
            return None


class TaskQueue(FairStreamQueue[TaskMessage]):
    """Fair per-KB ingestion queue backed by Redis Streams."""

    def __init__(
        self,
        redis_client: aioredis.Redis,
        stream_key: str = ROOT_KEY,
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
        super().__init__(
            redis_client=redis_client,
            codec=codec or TaskMessageCodec(),
            entity_id=lambda task: task.kb_id,
            tenant_id=lambda task: task.tenant_id,
            dlq_key=dlq_key,
            group_name=group_name,
            lane=lane,
            target_parallelism=target_parallelism,
            max_entity_inflight=max_kb_inflight,
            lease_ttl_seconds=lease_ttl_seconds,
            lease_renew_seconds=lease_renew_seconds,
            root_key=ROOT_KEY,
            entity_kind="kb",
            stream_key=stream_key,
        )

    @classmethod
    async def create(
        cls,
        redis_url: str,
        stream_key: str = ROOT_KEY,
        dlq_key: str = "pipeline:dlq",
        group_name: str = "pipeline-workers",
        *,
        lane: str = "fast",
        target_parallelism: int = 4,
        max_kb_inflight: int = 4,
        lease_ttl_seconds: float = DEFAULT_LEASE_TTL_SECONDS,
        lease_renew_seconds: float = DEFAULT_LEASE_RENEW_SECONDS,
    ) -> "TaskQueue | None":
        generic = await FairStreamQueue.create(
            redis_url,
            codec=TaskMessageCodec(),
            entity_id=lambda task: task.kb_id,
            tenant_id=lambda task: task.tenant_id,
            dlq_key=dlq_key,
            group_name=group_name,
            lane=lane,
            target_parallelism=target_parallelism,
            max_entity_inflight=max_kb_inflight,
            lease_ttl_seconds=lease_ttl_seconds,
            lease_renew_seconds=lease_renew_seconds,
            root_key=ROOT_KEY,
            entity_kind="kb",
            stream_key=stream_key,
        )
        if generic is None:
            return None
        return cls(
            redis_client=generic._redis,
            stream_key=stream_key,
            dlq_key=dlq_key,
            group_name=group_name,
            lane=lane,
            target_parallelism=target_parallelism,
            max_kb_inflight=max_kb_inflight,
            lease_ttl_seconds=lease_ttl_seconds,
            lease_renew_seconds=lease_renew_seconds,
        )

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
        return await super().claim_pending(
            consumer_name,
            entity_id=kb_id,
            min_idle_ms=min_idle_ms,
            max_delivery_count=max_delivery_count,
            on_poison_pill=on_poison_pill,
            count=count,
        )

    async def remove_kb(self, kb_id: str) -> None:
        await self.remove_entity(kb_id)
