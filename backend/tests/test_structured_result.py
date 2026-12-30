from __future__ import annotations

import asyncio
import time

import pytest

from app.agent.config import AgentConfig
from app.agent.tools.base import BaseTool, ToolImage, ToolResult
from app.agent.engine import AgentEngine, _tool_feedback_notice
from app.agent.events import AgentEvent, EventBus, EventType
from app.api.chat import _agent_event_to_sse, _resolve_parallel_tool_config
from app.agent.tools.registry import ToolRegistry
from app.models.llm.failures import LlmFailureInfo
from app.agent.tools.structured_result import (
    MAX_STRUCTURED_ARRAY_ITEMS,
    MAX_STRUCTURED_CONTENT_BYTES,
    StructuredResultValidationError,
    normalize_output_schema,
    normalize_structured_content,
)
from app.models.provider import LLMToolCall, StreamChunk


class _StructuredTool(BaseTool):
    @property
    def name(self) -> str:
        return "structured"

    @property
    def description(self) -> str:
        return "structured result test"

    @property
    def parameters(self) -> dict:
        return {"type": "object", "properties": {}}

    async def execute(self, args: dict) -> ToolResult:
        return ToolResult(
            success=True,
            output="x" * 100,
            structured_content={
                "kind": "dev.artoo.test.structured.v1",
                "data": {"value": "kept"},
            },
        )


class _ImageResultTool(BaseTool):
    @property
    def name(self) -> str:
        return "image_result"

    @property
    def description(self) -> str:
        return "image result truncation test"

    @property
    def parameters(self) -> dict:
        return {"type": "object", "properties": {}}

    async def execute(self, args: dict) -> ToolResult:
        return ToolResult(
            success=True,
            output="x" * 100,
            images=[
                ToolImage(
                    data=b"\x89PNG\r\n\x1a\npayload",
                    mime_type="image/png",
                    name="preview.png",
                )
            ],
        )


class _RecoverableFeedbackTool(BaseTool):
    def __init__(self) -> None:
        self.calls = 0

    @property
    def name(self) -> str:
        return "recoverable_feedback"

    @property
    def description(self) -> str:
        return "returns recoverable structured feedback"

    @property
    def parameters(self) -> dict:
        return {"type": "object", "properties": {}}

    async def execute(self, args: dict) -> ToolResult:
        self.calls += 1
        return ToolResult(
            success=False,
            error="temporary validation failure",
            structured_content={
                "kind": "io.example.tool-result.v1",
                "data": {"attempt": self.calls},
                "feedback": {
                    "status": "retryable_error",
                    "code": "io.example.temporary-failure",
                    "message": "Retry after correcting the request.",
                    "recoverable": True,
                    "next_actions": ["retry"],
                },
            },
        )


class _FeedbackAwareLLM:
    def __init__(self) -> None:
        self.calls = 0

    async def stream_with_tools(self, messages, tools, **kwargs):
        self.calls += 1
        if any(
            "retry_policy=budget_exhausted" in str(message.get("content") or "")
            for message in messages
        ):
            yield StreamChunk(content="finished", finish_reason="stop")
            return
        yield StreamChunk(
            tool_calls=[LLMToolCall(
                f"call-{self.calls}",
                "recoverable_feedback",
                "{}",
            )],
            finish_reason="tool_calls",
        )


class _TimedTool(BaseTool):
    def __init__(self, name: str, delay: float) -> None:
        self._name = name
        self._delay = delay
        self.started_at: float | None = None

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return "timed test tool"

    @property
    def parameters(self) -> dict:
        return {"type": "object", "properties": {}}

    async def execute(self, args: dict) -> ToolResult:
        self.started_at = time.perf_counter()
        await asyncio.sleep(self._delay)
        return ToolResult(success=True, output=self._name)


