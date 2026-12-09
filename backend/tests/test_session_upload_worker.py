"""``SessionUploadWorker`` 队列机械单测（Task 6.1 / REQ-2 / REQ-3 / REQ-9）。

覆盖 design C8——worker 只负责队列机械（consume/semaphore/timeout/retry/DLQ/
poison-pill/claim_pending/幂等跳过），建索引本体委托 ``service.process_task``：

- happy path：consume → 调用 process_task → ACK。
- 可重试错误：re-enqueue（retry_count+1），超上限 → move_to_dlq。
- 超时：worker 置 failed + ACK（不重试）。
- 毒消息回调：``_on_poison_pill`` 置 SessionFile failed。
- 幂等前置跳过：已 completed 的文件不调用 process_task，直接 ACK。

用可控 fake queue（记录 enqueue/ack/dlq）+ fake service（可配置抛错/挂起）+
内存 sqlite（供 _mark_failed / 幂等检查的真实 DB）。小超时避免慢测试。
"""

from __future__ import annotations

import asyncio
import os

# get_settings() 启动期 fail-fast 要求 jwt_secret 非空；须在导入 app.* 前注入。
os.environ.setdefault("JWT_SECRET", "unit-test-jwt-secret-please-use-32bytes-min")

import pytest
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.api.errors import EmptyDocumentContentError
from app.pipeline.fair_scheduler import FairLease
from app.schema.db import Base, SessionFile
from app.session_upload.queue import SessionUploadTask
from app.session_upload.worker import SessionUploadWorker

pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------


class FakeQueue:
    """可控假队列：记录 enqueue / ack / move_to_dlq 调用。"""

    def __init__(self):
        self.enqueued: list[SessionUploadTask] = []
        self.acked: list[str] = []
        self.dlq: list[tuple[str, SessionUploadTask, str]] = []
        self.released: list[str] = []

    async def enqueue(self, task: SessionUploadTask) -> str:
        self.enqueued.append(task)
        return "1-0"

    async def ack(self, message_id: str, *, lease: FairLease) -> None:
        self.acked.append(message_id)

    async def move_to_dlq(
        self,
        message_id: str,
        task: SessionUploadTask,
        error: str,
        *,
        lease: FairLease,
    ) -> None:
        self.dlq.append((message_id, task, error))
        self.acked.append(message_id)

    async def release(self, lease: FairLease) -> None:
        self.released.append(lease.token)

    async def discard_release(self, lease: FairLease) -> None:
        self.released.append(lease.token)

    async def has_work(self, session_id: str) -> bool:
        return False

    async def mark_pending(self, session_id: str) -> None:
        pass

    async def remove_ready_if_drained(self, session_id: str) -> bool:
        return True

    async def registry_snapshot(self) -> list[str]:
        return []

    async def has_pending(self, session_id: str) -> bool:
        return False

    async def generation(self, session_id: str) -> int:
        return 1

    async def mark_empty_if_unchanged(self, session_id: str, observed: int) -> bool:
        return True


class FakeLeaseScheduler:
    lease_renew_seconds = 0.05

    async def renew(self, lease: FairLease) -> bool:
        return True


class FakeService:
    """假服务：可配置 process_task 行为（成功 / 抛错 / 挂起触发超时）。

    ``_safe_mark_failed`` / ``_publish_event`` 复用真实 SessionUploadService 的语义，
    但这里用轻量记录实现，配合真实 DB 更新以便断言终态。
    """

    def __init__(self, *, error: Exception | None = None, hang: bool = False,
                 session_factory=None):
        self._error = error
        self._hang = hang
        self._session_factory = session_factory
        self.calls: list[SessionUploadTask] = []
        self.published: list = []

    async def process_task(self, task: SessionUploadTask) -> None:
        self.calls.append(task)
        if self._hang:
            await asyncio.sleep(3600)  # 触发 worker 的 wait_for 超时
        if self._error is not None:
            # 模拟 process_task 抛出前已置 failed
            await self._safe_mark_failed(task.file_id, str(self._error))
            raise self._error

    async def _safe_mark_failed(self, file_id: str, error_message: str) -> None:
        if self._session_factory is None:
            return
        async with self._session_factory() as session:
            row = await session.get(SessionFile, file_id)
            if row is None or row.status == "completed":
                return
            row.status = "failed"
            row.error_message = error_message
            await session.commit()

    async def _publish_event(self, event) -> None:
        self.published.append(event)


