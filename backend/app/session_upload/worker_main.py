"""Dedicated process entry point for session attachment indexing."""

from __future__ import annotations

import asyncio
import logging
import signal
import sys

from app.logging_config import setup_logging

setup_logging(service_name="session-upload-worker")

from app.config import get_settings
from app.startup import (
    configure_thread_pool,
    init_milvus_collections,
    load_embed_configs,
)
from app.storage.database import async_session, init_db
from app.storage.invalidation import init_invalidation_bus

logger = logging.getLogger("session_upload.worker_main")

_SHUTDOWN_TIMEOUT = 60


async def main() -> None:
    settings = get_settings()
    configure_thread_pool()
    await init_db()
    await init_milvus_collections()
    await load_embed_configs()
    await init_invalidation_bus()

    from app.session_upload.events import init_session_upload_event_bus
    from app.session_upload.queue import SessionUploadQueue, set_session_upload_queue
    from app.session_upload.service import get_session_upload_service
    from app.session_upload.worker import SessionUploadWorker

    queue = await SessionUploadQueue.create(
        settings.redis_url,
        target_parallelism=settings.session_upload_target_parallelism,
        max_session_inflight=settings.session_upload_session_max_inflight,
        max_tenant_inflight=settings.session_upload_tenant_max_inflight,
        lease_ttl_seconds=settings.session_upload_lease_ttl_seconds,
        lease_renew_seconds=settings.session_upload_lease_renew_seconds,
    )
    if queue is None:
        print("[SessionWorker] Redis unavailable, worker cannot start")
        sys.exit(1)

    set_session_upload_queue(queue)
    await init_session_upload_event_bus(local_hub=None)
    worker = SessionUploadWorker(
        queue=queue,
        service=get_session_upload_service(),
        db_session_factory=async_session,
        max_concurrent=settings.session_upload_max_concurrent,
    )

    print("=" * 56)
    print("[SessionWorker] Dedicated interactive upload worker")
    print(
        f"[SessionWorker] target={settings.session_upload_target_parallelism}, "
        f"process_concurrency={settings.session_upload_max_concurrent}, "
        f"session_cap={settings.session_upload_session_max_inflight}, "
        f"tenant_cap={settings.session_upload_tenant_max_inflight}"
    )
    print(
        f"[SessionWorker] embed_concurrency="
        f"{settings.session_upload_embed_concurrency}, "
        f"per_task={settings.session_upload_embed_per_task_concurrency}"
    )
    print("=" * 56)

    if sys.platform != "win32":
        loop = asyncio.get_running_loop()

        def _signal_handler() -> None:
            async def _shutdown() -> None:
                try:
                    await asyncio.wait_for(
                        worker.stop(), timeout=_SHUTDOWN_TIMEOUT
                    )
                except asyncio.TimeoutError:
                    logger.warning(
                        "Session worker shutdown timed out after %ds",
                        _SHUTDOWN_TIMEOUT,
                    )

            asyncio.create_task(_shutdown())

        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, _signal_handler)

    try:
        await worker.start()
    finally:
        await worker.stop()
        await queue._redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