class _ExplodingTool(BaseTool):
    def __init__(self, name: str, delay: float = 0.01) -> None:
        self._name = name
        self._delay = delay
        self.started_at: float | None = None

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return "exploding test tool"

    @property
    def parameters(self) -> dict:
        return {"type": "object", "properties": {}}

    async def execute(self, args: dict) -> ToolResult:
        self.started_at = time.perf_counter()
        await asyncio.sleep(self._delay)
        raise RuntimeError("boom")


class _ConcurrencyProbe:
    def __init__(self) -> None:
        self.active = 0
        self.max_active = 0


class _ProbedTool(BaseTool):
    def __init__(self, name: str, probe: _ConcurrencyProbe, delay: float = 0.02) -> None:
        self._name = name
        self._probe = probe
        self._delay = delay

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return "concurrency probe tool"

    @property
    def parameters(self) -> dict:
        return {"type": "object", "properties": {}}

    async def execute(self, args: dict) -> ToolResult:
        self._probe.active += 1
        self._probe.max_active = max(self._probe.max_active, self._probe.active)
        try:
            await asyncio.sleep(self._delay)
        finally:
            self._probe.active -= 1
        return ToolResult(success=True, output=self._name)


class _TwoToolLLM:
    def __init__(self) -> None:
        self.calls = 0

    async def stream_with_tools(self, messages, tools, **kwargs):
        self.calls += 1
        if any(message.get("role") == "tool" for message in messages):
            yield StreamChunk(content="finished", finish_reason="stop")
            return
        yield StreamChunk(
            tool_calls=[
                LLMToolCall("slow-call", "slow_tool", "{}"),
                LLMToolCall("fast-call", "fast_tool", "{}"),
            ],
            finish_reason="tool_calls",
        )


class _ToolCallListLLM:
    def __init__(self, tool_calls: list[LLMToolCall]) -> None:
        self._tool_calls = tool_calls

    async def stream_with_tools(self, messages, tools, **kwargs):
        if any(message.get("role") == "tool" for message in messages):
            yield StreamChunk(content="finished", finish_reason="stop")
            return
        yield StreamChunk(tool_calls=self._tool_calls, finish_reason="tool_calls")


def test_normalize_structured_content_accepts_valid_envelope():
    content = {
        "kind": "dev.law-agent-lite.legal-provision-search.v1",
        "data": {
            "query": "民法典第146条",
            "items": [{"lawName": "中华人民共和国民法典"}],
        },
    }

    assert normalize_structured_content(content) == content


def test_normalize_structured_content_accepts_bounded_feedback():
    content = {
        "kind": "io.example.tool-result.v1",
        "data": {"value": "kept"},
        "feedback": {
            "status": "needs_evidence",
            "code": "io.example.needs-evidence",
            "message": "Provide a source identifier.",
            "recoverable": True,
            "next_actions": ["request_source", "retry"],
        },
    }

    assert normalize_structured_content(content) == content
    notice = _tool_feedback_notice(content)
    assert "status=needs_evidence" in notice
    assert "next_actions=request_source | retry" in notice


def test_normalize_structured_content_rejects_invalid_feedback():
    with pytest.raises(StructuredResultValidationError):
        normalize_structured_content({
            "kind": "io.example.tool-result.v1",
            "data": {},
            "feedback": {"status": "unknown"},
        })
    with pytest.raises(StructuredResultValidationError):
        normalize_structured_content({
            "kind": "io.example.tool-result.v1",
            "data": {},
            "feedback": {
                "status": "retryable_error",
                "next_actions": ["x" * 201],
            },
        })


def test_normalize_structured_content_validates_output_schema():
    schema = {
        "type": "object",
        "required": ["kind", "data"],
        "properties": {
            "kind": {"const": "dev.law-agent-lite.legal-provision-search.v1"},
            "data": {
                "type": "object",
                "required": ["items"],
                "properties": {"items": {"type": "array"}},
            },
        },
    }
    normalized_schema = normalize_output_schema(schema)

    normalized = normalize_structured_content(
        {
            "kind": "dev.law-agent-lite.legal-provision-search.v1",
            "data": {"items": []},
        },
        output_schema=normalized_schema,
    )

    assert normalized["data"] == {"items": []}