# ---------------------------------------------------------------------------
# fixtures / helpers
# ---------------------------------------------------------------------------


async def _make_session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _seed_row(session_factory, *, file_id: str, session_id: str,
                    status: str = "queued"):
    async with session_factory() as s:
        s.add(
            SessionFile(
                id=file_id, session_id=session_id, tenant_id="t-1",
                owner_user_id="u-1", filename="doc.txt", file_type="txt",
                file_size=123, chunk_count=0, status=status, progress=0,
            )
        )
        await s.commit()


def _task(file_id: str = "f-1", session_id: str = "sess-1",
          retry_count: int = 0) -> SessionUploadTask:
    return SessionUploadTask(
        file_id=file_id,
        session_id=session_id,
        tenant_id="t-1",
        owner_user_id="u-1",
        object_key=f"sessions/{session_id}/{file_id}.txt",
        ext="txt",
        filename="doc.txt",
        retry_count=retry_count,
    )


def _make_worker(queue, service, session_factory, **kwargs):
    defaults = dict(
        db_session_factory=session_factory,
        max_concurrent=2,
        max_retries=3,
        task_timeout_seconds=0.05,  # 小超时，触发 hang 用例快速失败
    )
    defaults.update(kwargs)
    return SessionUploadWorker(queue, service, **defaults)


def _lease(queue: FakeQueue, task: SessionUploadTask) -> FairLease:
    return FairLease(
        lane="interactive",
        kb_id=task.session_id,
        token=f"lease-{task.file_id}",
        scheduler=FakeLeaseScheduler(),  # type: ignore[arg-type]
        tenant_id=task.tenant_id,
    )


# ---------------------------------------------------------------------------
# 测试
# ---------------------------------------------------------------------------


async def test_happy_path_calls_process_task_and_acks():
    """happy path：consume → 调用 process_task → ACK。"""
    session_factory = await _make_session_factory()
    await _seed_row(session_factory, file_id="f-1", session_id="sess-1")

    queue = FakeQueue()
    service = FakeService(session_factory=session_factory)
    worker = _make_worker(queue, service, session_factory)

    task = _task("f-1")
    await worker._process_task("10-0", task, lease=_lease(queue, task))

    assert len(service.calls) == 1
    assert service.calls[0].file_id == "f-1"
    assert "10-0" in queue.acked
    assert queue.enqueued == []
    assert queue.dlq == []


async def test_retryable_error_reenqueues_with_incremented_retry():
    """可重试错误：ack 原消息 + re-enqueue（retry_count+1），未进 DLQ。"""
    session_factory = await _make_session_factory()
    await _seed_row(session_factory, file_id="f-1", session_id="sess-1")

    queue = FakeQueue()
    service = FakeService(
        error=RuntimeError("transient boom"), session_factory=session_factory
    )
    worker = _make_worker(queue, service, session_factory)

    task = _task("f-1", retry_count=0)
    await worker._process_task("10-0", task, lease=_lease(queue, task))

    # 原消息被 ACK，重试消息入队 retry_count=1
    assert "10-0" in queue.acked
    assert len(queue.enqueued) == 1
    assert queue.enqueued[0].retry_count == 1
    assert queue.enqueued[0].file_id == "f-1"
    assert queue.dlq == []


