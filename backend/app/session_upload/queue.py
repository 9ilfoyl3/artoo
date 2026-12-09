"""Per-session fair upload queue backed by Redis Streams."""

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
    FairLaneSnapshot,
    FairLease,
)
from app.pipeline.stream_queue import QueueStats

__all__ = [
    "SessionUploadTask",
    "SessionUploadTaskCodec",
    "SessionUploadQueue",
    "SessionUploadQueueStats",
    "get_session_upload_queue",
    "set_session_upload_queue",
]

logger = logging.getLogger("session_upload.queue")

SESSION_UPLOAD_ROOT_KEY = "session_upload:fair"
SESSION_UPLOAD_ENTITY_KIND = "session"
SESSION_UPLOAD_LANE = "interactive"
SESSION_UPLOAD_DLQ_KEY = "session_upload:dlq"
SESSION_UPLOAD_GROUP_NAME = "session-upload-workers"


@dataclass
class SessionUploadTask:
    """A durable session attachment indexing task."""

    file_id: str
    session_id: str
    tenant_id: str | None
    owner_user_id: str | None
    object_key: str
    ext: str
    filename: str
    retry_count: int = 0
    created_at: float = 0.0
    trace_id: str = ""


class SessionUploadTaskCodec:
    """Redis Stream codec for session upload tasks."""

    def encode(self, task: SessionUploadTask) -> dict[str, str]:
        if task.created_at == 0.0:
            task.created_at = time.time()
        if not task.trace_id:
            task.trace_id = str(uuid.uuid4())
        return {"data": json.dumps(asdict(task))}

    def decode(
        self, msg_id: Any, fields: dict[Any, Any]
    ) -> tuple[str, SessionUploadTask] | None:
        try:
            mid = msg_id.decode() if isinstance(msg_id, bytes) else str(msg_id)
            raw_data = fields.get(b"data") or fields.get("data")
            if raw_data is None:
                return None
            if isinstance(raw_data, bytes):
                raw_data = raw_data.decode()
            data = json.loads(raw_data)
            task_msg = SessionUploadTask(
                file_id=data["file_id"],
                session_id=data["session_id"],
                tenant_id=data.get("tenant_id"),
                owner_user_id=data.get("owner_user_id"),
                object_key=data["object_key"],
                ext=data["ext"],
                filename=data["filename"],
                retry_count=int(data.get("retry_count", 0)),
                created_at=float(data.get("created_at", 0.0)),
                trace_id=data.get("trace_id", ""),
            )
            return (mid, task_msg)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            logger.error("Failed to parse session upload message: %s", exc)
            return None


class SessionUploadQueue(FairStreamQueue[SessionUploadTask]):
    """Fair queue where each chat session owns one Stream."""

    def __init__(
        self,
        redis_client: aioredis.Redis,
        stream_key: str = SESSION_UPLOAD_ROOT_KEY,
        dlq_key: str = SESSION_UPLOAD_DLQ_KEY,
        group_name: str = SESSION_UPLOAD_GROUP_NAME,
        codec: SessionUploadTaskCodec | None = None,
        *,
        lane: str = SESSION_UPLOAD_LANE,
        target_parallelism: int = 4,
        max_session_inflight: int = 1,
        max_tenant_inflight: int = 4,
        lease_ttl_seconds: float = DEFAULT_LEASE_TTL_SECONDS,
        lease_renew_seconds: float = DEFAULT_LEASE_RENEW_SECONDS,
    ):
        super().__init__(
            redis_client=redis_client,
            codec=codec or SessionUploadTaskCodec(),
            entity_id=lambda task: task.session_id,
            tenant_id=self._tenant_scope,
            dlq_key=dlq_key,
            group_name=group_name,
            lane=lane,
            target_parallelism=target_parallelism,
            max_entity_inflight=max_session_inflight,
            max_tenant_inflight=max_tenant_inflight,
            lease_ttl_seconds=lease_ttl_seconds,
            lease_renew_seconds=lease_renew_seconds,
            root_key=SESSION_UPLOAD_ROOT_KEY,
            entity_kind=SESSION_UPLOAD_ENTITY_KIND,
            stream_key=stream_key,
        )

    @staticmethod
    def _tenant_scope(task: SessionUploadTask) -> str:
        return task.tenant_id or task.owner_user_id or "__anonymous__"

    @classmethod
    async def create(
        cls,
        redis_url: str,
        stream_key: str = SESSION_UPLOAD_ROOT_KEY,
        dlq_key: str = SESSION_UPLOAD_DLQ_KEY,
        group_name: str = SESSION_UPLOAD_GROUP_NAME,
        *,
        lane: str = SESSION_UPLOAD_LANE,
        target_parallelism: int = 4,
        max_session_inflight: int = 1,
        max_tenant_inflight: int = 4,
        lease_ttl_seconds: float = DEFAULT_LEASE_TTL_SECONDS,
        lease_renew_seconds: float = DEFAULT_LEASE_RENEW_SECONDS,
    ) -> "SessionUploadQueue | None":
        generic = await FairStreamQueue.create(
            redis_url,
            codec=SessionUploadTaskCodec(),
            entity_id=lambda task: task.session_id,
            tenant_id=cls._tenant_scope,
            dlq_key=dlq_key,
            group_name=group_name,
            lane=lane,
            target_parallelism=target_parallelism,
            max_entity_inflight=max_session_inflight,
            max_tenant_inflight=max_tenant_inflight,
            lease_ttl_seconds=lease_ttl_seconds,
            lease_renew_seconds=lease_renew_seconds,
            root_key=SESSION_UPLOAD_ROOT_KEY,
            entity_kind=SESSION_UPLOAD_ENTITY_KIND,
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
            max_session_inflight=max_session_inflight,
            max_tenant_inflight=max_tenant_inflight,
            lease_ttl_seconds=lease_ttl_seconds,
            lease_renew_seconds=lease_renew_seconds,
        )

    async def claim_pending(
        self,
        consumer_name: str,
        *,
        session_id: str,
        min_idle_ms: int = 60000,
        max_delivery_count: int | None = None,
        on_poison_pill=None,
        count: int | None = None,
    ) -> list[tuple[str, SessionUploadTask]]:
        return await super().claim_pending(
            consumer_name,
            entity_id=session_id,
            min_idle_ms=min_idle_ms,
            max_delivery_count=max_delivery_count,
            on_poison_pill=on_poison_pill,
            count=count,
        )

    async def remove_session(self, session_id: str) -> None:
        await self.remove_entity(session_id)


class SessionUploadQueueStats(QueueStats):
    """Explicit response model alias for the session upload lane."""

    ready_sessions: int = 0
    active_session_leases: int = 0


_queue_instance: "SessionUploadQueue | None" = None


def get_session_upload_queue() -> "SessionUploadQueue | None":
    return _queue_instance


def set_session_upload_queue(queue: "SessionUploadQueue | None") -> None:
    global _queue_instance
    _queue_instance = queue