@pytest.mark.parametrize(
    "content",
    [
        {"kind": "Invalid Kind", "data": {}},
        {"kind": "dev.test.result.v1"},
        {"kind": "dev.test.result.v1", "data": {"__proto__": {}}},
        {
            "kind": "dev.test.result.v1",
            "data": {"items": list(range(MAX_STRUCTURED_ARRAY_ITEMS + 1))},
        },
    ],
)
def test_normalize_structured_content_rejects_invalid_generic_shape(content):
    with pytest.raises(StructuredResultValidationError):
        normalize_structured_content(content)


def test_normalize_structured_content_rejects_oversized_payload():
    content = {
        "kind": "dev.test.result.v1",
        "data": {"text": "x" * MAX_STRUCTURED_CONTENT_BYTES},
    }

    with pytest.raises(StructuredResultValidationError):
        normalize_structured_content(content)


def test_output_schema_rejects_external_refs():
    with pytest.raises(StructuredResultValidationError):
        normalize_output_schema({
            "$ref": "https://example.com/schema.json",
        })


def test_unresolvable_local_ref_degrades_to_validation_error():
    schema = normalize_output_schema({"$ref": "#/$defs/missing"})

    with pytest.raises(StructuredResultValidationError):
        normalize_structured_content(
            {"kind": "dev.test.result.v1", "data": {}},
            output_schema=schema,
        )


def test_tool_registry_preserves_structured_content_when_text_is_truncated():
    registry = ToolRegistry(max_tool_output_chars=10)
    registry.register(_StructuredTool())

    result = asyncio.run(registry.execute("structured", {}))

    assert result.output.startswith("[...trunca")
    assert len(result.output) <= 10
    assert result.structured_content == {
        "kind": "dev.artoo.test.structured.v1",
        "data": {"value": "kept"},
    }


def test_tool_registry_preserves_images_when_text_is_truncated():
    registry = ToolRegistry(max_tool_output_chars=10)
    registry.register(_ImageResultTool())

    result = asyncio.run(registry.execute("image_result", {}))

    assert result.output.startswith("[...trunca")
    assert len(result.images) == 1
    assert result.images[0].data == b"\x89PNG\r\n\x1a\npayload"


def test_tool_result_sse_exposes_image_metadata_without_payload():
    event = AgentEvent(
        EventType.TOOL_RESULT,
        "session",
        data={
            "tool_call_id": "call_image",
            "tool_name": "view_image",
            "success": True,
            "duration_ms": 42,
            "files": [],
            "image_count": 1,
            "images": [{
                "name": ".artoo/previews/page-1.png",
                "mime_type": "image/png",
            }],
        },
    )

    payload = _agent_event_to_sse(event)

    assert payload["image_count"] == 1
    assert payload["images"] == [{
        "name": ".artoo/previews/page-1.png",
        "mime_type": "image/png",
    }]
    assert "data" not in payload["images"][0]


def test_structured_feedback_is_included_in_tool_result_sse():
    payload = {
        "kind": "io.example.tool-result.v1",
        "data": {"value": "kept"},
        "feedback": {
            "status": "rejected",
            "code": "io.example.validation-failed",
            "message": "Fix the proposal.",
            "recoverable": True,
            "next_actions": ["revise"],
        },
    }

    event = AgentEvent(
        EventType.TOOL_RESULT,
        "session",
        {
            "tool_call_id": "call-1",
            "tool_name": "external_tool",
            "success": False,
            "duration_ms": 3,
            "files": [],
            "structured_content": payload,
        },
    )

    assert _agent_event_to_sse(event)["structured_content"] == payload


def test_recoverable_feedback_has_a_bounded_retry_budget():
    tool = _RecoverableFeedbackTool()
    llm = _FeedbackAwareLLM()
    registry = ToolRegistry()
    registry.register(tool)
    engine = AgentEngine(
        AgentConfig(
            system_prompt="stable",
            max_iterations=8,
        ),
        llm,
        registry,
        EventBus(),
    )

    state = asyncio.run(engine.execute("session", "retry safely"))

    assert state.final_answer == "finished"
    assert tool.calls == 3
    assert llm.calls == 4


