"""``SessionUploadService.enqueue_upload`` 秒回路径单测（Task 5.1 / REQ-1）。

覆盖 design C7 的闸门与「不留孤儿」约束：
- 文件大小超限 → FileTooLargeError，不入队 / 不 put MinIO。
- 队列不可用 → RuntimeError（503），不建 DB 行 / 不 put MinIO（在触达之前快速失败）。
- happy path → 建 queued 行 + 入队 SessionUploadTask + publish queued 事件 + 返回 VO。
- 入队失败 → 清理 DB 行 + 删 MinIO 原件（不留孤儿）。

注入 fake queue / event_bus（构造器），并 monkeypatch 模块级 ``get_object_store``
为 fake 对象存储；DB 用 sqlite in-memory。
"""

from __future__ import annotations

import os

# get_settings() 启动期 fail-fast 要求 jwt_secret 非空；须在导入 app.* 前注入。
os.environ.setdefault("JWT_SECRET", "unit-test-jwt-secret-please-use-32bytes-min")

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.api.errors import FileTooLargeError, SessionUploadQueueFullError
from app.schema.db import Base, SessionFile
from app.session_upload.limits import UploadLimits
from app.session_upload.queue import (
    SessionUploadTask,
    set_session_upload_queue,
)
from app.session_upload.service import SessionUploadService

pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------


class FakeObjectStore:
    """记录 put / remove 调用的假对象存储。"""

    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.removed: list[str] = []

    async def put_bytes(self, key: str, data: bytes, content_type: str = "") -> None:
        self.objects[key] = data

    async def remove(self, key: str) -> None:
        self.removed.append(key)
        self.objects.pop(key, None)


class FakeQueue:
    """记录 enqueue 调用的假队列（可配置抛错模拟入队失败）。"""

    def __init__(self, *, fail: bool = False):
        self.fail = fail
        self.enqueued: list[SessionUploadTask] = []

    async def enqueue(self, task: SessionUploadTask) -> str:
        if self.fail:
            raise RuntimeError("redis unavailable")
        self.enqueued.append(task)
        return "1-0"


class FakeEventBus:
    """记录 publish 事件的假事件总线。"""

    def __init__(self):
        self.events: list = []

    async def publish(self, event) -> None:
        self.events.append(event)


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def limits():
    # 1 MB 文件上限，chunk 上限对秒回路径无影响。
    return UploadLimits(upload_max_file_bytes=1024 * 1024, kb_chunk_cap=10000)


@pytest.fixture
def fake_store(monkeypatch):
    store = FakeObjectStore()
    monkeypatch.setattr(
        "app.session_upload.service.get_object_store", lambda: store
    )
    return store


async def _make_session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _count_rows(session_factory) -> int:
    async with session_factory() as s:
        return int(
            (await s.scalar(select(func.count(SessionFile.id)))) or 0
        )


# ---------------------------------------------------------------------------
# 测试
# ---------------------------------------------------------------------------


async def test_file_too_large_raises_without_enqueue_or_minio(limits, fake_store):
    """超限文件 → FileTooLargeError，不入队 / 不 put MinIO / 不建 DB 行。"""
    session_factory = await _make_session_factory()
    queue = FakeQueue()
    bus = FakeEventBus()
    svc = SessionUploadService(
        db_session_factory=session_factory, queue=queue, event_bus=bus
    )

    oversized = b"x" * (limits.upload_max_file_bytes + 1)
    with pytest.raises(FileTooLargeError):
        await svc.enqueue_upload(
            session_id="sess-1",
            tenant_id="t-1",
            owner_user_id="u-1",
            filename="big.txt",
            content=oversized,
            limits=limits,
        )

    assert queue.enqueued == []
    assert fake_store.objects == {}
    assert await _count_rows(session_factory) == 0


async def test_queue_unavailable_raises_without_db_row_or_minio(limits, fake_store):
    """队列不可用（None）→ RuntimeError，不建 DB 行 / 不 put MinIO（快速失败）。"""
    session_factory = await _make_session_factory()
    bus = FakeEventBus()
    # 确保进程单例未被其它测试污染（否则会回落到已注入的队列）。
    set_session_upload_queue(None)
    # 显式注入 queue=None 无效（会回落到单例），故用未注入 + 单例未设置的服务。
    svc = SessionUploadService(db_session_factory=session_factory, event_bus=bus)

    with pytest.raises(RuntimeError):
        await svc.enqueue_upload(
            session_id="sess-1",
            tenant_id="t-1",
            owner_user_id="u-1",
            filename="a.txt",
            content=b"hello",
            limits=limits,
        )

    assert fake_store.objects == {}
    assert fake_store.removed == []
    assert await _count_rows(session_factory) == 0