async def test_retryable_error_moves_to_dlq_after_max_retries():
    """可重试错误达重试上限：move_to_dlq + 置 failed，不再入队。"""
    session_factory = await _make_session_factory()
    await _seed_row(session_factory, file_id="f-1", session_id="sess-1")

    queue = FakeQueue()
    service = FakeService(
        error=RuntimeError("persistent boom"), session_factory=session_factory
    )
    worker = _make_worker(queue, service, session_factory, max_retries=3)

    # retry_count 已达上限 → next_retry(4) > max_retries(3) → DLQ
    task = _task("f-1", retry_count=3)
    await worker._process_task("10-0", task, lease=_lease(queue, task))

    assert queue.enqueued == []
    assert len(queue.dlq) == 1
    assert queue.dlq[0][1].file_id == "f-1"

    # 置 failed 终态
    async with session_factory() as s:
        row = await s.get(SessionFile, "f-1")
    assert row.status == "failed"
    assert row.error_message is not None


async def test_non_retryable_error_goes_straight_to_dlq():
    """不可重试错误（空文档）：直接进 DLQ，不重试。"""
    session_factory = await _make_session_factory()
    await _seed_row(session_factory, file_id="f-1", session_id="sess-1")

    queue = FakeQueue()
    service = FakeService(
        error=EmptyDocumentContentError(), session_factory=session_factory
    )
    worker = _make_worker(queue, service, session_factory)

    task = _task("f-1", retry_count=0)
    await worker._process_task("10-0", task, lease=_lease(queue, task))

    assert queue.enqueued == []
    assert len(queue.dlq) == 1


async def test_timeout_marks_failed_and_acks():
    """超时：worker 置 failed + publish failed + ACK（不重试、不进 DLQ）。"""
    session_factory = await _make_session_factory()
    await _seed_row(session_factory, file_id="f-1", session_id="sess-1")

    queue = FakeQueue()
    service = FakeService(hang=True, session_factory=session_factory)
    worker = _make_worker(queue, service, session_factory, task_timeout_seconds=0.05)

    task = _task("f-1")
    await worker._process_task("10-0", task, lease=_lease(queue, task))

    # ACK 且未重试/未进 DLQ
    assert "10-0" in queue.acked
    assert queue.enqueued == []
    assert queue.dlq == []

    # 置 failed + publish failed 事件
    async with session_factory() as s:
        row = await s.get(SessionFile, "f-1")
    assert row.status == "failed"
    assert "超时" in (row.error_message or "")
    assert any(e["type"] == "failed" for e in service.published)


async def test_poison_pill_callback_marks_failed():
    """毒消息回调：_on_poison_pill 置 SessionFile failed + publish failed。"""
    session_factory = await _make_session_factory()
    await _seed_row(session_factory, file_id="f-1", session_id="sess-1",
                    status="processing")

    queue = FakeQueue()
    service = FakeService(session_factory=session_factory)
    worker = _make_worker(queue, service, session_factory)

    await worker._on_poison_pill(_task("f-1"), "delivery_count exceeded")

    async with session_factory() as s:
        row = await s.get(SessionFile, "f-1")
    assert row.status == "failed"
    assert "重复崩溃" in (row.error_message or "")
    assert any(e["type"] == "failed" for e in service.published)


async def test_idempotent_skip_completed_file():
    """幂等前置跳过：已 completed 的文件不调用 process_task，直接 ACK。"""
    session_factory = await _make_session_factory()
    await _seed_row(session_factory, file_id="f-1", session_id="sess-1",
                    status="completed")

    queue = FakeQueue()
    service = FakeService(session_factory=session_factory)
    worker = _make_worker(queue, service, session_factory)

    task = _task("f-1")
    await worker._process_task("10-0", task, lease=_lease(queue, task))

    assert service.calls == []
    assert "10-0" in queue.acked


async def test_idempotent_skip_missing_file():
    """幂等前置跳过：SessionFile 不存在（已删除）→ 不调用 process_task，直接 ACK。"""
    session_factory = await _make_session_factory()
    # 未 seed 任何行

    queue = FakeQueue()
    service = FakeService(session_factory=session_factory)
    worker = _make_worker(queue, service, session_factory)

    task = _task("missing")
    await worker._process_task("10-0", task, lease=_lease(queue, task))

    assert service.calls == []
    assert "10-0" in queue.acked