def test_non_recoverable_feedback_marks_retry_forbidden():
    notice = _tool_feedback_notice({
        "kind": "io.example.tool-result.v1",
        "data": {},
        "feedback": {
            "status": "rejected",
            "code": "io.example.invalid",
            "recoverable": False,
        },
    })

    assert "recoverable=false" in notice
    assert "retry_policy=do_not_retry" in notice


def test_sequential_tool_result_is_emitted_before_next_tool_starts():
    slow = _TimedTool("slow_tool", 0.05)
    fast = _TimedTool("fast_tool", 0.01)
    registry = ToolRegistry()
    registry.register(slow)
    registry.register(fast)
    bus = EventBus()
    result_times = {}

    async def collect(event):
        if event.type == EventType.TOOL_RESULT:
            result_times[event.data["tool_name"]] = time.perf_counter()

    bus.on(EventType.TOOL_RESULT, collect)
    engine = AgentEngine(
        AgentConfig(
            system_prompt="stable",
            max_iterations=2,
            parallel_tool_calls=False,
        ),
        _TwoToolLLM(),
        registry,
        bus,
    )

    state = asyncio.run(engine.execute("session", "run tools"))

    assert state.final_answer == "finished"
    assert fast.started_at is not None
    assert result_times["slow_tool"] < fast.started_at


def test_parallel_tool_calls_overlap_and_preserve_result_order():
    slow = _TimedTool("slow_tool", 0.05)
    fast = _TimedTool("fast_tool", 0.01)
    registry = ToolRegistry()
    registry.register(slow)
    registry.register(fast)
    bus = EventBus()
    result_times = {}

    async def collect(event):
        if event.type == EventType.TOOL_RESULT:
            result_times[event.data["tool_name"]] = time.perf_counter()

    bus.on(EventType.TOOL_RESULT, collect)
    engine = AgentEngine(
        AgentConfig(
            system_prompt="stable",
            max_iterations=2,
            parallel_tool_calls=True,
            tool_call_max_concurrency=2,
        ),
        _TwoToolLLM(),
        registry,
        bus,
    )

    state = asyncio.run(engine.execute("session", "run tools"))

    assert state.final_answer == "finished"
    assert slow.started_at is not None
    assert fast.started_at is not None
    assert fast.started_at < result_times["slow_tool"]
    assert result_times["fast_tool"] < result_times["slow_tool"]
    assert [record.name for record in state.steps[0].tool_calls] == [
        "slow_tool",
        "fast_tool",
    ]


def test_parallel_tool_calls_isolate_tool_exceptions():
    exploding = _ExplodingTool("exploding_tool")
    healthy = _TimedTool("healthy_tool", 0.01)
    registry = ToolRegistry()
    registry.register(exploding)
    registry.register(healthy)
    engine = AgentEngine(
        AgentConfig(
            system_prompt="stable",
            max_iterations=2,
            parallel_tool_calls=True,
            tool_call_max_concurrency=2,
        ),
        _ToolCallListLLM([
            LLMToolCall("exploding-call", "exploding_tool", "{}"),
            LLMToolCall("healthy-call", "healthy_tool", "{}"),
        ]),
        registry,
        EventBus(),
    )

    state = asyncio.run(engine.execute("session", "run tools"))

    records = {record.name: record for record in state.steps[0].tool_calls}
    assert state.final_answer == "finished"
    assert records["exploding_tool"].result is not None
    assert records["exploding_tool"].result.success is False
    assert "boom" in records["exploding_tool"].result.error
    assert records["healthy_tool"].result is not None
    assert records["healthy_tool"].result.success is True