async def test_happy_path_creates_queued_row_enqueues_and_publishes(
    limits, fake_store
):
    """happy path → queued 行 + 入队 task + publish queued 事件 + 返回 VO。"""
    session_factory = await _make_session_factory()
    queue = FakeQueue()
    bus = FakeEventBus()
    svc = SessionUploadService(
        db_session_factory=session_factory, queue=queue, event_bus=bus
    )

    vo = await svc.enqueue_upload(
        session_id="sess-1",
        tenant_id="t-1",
        owner_user_id="u-1",
        filename="doc.pdf",
        content=b"pdf-bytes",
        limits=limits,
    )

    # 返回 VO：queued 状态、真实文件名、chunk_count 0
    assert vo.status == "queued"
    assert vo.filename == "doc.pdf"
    assert vo.chunk_count == 0
    assert vo.file_type == "pdf"
    # REQ-8：queued 初态的进展字段（轮询兜底 / WS 对账入口）
    assert vo.progress == 0
    assert vo.progress_message is None
    assert vo.error_message is None

    # DB 行已建
    async with session_factory() as s:
        row = await s.get(SessionFile, vo.id)
    assert row is not None
    assert row.status == "queued"
    assert row.progress == 0

    # 入队一条 task，字段与 VO/入参一致
    assert len(queue.enqueued) == 1
    task = queue.enqueued[0]
    assert task.file_id == vo.id
    assert task.session_id == "sess-1"
    assert task.ext == "pdf"
    assert task.object_key.endswith(f"{vo.id}.pdf")

    # MinIO 已存原件
    assert task.object_key in fake_store.objects
    assert fake_store.objects[task.object_key] == b"pdf-bytes"

    # publish 了 queued 事件
    assert len(bus.events) == 1
    assert bus.events[0]["type"] == "queued"
    assert bus.events[0]["file_id"] == vo.id


async def test_enqueue_failure_cleans_up_db_row_and_minio(limits, fake_store):
    """入队失败 → 删 DB 行 + 删 MinIO 原件（不留孤儿），重新抛出。"""
    session_factory = await _make_session_factory()
    queue = FakeQueue(fail=True)
    bus = FakeEventBus()
    svc = SessionUploadService(
        db_session_factory=session_factory, queue=queue, event_bus=bus
    )

    with pytest.raises(RuntimeError):
        await svc.enqueue_upload(
            session_id="sess-1",
            tenant_id="t-1",
            owner_user_id="u-1",
            filename="doc.txt",
            content=b"data",
            limits=limits,
        )

    # DB 行被清理
    assert await _count_rows(session_factory) == 0
    # MinIO 原件被删除（put 后 remove，最终不残留）
    assert fake_store.objects == {}
    assert len(fake_store.removed) == 1
    # 未 publish 事件（入队失败早于 publish）
    assert bus.events == []


async def test_pending_limit_rejects_before_minio(
    limits, fake_store, monkeypatch
):
    session_factory = await _make_session_factory()
    queue = FakeQueue()
    svc = SessionUploadService(
        db_session_factory=session_factory, queue=queue, event_bus=FakeEventBus()
    )
    monkeypatch.setattr(
        "app.session_upload.service.get_settings",
        lambda: type(
            "S",
            (),
            {"session_upload_max_pending_files_per_session": 1},
        )(),
    )
    async with session_factory() as session:
        session.add(
            SessionFile(
                id="queued-1",
                session_id="sess-1",
                tenant_id="t-1",
                owner_user_id="u-1",
                filename="queued.txt",
                file_type="txt",
                file_size=1,
                chunk_count=0,
                status="queued",
                progress=0,
            )
        )
        await session.commit()

    with pytest.raises(SessionUploadQueueFullError):
        await svc.enqueue_upload(
            session_id="sess-1",
            tenant_id="t-1",
            owner_user_id="u-1",
            filename="next.txt",
            content=b"data",
            limits=limits,
        )

    assert queue.enqueued == []
    assert fake_store.objects == {}
    assert await _count_rows(session_factory) == 1
