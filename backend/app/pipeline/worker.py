"""PipelineWorker - 管道工作进程，消费 Redis Stream 任务

提供：
- PipelineWorker 类：从 TaskQueue 消费任务，通过 Semaphore 控制并发，
  执行 DocumentPipeline 处理，支持失败重试、死信队列、熔断机制。

特性：
- 启动前健康检查 Embedding 服务，不可用时轮询等待
- 单个文档处理总超时（默认 30 分钟）
- 熔断机制：连续 N 次失败后暂停消费，轮询恢复
"""

from __future__ import annotations

import asyncio
import logging
import socket
from typing import TYPE_CHECKING

from sqlalchemy import select

from app.config import get_settings
from app.pipeline.queue import FairLease, TaskMessage, TaskQueue
from app.pipeline.pipeline import CancelledError
from app.schema.db import Document

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.pipeline.pipeline import DocumentPipeline

logger = logging.getLogger("pipeline.worker")

# 不可重试的错误类型：文件不存在、参数错误、权限不足、任务取消
NON_RETRYABLE_ERRORS = (FileNotFoundError, ValueError, PermissionError, CancelledError)


class PipelineWorker:
    """管道工作进程，消费 Redis Stream 任务

    启动时先健康检查 Embedding 服务，通过后 claim_pending() 恢复中断任务，
    再循环 consume() 新任务。使用 asyncio.Semaphore 控制并发处理文件数。
    内置熔断机制，连续失败超过阈值时暂停消费。
    """

    def __init__(
        self,
        queue: TaskQueue,
        pipeline: "DocumentPipeline",
        db_session_factory: "async_sessionmaker[AsyncSession]",
        max_concurrent: int = 3,
        max_retries: int = 3,
        slow_queue: "TaskQueue | None" = None,
        slow_max_concurrent: int = 1,
    ):
        self._queue = queue
        # 慢道队列（大文件）。为 None 时退化为单队列行为，与历史完全一致。
        self._slow_queue = slow_queue
        self._pipeline = pipeline
        self._db_session_factory = db_session_factory
        self._max_concurrent = max_concurrent
        self._max_retries = max_retries
        self.semaphore = asyncio.Semaphore(max_concurrent)
        # 慢道额外信号量：限制慢道在途文档数，保证快道始终有
        # (max_concurrent - slow_max_concurrent) 个文档准入额度，永不被大文件占满。
        self._slow_max_concurrent = slow_max_concurrent
        self._slow_semaphore = asyncio.Semaphore(slow_max_concurrent)
        self._running = False
        self._consumer_name = f"worker-{socket.gethostname()}"
        self._tasks: set[asyncio.Task] = set()

        # 熔断状态
        settings = get_settings()
        self._circuit_breaker_threshold = settings.pipeline_circuit_breaker_threshold
        self._health_check_interval = settings.pipeline_health_check_interval
        self._task_timeout = settings.pipeline_task_timeout_minutes * 60  # 转为秒
        self._consecutive_failures = 0
        self._circuit_open = False

        # PEL 恢复阈值。启动时会把已有 PEL 的 KB 重新加入 ready；每轮调度
        # 只认领 idle 超过该阈值的孤儿消息。
        configured_idle_ms = settings.pipeline_claim_min_idle_minutes * 60 * 1000
        safe_floor_ms = (settings.pipeline_task_timeout_minutes + 5) * 60 * 1000
        self._claim_min_idle_ms = max(configured_idle_ms, safe_floor_ms)
        # 毒消息投递次数上限，复用 max_retries
        self._claim_max_delivery = self._max_retries
        self._fair_poll_ms = max(10, int(settings.pipeline_fair_poll_ms))

    async def start(self) -> None:
        """启动 Worker 循环：健康检查 → claim pending → consume new"""
        self._running = True
        logger.info(
            "Pipeline worker starting, max_concurrent=%d, task_timeout=%ds, "
            "circuit_breaker_threshold=%d",
            self._max_concurrent, self._task_timeout, self._circuit_breaker_threshold,
        )

        # 启动前健康检查 Embedding 服务
        await self._wait_for_embedding_service()

        logger.info("Pipeline worker started, embedding service available")
        print("[Worker] Pipeline worker initialized, embedding service healthy")

        # 启动时回收上一个实例遗留在 PEL 中的孤儿任务
        await self._reclaim_orphan_tasks()

        # 主消费循环
        while self._running:
            # 熔断检查
            if self._circuit_open:
                print("[Worker] ⚡ 熔断中，等待 Embedding 服务恢复...")
                logger.warning("Circuit breaker OPEN, waiting for embedding service recovery")
                await self._wait_for_embedding_service()
                self._circuit_open = False
                self._consecutive_failures = 0
                print("[Worker] ✅ Embedding 服务恢复，继续消费")
                logger.info("Circuit breaker CLOSED, resuming consumption")

            try:
                # Never accumulate an unbounded number of tasks that would each
                # perform a DB status lookup before reaching the processing
                # semaphore. Keep dispatch itself bounded.
                await self._wait_for_task_capacity()
                if not self._running:
                    break
                # 快道：从公平调度器选一个 KB，再读取该 KB 的一条任务。
                lease = await self._queue.acquire()
                dispatched = False
                if lease is not None:
                    # Prefer a due PEL entry for this KB; otherwise consume a new
                    # entry. This keeps recovery on the same fair scheduler path.
                    if await self._queue.has_pending(lease.kb_id):
                        messages = await self._queue.claim_one(
                            self._consumer_name,
                            lease=lease,
                            min_idle_ms=self._claim_min_idle_ms,
                            max_delivery_count=self._claim_max_delivery,
                            on_poison_pill=self._on_poison_pill,
                        )
                    else:
                        messages = []
                    if not messages:
                        messages = await self._queue.consume(
                            self._consumer_name,
                            count=1,
                            block_ms=self._fair_poll_ms,
                            lease=lease,
                        )
                    if not messages:
                        if await self._queue.has_pending(lease.kb_id):
                            await self._queue.mark_pending(lease.kb_id)
                            await self._queue.discard_release(lease)
                        else:
                            observed = await self._queue.generation(lease.kb_id)
                            await self._queue.mark_empty_if_unchanged(
                                lease.kb_id, observed
                            )
                            await self._queue.discard_release(lease)
                    else:
                        message_id, msg = messages[0]
                        task = asyncio.create_task(
                            self._process_task(
                                message_id,
                                msg,
                                queue=self._queue,
                                lease=lease,
                            )
                        )
                        self._tasks.add(task)
                        task.add_done_callback(self._tasks.discard)
                        dispatched = True

                # 慢道：大文件，受 _slow_semaphore 限制在途数。短轮询拉取
                # （block_ms=100）——注意 XREADGROUP 中 block=0 是“无限阻塞直到有消息”，
                # 并非不阻塞；队列空时会一直阻塞到 socket_timeout 触发
                # "Timeout reading from redis"。用 100ms 小正值做近似非阻塞拉取，
                # 快道的 5s 长轮询已提供主循环节流，这里只需快速探一下慢道。
                if (
                    self._slow_queue is not None
                    and not self._slow_semaphore.locked()
                    and len(self._tasks) < self._max_concurrent
                ):
                    slow_lease = await self._slow_queue.acquire()
                    if slow_lease is not None:
                        if await self._slow_queue.has_pending(slow_lease.kb_id):
                            slow_messages = await self._slow_queue.claim_one(
                                self._consumer_name,
                                lease=slow_lease,
                                min_idle_ms=self._claim_min_idle_ms,
                                max_delivery_count=self._claim_max_delivery,
                                on_poison_pill=self._on_poison_pill,
                            )
                        else:
                            slow_messages = []
                        if not slow_messages:
                            slow_messages = await self._slow_queue.consume(
                                self._consumer_name,
                                count=1,
                                block_ms=self._fair_poll_ms,
                                lease=slow_lease,
                            )
                        if not slow_messages:
                            if await self._slow_queue.has_pending(slow_lease.kb_id):
                                await self._slow_queue.mark_pending(slow_lease.kb_id)
                                await self._slow_queue.discard_release(slow_lease)
                            else:
                                observed = await self._slow_queue.generation(
                                    slow_lease.kb_id
                                )
                                await self._slow_queue.mark_empty_if_unchanged(
                                    slow_lease.kb_id, observed
                                )
                                await self._slow_queue.discard_release(slow_lease)
                        else:
                            message_id, msg = slow_messages[0]
                            task = asyncio.create_task(
                                self._process_task(
                                    message_id,
                                    msg,
                                    queue=self._slow_queue,
                                    lease=slow_lease,
                                )
                            )
                            self._tasks.add(task)
                            task.add_done_callback(self._tasks.discard)
                            dispatched = True

                if not dispatched:
                    await asyncio.sleep(self._fair_poll_ms / 1000)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Error consuming tasks: %s, retrying in 5s", e)
                await asyncio.sleep(5)

    async def _reclaim_orphan_tasks(self) -> None:
        """Mark KBs with recoverable PEL work ready for normal fair dispatch."""
        await self._recover_ready_from_pending(self._queue)
        if self._slow_queue is not None:
            await self._recover_ready_from_pending(self._slow_queue)

    async def _recover_ready_from_pending(self, queue: TaskQueue) -> None:
        """Re-add KBs with PEL work before startup recovery claims messages."""
        for kb_id in await queue.registry_snapshot():
            try:
                if await queue.has_pending(kb_id):
                    await queue.mark_pending(kb_id)
            except Exception as exc:
                logger.warning(
                    "Failed to restore ready state for pending KB %s: %s", kb_id, exc
                )

    async def _wait_for_task_capacity(self) -> None:
        """Backpressure the queue consumer before creating another DB-touching task."""
        while self._running and len(self._tasks) >= self._max_concurrent:
            await asyncio.sleep(0.05)

    async def _on_poison_pill(self, msg: TaskMessage, reason: str) -> None:
        """毒消息被移入 DLQ 后的回调：将对应文档标记为 failed

        避免反复崩溃的毒文档在消息进 DLQ 后，DB 状态仍停留在 processing，
        导致前端看到文档永久"处理中"。
        """
        print(f"[Worker] 💀 文档 {msg.doc_id} 判定为毒消息进入 DLQ: {reason}")
        logger.error(
            "Poison-pill document marked as failed: doc_id=%s (trace_id=%s), reason=%s",
            msg.doc_id, msg.trace_id, reason,
        )
        await self._mark_failed(msg.doc_id, f"重复崩溃，已停止重试: {reason}")

    async def stop(self) -> None:
        """停止 Worker，等待所有正在处理的任务完成。"""
        self._running = False
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _wait_for_embedding_service(self) -> None:
        """轮询等待 Embedding 服务可用"""
        attempt = 0
        while self._running:
            attempt += 1
            if await self._ping_embedding():
                if attempt > 1:
                    print(f"[Worker] ✅ Embedding 服务恢复（第 {attempt} 次检查）")
                    logger.info("Embedding service recovered after %d attempts", attempt)
                return
            print(
                f"[Worker] ⏳ Embedding 服务不可用，第 {attempt} 次检查失败，"
                f"{self._health_check_interval}s 后重试..."
            )
            logger.warning(
                "Embedding health check #%d failed, retrying in %ds...",
                attempt, self._health_check_interval,
            )
            await asyncio.sleep(self._health_check_interval)

    async def _ping_embedding(self) -> bool:
        """检查 Embedding 服务是否可用：发一个最小真实推理请求。

        这是主流知识库（WeKnora / Dify / Open-WebUI）的统一做法——以「能否成功 embed
        一小段文本」作为可用性判据，而非探 /health 或 /models：
        - /health 不是所有服务都有（云端 OpenAI 兼容网关、DashScope 等没有）。
        - /v1 路径前缀也因服务而异（TEI 裸 host、Infinity 根路径、DashScope /compatible-mode/v1、
          Azure 完全不同），靠推导 health 路径必然在某类服务上判错。
        - 最小推理请求直接复用「实际生效的 embedder」（manager.embedder，来自数据库 is_active
          配置），与入库时真正发请求的对象、地址、鉴权完全一致，判定结果最可信。

        注意：embedder.embed() 是直接 HTTP 调远程服务，不经过 Redis 入库队列，
        因此这里探活不会消费/占用任务队列。
        """
        try:
            from app.models.manager import get_model_manager

            manager = get_model_manager()
            # 直接发最小推理请求；占位 Provider（未配置）会抛错 → 判定不可用
            await asyncio.wait_for(manager.embedder.embed(["ping"]), timeout=10.0)
            return True
        except Exception as e:
            logger.debug("Embedding health check failed: %s", e)
            return False

    async def _process_task(
        self,
        message_id: str,
        msg: TaskMessage,
        queue: "TaskQueue | None" = None,
        lease: FairLease | None = None,
    ) -> None:
        """处理单个任务（带总超时）

        Args:
            message_id: 消息 ID
            msg: 任务消息
            queue: 该消息所属队列（快道或慢道）。None 时默认为快道 self._queue，
                   保证旧调用方（及测试）行为不变。
        """
        queue = queue or self._queue
        is_slow = self._slow_queue is not None and queue is self._slow_queue
        if lease is None:
            raise RuntimeError("fair ingestion task requires an acquired lease")

        # Slow tasks take their dedicated lane slot first, then both lanes compete
        # for the global processing semaphore. All DB work stays inside the slot.
        if is_slow:
            async with self._slow_semaphore:
                await self._process_task_admitted(
                    message_id, msg, queue, is_slow, lease
                )
        else:
            await self._process_task_admitted(message_id, msg, queue, is_slow, lease)

    async def _process_task_admitted(
        self,
        message_id: str,
        msg: TaskMessage,
        queue: TaskQueue,
        is_slow: bool,
        lease: FairLease,
    ) -> None:
        """Run one task only after acquiring a processing slot."""
        async with self.semaphore:
            await self._process_task_in_slot(
                message_id, msg, queue, is_slow, lease
            )

    async def _process_task_in_slot(
        self,
        message_id: str,
        msg: TaskMessage,
        queue: TaskQueue,
        is_slow: bool,
        lease: FairLease,
    ) -> None:
        """Perform the idempotency lookup and pipeline execution in a bounded slot."""
        # 幂等检查：文档已完成则跳过
        if await self._is_document_completed(msg.doc_id):
            print(f"[Worker] 文档 {msg.doc_id} 已完成/取消/删除，跳过")
            logger.info(
                "Document %s already completed, skipping (trace_id=%s)",
                msg.doc_id, msg.trace_id,
            )
            await queue.ack(message_id, lease=lease)
            await queue.release(lease)
            if await queue.has_work(lease.kb_id):
                await queue.mark_pending(lease.kb_id)
            else:
                await queue.remove_ready_if_drained(lease.kb_id)
            return

        print(f"[Worker] 📄 开始处理文档 {msg.doc_id} (lane={'slow' if is_slow else 'fast'}, retry={msg.retry_count}, trace_id={msg.trace_id})")
        logger.info(
            "Processing doc_id=%s, lane=%s, retry=%d, trace_id=%s",
            msg.doc_id, "slow" if is_slow else "fast", msg.retry_count, msg.trace_id,
        )

        try:
            renewal = asyncio.create_task(self._renew_lease_loop(queue, lease))
            try:
                await self._run_pipeline_guarded(message_id, msg, queue, lease)
            finally:
                renewal.cancel()
                await asyncio.gather(renewal, return_exceptions=True)
        finally:
            await queue.release(lease)
            if await queue.has_work(lease.kb_id):
                await queue.mark_pending(lease.kb_id)
            else:
                await queue.remove_ready_if_drained(lease.kb_id)

    async def _renew_lease_loop(self, queue: TaskQueue, lease: FairLease) -> None:
        """Keep a long-running document's KB slot alive for the full pipeline."""
        scheduler = queue.scheduler
        while True:
            await asyncio.sleep(scheduler.lease_renew_seconds)
            refreshed_task = asyncio.create_task(self._refresh_fair_slot(lease))
            try:
                refreshed = await asyncio.shield(refreshed_task)
            except asyncio.CancelledError:
                await refreshed_task
                raise
            if not refreshed:
                logger.error(
                    "Fair lease expired during processing lane=%s kb_id=%s",
                    lease.lane,
                    lease.kb_id,
                )
                return

    async def _refresh_fair_slot(self, lease: FairLease) -> bool:
        return await lease.scheduler.renew(lease)

    async def _run_pipeline_guarded(
        self,
        message_id: str,
        msg: TaskMessage,
        queue: "TaskQueue",
        lease: FairLease,
    ) -> None:
        """在文档准入信号量内执行 pipeline，处理成功/超时/失败。

        源文件权威存储在 MinIO（object_key）。处理前下载到临时文件，处理完毕
        （成功/失败/超时）删除临时文件。object_key 为空时回退用 msg.file_path
        （兼容历史消息与对象存储不可用的降级路径）。
        """
        try:
            async with self._resolve_file(msg) as file_path:
                # 单个文档处理总超时
                await asyncio.wait_for(
                    self._pipeline.process(
                        file_path=file_path,
                        doc_id=msg.doc_id,
                        kb_id=msg.kb_id,
                    ),
                    timeout=self._task_timeout,
                )
            # 处理成功，ACK 消息，重置熔断计数
            await queue.ack(message_id, lease=lease)
            self._consecutive_failures = 0
            print(f"[Worker] ✅ 文档 {msg.doc_id} 处理完成")
            logger.info(
                "Task completed: doc_id=%s (trace_id=%s)",
                msg.doc_id, msg.trace_id,
            )
        except asyncio.TimeoutError:
            error_msg = f"处理超时（超过 {self._task_timeout // 60} 分钟）"
            print(f"[Worker] ⏰ 文档 {msg.doc_id} {error_msg}")
            logger.error(
                "Task timeout for doc_id=%s (trace_id=%s): %s",
                msg.doc_id, msg.trace_id, error_msg,
            )
            # 超时直接标记失败，不重试
            await self._mark_failed(msg.doc_id, error_msg)
            await queue.ack(message_id, lease=lease)
            self._record_failure()
        except Exception as e:
            print(f"[Worker] ❌ 文档 {msg.doc_id} 处理失败: {type(e).__name__}: {e}")
            logger.error(
                "Task failed: doc_id=%s, error=%s (trace_id=%s)",
                msg.doc_id, e, msg.trace_id,
            )
            self._record_failure()
            await self._handle_failure(
                message_id, msg, e, queue=queue, lease=lease
            )

    def _resolve_file(self, msg: TaskMessage):
        """返回一个 async context manager，产出可供 pipeline 处理的本地文件路径。

        - object_key 存在：从 MinIO 下载到临时文件，退出时删除（权威路径）。
        - object_key 为空：回退使用 msg.file_path（历史消息 / 降级路径），不做清理。
        """
        import contextlib
        import os

        object_key = msg.object_key
        if object_key:
            from app.storage.object_store import materialized_file

            suffix = os.path.splitext(object_key)[1]
            return materialized_file(object_key, suffix)

        @contextlib.asynccontextmanager
        async def _local_path():
            yield msg.file_path

        return _local_path()

    def _record_failure(self) -> None:
        """记录失败次数，触发熔断"""
        self._consecutive_failures += 1
        if self._consecutive_failures >= self._circuit_breaker_threshold:
            self._circuit_open = True
            logger.error(
                "Circuit breaker OPEN: %d consecutive failures (threshold=%d)",
                self._consecutive_failures, self._circuit_breaker_threshold,
            )
            print(
                f"[Worker] ⚡ 熔断触发：连续 {self._consecutive_failures} 次失败"
            )

    async def _mark_failed(self, doc_id: str, error_message: str) -> None:
        """将文档标记为失败"""
        try:
            async with self._db_session_factory() as session:
                result = await session.execute(
                    select(Document).where(Document.id == doc_id)
                )
                doc = result.scalar_one_or_none()
                if doc and doc.status != "completed":
                    doc.status = "failed"
                    doc.error_message = error_message
                    await session.commit()
        except Exception as e:
            logger.warning("Failed to mark document %s as failed: %s", doc_id, e)

    async def _handle_failure(
        self, message_id: str, msg: TaskMessage, error: Exception,
        queue: "TaskQueue | None" = None,
        lease: FairLease | None = None,
    ) -> None:
        """失败处理

        - 不可重试错误直接进 DLQ
        - retry_count < max_retries 时指数退避重新入队（回到原所属队列/lane）
        - 否则移入 DLQ

        Args:
            queue: 消息所属队列。None 时默认快道 self._queue，保证旧调用方/测试不变。
        """
        queue = queue or self._queue
        error_str = f"{type(error).__name__}: {error}"

        # 不可重试错误直接进 DLQ
        if isinstance(error, NON_RETRYABLE_ERRORS):
            logger.error(
                "Non-retryable error for doc_id=%s, moving to DLQ: %s (trace_id=%s)",
                msg.doc_id, error_str, msg.trace_id,
            )
            await self._mark_failed(msg.doc_id, error_str)
            await queue.move_to_dlq(message_id, msg, error_str, lease=lease)
            return

        # 检查重试次数
        next_retry = msg.retry_count + 1
        if next_retry <= self._max_retries:
            delay = 2 ** (next_retry - 1)  # 1s, 2s, 4s
            print(
                f"[Worker] 🔄 文档 {msg.doc_id} 第 {next_retry}/{self._max_retries} 次重试，"
                f"{delay}s 后重新入队"
            )
            logger.warning(
                "Task failed for doc_id=%s (retry %d/%d), "
                "retrying in %ds: %s (trace_id=%s)",
                msg.doc_id, next_retry, self._max_retries,
                delay, error_str, msg.trace_id,
            )
            await queue.ack(message_id, lease=lease)
            await asyncio.sleep(delay)
            retry_msg = TaskMessage(
                doc_id=msg.doc_id,
                kb_id=msg.kb_id,
                file_path=msg.file_path,
                retry_count=next_retry,
                created_at=msg.created_at,
                trace_id=msg.trace_id,
                tenant_id=msg.tenant_id,
                object_key=msg.object_key,
            )
            await queue.enqueue(retry_msg)
        else:
            print(f"[Worker] 💀 文档 {msg.doc_id} 重试 {self._max_retries} 次后放弃，进入死信队列")
            logger.error(
                "Max retries exceeded for doc_id=%s, moving to DLQ: %s (trace_id=%s)",
                msg.doc_id, error_str, msg.trace_id,
            )
            await self._mark_failed(msg.doc_id, f"重试 {self._max_retries} 次后失败: {error_str}")
            await queue.move_to_dlq(message_id, msg, error_str, lease=lease)

    async def _is_document_completed(self, doc_id: str) -> bool:
        """检查文档是否应跳过处理"""
        try:
            async with self._db_session_factory() as session:
                result = await session.execute(
                    select(Document.status).where(Document.id == doc_id)
                )
                status = result.scalar_one_or_none()
                if status is None:
                    return True
                return status in ("completed", "cancelled")
        except Exception as e:
            logger.warning(
                "Failed to check document status for %s: %s", doc_id, e
            )
            return False