def test_parallel_tool_calls_respect_max_concurrency():
    probe = _ConcurrencyProbe()
    registry = ToolRegistry()
    for name in ("tool_a", "tool_b", "tool_c"):
        registry.register(_ProbedTool(name, probe))
    engine = AgentEngine(
        AgentConfig(
            system_prompt="stable",
            max_iterations=2,
            parallel_tool_calls=True,
            tool_call_max_concurrency=2,
        ),
        _ToolCallListLLM([
            LLMToolCall("call-a", "tool_a", "{}"),
            LLMToolCall("call-b", "tool_b", "{}"),
            LLMToolCall("call-c", "tool_c", "{}"),
        ]),
        registry,
        EventBus(),
    )

    state = asyncio.run(engine.execute("session", "run tools"))

    assert state.final_answer == "finished"
    assert probe.max_active == 2


def test_parallel_tool_config_requires_preset_opt_in_and_clamps_platform_cap():
    assert _resolve_parallel_tool_config({}, 4) == (False, 4)
    assert _resolve_parallel_tool_config({"parallel_tool_calls": True}, 4) == (
        True,
        4,
    )
    assert _resolve_parallel_tool_config(
        {"parallel_tool_calls": True}, 0
    ) == (True, 1)
    assert _resolve_parallel_tool_config(
        {"parallel_tool_calls": True}, "invalid"
    ) == (True, 1)
    assert _resolve_parallel_tool_config(
        {"parallel_tool_calls": "false"}, 4
    ) == (False, 4)


def test_tool_progress_serializes_as_a_separate_sse_event():
    event = AgentEvent(
        EventType.TOOL_PROGRESS,
        "session",
        {
            "tool_call_id": "call-1",
            "tool_name": "summarize_documents",
            "iteration": 1,
            "phase": "document",
            "completed": 4,
            "total": 20,
            "filename": "a.pdf",
            "cache_hit": False,
            "elapsed_ms": 1200,
        },
    )

    payload = _agent_event_to_sse(event)

    assert payload["type"] == "tool_progress"
    assert payload["completed"] == 4
    assert payload["total"] == 20
    assert payload["filename"] == "a.pdf"


class _RetryEchoTool(BaseTool):
    @property
    def name(self) -> str:
        return "echo"

    @property
    def description(self) -> str:
        return "Echo"

    @property
    def parameters(self) -> dict:
        return {"type": "object", "properties": {}}

    async def execute(self, args: dict) -> ToolResult:
        return ToolResult(success=True, output="observed")


class _TransientThenSuccessLLM:
    def __init__(self) -> None:
        self.calls = 0

    async def stream_with_tools(self, messages, tools, **kwargs):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("vLLM 连接失败: timed out")
        yield StreamChunk(content="finished", finish_reason="stop")


class _ReasoningThenTimeoutLLM:
    def __init__(self) -> None:
        self.calls = 0

    async def stream_with_tools(self, messages, tools, **kwargs):
        self.calls += 1
        yield StreamChunk(reasoning="visible plan", response_type="thinking")
        raise RuntimeError("LLM stream stalled: no output for 45s")


class _ToolThenPermanentTimeoutLLM:
    def __init__(self) -> None:
        self.calls = 0

    async def stream_with_tools(self, messages, tools, **kwargs):
        self.calls += 1
        if self.calls == 1:
            yield StreamChunk(
                tool_calls=[LLMToolCall("call-1", "echo", "{}")],
                finish_reason="tool_calls",
            )
            return
        raise RuntimeError("vLLM 连接失败: timed out")


def _retry_engine(llm, *, with_echo: bool = False):
    registry = ToolRegistry()
    if with_echo:
        registry.register(_RetryEchoTool())
    events = []
    bus = EventBus()

    async def collect(event):
        events.append(event)

    bus.on(None, collect)
    engine = AgentEngine(
        AgentConfig(
            system_prompt="test",
            max_iterations=3,
            compaction_checkpoint_enabled=False,
        ),
        llm,
        registry,
        bus,
    )
    return engine, events