async def test_claim_min_idle_safe_floor():
    """崩溃恢复 idle 阈值有 safe-floor：> task_timeout（不抢正在处理的消息）。"""
    session_factory = await _make_session_factory()
    queue = FakeQueue()
    service = FakeService(session_factory=session_factory)
    # task_timeout=600s → safe_floor = (600 + 300)*1000 = 900_000ms
    worker = _make_worker(queue, service, session_factory, task_timeout_seconds=600)

    assert worker._claim_min_idle_ms >= (600 + 5 * 60) * 1000


async def test_backpressure_waits_before_dispatch():
    session_factory = await _make_session_factory()
    queue = FakeQueue()
    service = FakeService(session_factory=session_factory)
    worker = _make_worker(queue, service, session_factory, max_concurrent=1)
    worker._running = True
    blocker = asyncio.create_task(asyncio.sleep(3600))
    worker._tasks.add(blocker)

    waiter = asyncio.create_task(worker._wait_for_task_capacity())
    await asyncio.sleep(0.02)
    assert not waiter.done()

    blocker.cancel()
    await asyncio.gather(blocker, return_exceptions=True)
    worker._tasks.discard(blocker)
    await asyncio.wait_for(waiter, timeout=0.2)


# ---------------------------------------------------------------------------
# embedding 健康检查 / 熔断（Task 6.2 / REQ-9）
# ---------------------------------------------------------------------------


async def test_ping_embedding_returns_false_on_error(monkeypatch):
    """_ping_embedding：embedder.embed 抛错（服务不可用）→ 返回 False，不抛出。"""
    session_factory = await _make_session_factory()
    queue = FakeQueue()
    service = FakeService(session_factory=session_factory)
    worker = _make_worker(queue, service, session_factory)

    class _BoomEmbedder:
        async def embed(self, texts):
            raise RuntimeError("embedding service down")

    class _Manager:
        embedder = _BoomEmbedder()

    monkeypatch.setattr(
        "app.models.manager.get_model_manager", lambda: _Manager()
    )

    assert await worker._ping_embedding() is False


async def test_ping_embedding_returns_true_on_success(monkeypatch):
    """_ping_embedding：embedder.embed 成功 → 返回 True。"""
    session_factory = await _make_session_factory()
    queue = FakeQueue()
    service = FakeService(session_factory=session_factory)
    worker = _make_worker(queue, service, session_factory)

    class _OkEmbedder:
        async def embed(self, texts):
            return [[0.0, 0.1]]

    class _Manager:
        embedder = _OkEmbedder()

    monkeypatch.setattr(
        "app.models.manager.get_model_manager", lambda: _Manager()
    )

    assert await worker._ping_embedding() is True


async def test_record_failure_opens_circuit_at_threshold():
    """_record_failure：连续失败达阈值 → 打开熔断；未达阈值不打开。"""
    session_factory = await _make_session_factory()
    queue = FakeQueue()
    service = FakeService(session_factory=session_factory)
    worker = _make_worker(queue, service, session_factory)
    worker._circuit_breaker_threshold = 3

    assert worker._circuit_open is False

    worker._record_failure()
    worker._record_failure()
    # 未达阈值，熔断仍关闭
    assert worker._consecutive_failures == 2
    assert worker._circuit_open is False

    worker._record_failure()
    # 达阈值，熔断打开
    assert worker._consecutive_failures == 3
    assert worker._circuit_open is True


async def test_success_resets_consecutive_failures():
    """happy path：process_task 成功后重置 _consecutive_failures，避免误触发熔断。"""
    session_factory = await _make_session_factory()
    await _seed_row(session_factory, file_id="f-1", session_id="sess-1")

    queue = FakeQueue()
    service = FakeService(session_factory=session_factory)
    worker = _make_worker(queue, service, session_factory)
    worker._consecutive_failures = 2  # 模拟此前累计失败

    task = _task("f-1")
    await worker._process_task("10-0", task, lease=_lease(queue, task))

    assert worker._consecutive_failures == 0
    assert worker._circuit_open is False