def test_transient_failure_emits_retry_event_before_next_attempt(monkeypatch) -> None:
    import app.agent.engine as engine_module

    monkeypatch.setattr(engine_module, "_retry_delay_ms", lambda _attempt: 0)
    llm = _TransientThenSuccessLLM()
    engine, events = _retry_engine(llm)

    state = asyncio.run(engine.execute("session", "question"))

    retry_events = [event for event in events if event.type == EventType.LLM_RETRY]
    assert state.final_answer == "finished"
    assert llm.calls == 2
    assert len(retry_events) == 1
    assert retry_events[0].data == {
        "message": "模型响应中断，正在重试（第 2/3 次）",
        "code": "LLM_TIMEOUT",
        "stage": "llm_call",
        "retryable": True,
        "attempt": 1,
        "next_attempt": 2,
        "max_attempts": 3,
        "delay_ms": 0,
        "iteration": 0,
    }


def test_visible_reasoning_disables_automatic_retry() -> None:
    llm = _ReasoningThenTimeoutLLM()
    engine, events = _retry_engine(llm)

    state = asyncio.run(engine.execute("session", "question"))

    assert llm.calls == 1
    assert not [event for event in events if event.type == EventType.LLM_RETRY]
    assert "遇到错误" in state.final_answer
    error_events = [event for event in events if event.type == EventType.ERROR]
    assert len(error_events) == 1
    assert error_events[0].data["code"] == "LLM_TIMEOUT"
    assert error_events[0].data["attempts"] == 1


def test_llm_failure_after_tool_execution_does_not_synthesize(monkeypatch) -> None:
    import app.agent.engine as engine_module

    monkeypatch.setattr(engine_module, "_retry_delay_ms", lambda _attempt: 0)
    llm = _ToolThenPermanentTimeoutLLM()
    engine, events = _retry_engine(llm, with_echo=True)

    state = asyncio.run(engine.execute("session", "question"))

    assert llm.calls == 4
    assert "遇到错误" in state.final_answer
    assert len([event for event in events if event.type == EventType.LLM_RETRY]) == 2
    assert len([event for event in events if event.type == EventType.TOOL_RESULT]) == 1
    assert len([event for event in events if event.type == EventType.ERROR]) == 1


def test_llm_retry_and_error_map_to_structured_sse() -> None:
    retry_sse = _agent_event_to_sse(AgentEvent(
        type=EventType.LLM_RETRY,
        session_id="session",
        data={
            "message": "模型响应中断，正在重试（第 2/3 次）",
            "code": "LLM_STREAM_IDLE_TIMEOUT",
            "stage": "tool_call_generation",
            "retryable": True,
            "attempt": 1,
            "next_attempt": 2,
            "max_attempts": 3,
            "delay_ms": 1100,
            "iteration": 2,
        },
    ))
    error_sse = _agent_event_to_sse(AgentEvent(
        type=EventType.ERROR,
        session_id="session",
        data={
            "error": "模型响应超时，已停止等待。请重试。",
            "code": "LLM_STREAM_IDLE_TIMEOUT",
            "stage": "tool_call_generation",
            "retryable": True,
            "attempts": 3,
        },
    ))

    assert retry_sse == {
        "type": "llm_retry",
        "message": "模型响应中断，正在重试（第 2/3 次）",
        "code": "LLM_STREAM_IDLE_TIMEOUT",
        "stage": "tool_call_generation",
        "retryable": True,
        "attempt": 1,
        "next_attempt": 2,
        "max_attempts": 3,
        "delay_ms": 1100,
        "iteration": 2,
    }
    assert error_sse == {
        "type": "error",
        "content": "模型响应超时，已停止等待。请重试。",
        "code": "LLM_STREAM_IDLE_TIMEOUT",
        "stage": "tool_call_generation",
        "retryable": True,
        "attempts": 3,
    }


def test_non_transient_http_failure_is_not_retryable() -> None:
    failure = LlmFailureInfo.from_exception(RuntimeError("HTTP 400 Bad Request"))

    assert failure.code == "LLM_HTTP_400"
    assert failure.status == 400
    assert failure.retryable is False
