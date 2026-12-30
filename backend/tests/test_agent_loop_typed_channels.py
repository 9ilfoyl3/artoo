from __future__ import annotations

import asyncio

from app.agent.config import AgentConfig
from app.agent.content_classifier import PlainContentClassifier
from app.agent.engine import AgentEngine
from app.agent.events import EventBus, EventType
from app.agent.tools.base import BaseTool, ToolImage, ToolResult
from app.agent.tools.registry import ToolRegistry
from app.api.chat import _agent_event_to_sse
from app.api.chat import _reconstruct_assistant_turn
from app.models.provider import LLMToolCall, StreamChunk


class ScriptedLLM:
    def __init__(self, responses: list[list[StreamChunk]]):
        self.responses = responses
        self.calls = 0
        self.kwargs: dict = {}
        self.messages_by_call: list[list[dict]] = []

    async def stream_with_tools(self, messages, tools, **kwargs):
        self.kwargs = kwargs
        self.messages_by_call.append([dict(message) for message in messages])
        chunks = self.responses[self.calls]
        self.calls += 1
        for chunk in chunks:
            yield chunk


class EchoTool(BaseTool):
    @property
    def name(self) -> str:
        return "echo"

    @property
    def description(self) -> str:
        return "Echo test"

    @property
    def parameters(self) -> dict:
        return {"type": "object", "properties": {}}

    async def execute(self, args: dict) -> ToolResult:
        return ToolResult(
            success=True,
            output="observed",
            structured_content={
                "kind": "dev.artoo.test.echo.v1",
                "data": {"value": "observed"},
            },
        )


class ImageTool(BaseTool):
    @property
    def name(self) -> str:
        return "image_tool"

    @property
    def description(self) -> str:
        return "Return a test image"

    @property
    def parameters(self) -> dict:
        return {"type": "object", "properties": {}}

    async def execute(self, args: dict) -> ToolResult:
        return ToolResult(
            success=True,
            output="image ready",
            images=[
                ToolImage(
                    data=b"\x89PNG\r\n\x1a\npayload",
                    mime_type="image/png",
                    name="preview.png",
                )
            ],
        )


def _engine(responses: list[list[StreamChunk]]):
    llm = ScriptedLLM(responses)
    registry = ToolRegistry()
    registry.register(EchoTool())
    events: list = []

    async def collect(event):
        events.append(event)

    bus = EventBus()
    bus.on(None, collect)
    engine = AgentEngine(
        AgentConfig(system_prompt="test", max_iterations=3, max_output_tokens=123),
        llm,
        registry,
        bus,
    )
    return engine, llm, events


def _image_engine(responses: list[list[StreamChunk]], *, supports_image_input: bool):
    llm = ScriptedLLM(responses)
    registry = ToolRegistry()
    registry.register(ImageTool())
    bus = EventBus()
    engine = AgentEngine(
        AgentConfig(
            system_prompt="test",
            max_iterations=3,
            supports_image_input=supports_image_input,
        ),
        llm,
        registry,
        bus,
    )
    return engine, llm


def test_native_reasoning_and_natural_text_stop():
    engine, llm, events = _engine([[
        StreamChunk(reasoning="think ", response_type="thinking"),
        StreamChunk(content="hello", response_type="content"),
        StreamChunk(finish_reason="stop", response_type="content"),
    ]])

    state = asyncio.run(engine.execute("session", "hello"))

    kinds = [event.type for event in events]
    assert EventType.REASONING_DELTA in kinds
    assert EventType.TEXT_DELTA in kinds
    assert EventType.TURN_END in kinds
    assert "thought" not in {event.type.value for event in events}
    assert "final_answer" not in {event.type.value for event in events}
    assert state.final_answer == "hello"
    assert llm.kwargs["max_tokens"] == 123
    assert llm.kwargs["enable_thinking"] is True
    assert "最终回答必须使用中文" not in llm.messages_by_call[0][0]["content"]
    assert "<response_contract>" in llm.messages_by_call[0][-1]["content"]


def test_short_followup_inherits_history_language_in_engine_contract():
    engine, llm, _events = _engine([
        [StreamChunk(content="继续内容", finish_reason="stop")],
    ])

    history = [
        {"role": "user", "content": "请分析合同条款"},
        {"role": "assistant", "content": "English reasoning is tolerated."},
    ]
    state = asyncio.run(engine.execute("session", "1", llm_context=history))

    assert state.final_answer == "继续内容"
    assert "最终回答必须使用中文" in llm.messages_by_call[0][-1]["content"]


def test_vision_model_receives_tool_images_as_multimodal_user_content():
    engine, llm = _image_engine(
        [
            [StreamChunk(
                tool_calls=[LLMToolCall("img-1", "image_tool", "{}")],
                finish_reason="tool_calls",
            )],
            [StreamChunk(content="继续生成最终回答", finish_reason="stop")],
        ],
        supports_image_input=True,
    )

    state = asyncio.run(engine.execute("session", "检查图片"))

    assert state.final_answer == "继续生成最终回答"
    second_call_messages = llm.messages_by_call[1]
    image_messages = [
        message for message in second_call_messages
        if isinstance(message.get("content"), list)
    ]
    assert len(image_messages) == 1
    blocks = image_messages[0]["content"]
    image_block = next(block for block in blocks if block["type"] == "image_url")
    assert image_block["image_url"]["url"].startswith(
        "data:image/png;base64,"
    )
    assert "Images returned by tool image_tool" in blocks[0]["text"]


def test_non_vision_model_receives_image_omission_instead_of_image_payload():
    engine, llm = _image_engine(
        [
            [StreamChunk(
                tool_calls=[LLMToolCall("img-1", "image_tool", "{}")],
                finish_reason="tool_calls",
            )],
            [StreamChunk(content="使用程序化检查", finish_reason="stop")],
        ],
        supports_image_input=False,
    )

    asyncio.run(engine.execute("session", "检查图片"))

    second_call_messages = llm.messages_by_call[1]
    assert not any(
        isinstance(message.get("content"), list)
        for message in second_call_messages
    )
    tool_message = next(
        message for message in second_call_messages
        if message.get("role") == "tool"
    )
    assert "image result(s) omitted" in tool_message["content"]


def test_plain_content_before_tools_is_reasoning_then_loop_continues():
    engine, _llm, events = _engine([
        [
            StreamChunk(content="plan", response_type="content"),
            StreamChunk(
                tool_calls=[LLMToolCall("call-1", "echo", "{}")],
                finish_reason="tool_calls",
                response_type="tool_call",
            ),
        ],
        [StreamChunk(content="done", finish_reason="stop")],
    ])

    state = asyncio.run(engine.execute("session", "question"))

    reasoning = "".join(
        event.data["content"] for event in events if event.type == EventType.REASONING_DELTA
    )
    answer = "".join(
        event.data["content"] for event in events if event.type == EventType.TEXT_DELTA
    )
    assert reasoning == "plan"
    assert answer == "done"
    assert state.final_answer == "done"
    assert state.steps[0].tool_calls[0].result is not None
    assert state.steps[0].tool_calls[0].result.output == "observed"
    tool_result = next(
        event for event in events if event.type == EventType.TOOL_RESULT
    )
    assert tool_result.data["structured_content"] == {
        "kind": "dev.artoo.test.echo.v1",
        "data": {"value": "observed"},
    }
    assert _llm.messages_by_call[1][-2]["role"] == "assistant"
    assert _llm.messages_by_call[1][-2]["tool_calls"][0]["id"] == "call-1"
    assert _llm.messages_by_call[1][-1] == {
        "role": "tool",
        "tool_call_id": "call-1",
        "content": "observed",
    }


def test_length_plain_text_continues_once_and_keeps_prefix():
    engine, llm, events = _engine([
        [StreamChunk(content="第一段", finish_reason="length")],
        [StreamChunk(content="第二段", finish_reason="stop")],
    ])

    state = asyncio.run(engine.execute("session", "继续写"))

    assert state.final_answer == "第一段第二段"
    assert state.degraded is False
    assert llm.calls == 2
    assert llm.messages_by_call[1][-2] == {
        "role": "assistant",
        "content": "第一段",
    }
    assert "cut off by the output limit" in llm.messages_by_call[1][-1]["content"]
    assert not any(
        event.type == EventType.ERROR for event in events
    )
    assert [event.data["finish_reason"] for event in events if event.type == EventType.TURN_END] == [
        "stop",
    ]


def test_length_ending_after_one_continuation_is_explicitly_degraded():
    engine, llm, events = _engine([
        [StreamChunk(content="第一段", finish_reason="length")],
        [StreamChunk(content="第二段", finish_reason="length")],
    ])

    state = asyncio.run(engine.execute("session", "继续写"))

    assert state.final_answer == "第一段第二段"
    assert state.degraded is True
    assert llm.calls == 2
    assert any(
        event.type == EventType.ERROR
        and event.data["code"] == "LLM_OUTPUT_LIMIT"
        for event in events
    )
    assert [
        event.data["finish_reason"]
        for event in events
        if event.type == EventType.TURN_END
    ] == ["length"]


def test_length_empty_response_fails_without_nudging():
    engine, llm, events = _engine([
        [StreamChunk(content="", finish_reason="length")],
    ])

    state = asyncio.run(engine.execute("session", "回答"))

    assert llm.calls == 1
    assert state.degraded is True
    assert "输出达到上限" in state.final_answer
    assert any(
        event.type == EventType.ERROR
        and event.data["code"] == "LLM_OUTPUT_LIMIT"
        for event in events
    )


def test_length_tool_call_is_rejected_without_execution():
    class _FailIfCalledTool(EchoTool):
        async def execute(self, args: dict) -> ToolResult:
            raise AssertionError("truncated tool call must not execute")

    llm = ScriptedLLM([
        [
            StreamChunk(
                content="partial plan",
                tool_calls=[LLMToolCall("call-1", "echo", '{"value": 1}')],
                finish_reason="length",
            ),
        ],
        [StreamChunk(content="done", finish_reason="stop")],
    ])
    registry = ToolRegistry()
    registry.register(_FailIfCalledTool())
    bus = EventBus()
    events = []

    async def collect(event):
        events.append(event)

    bus.on(None, collect)
    engine = AgentEngine(
        AgentConfig(system_prompt="test", max_iterations=3),
        llm,
        registry,
        bus,
    )

    state = asyncio.run(engine.execute("session", "question"))

    record = state.steps[0].tool_calls[0]
    assert record.result is not None
    assert record.result.success is False
    assert "output limit" in record.result.error
    assert state.final_answer == "done"
    assert any(
        event.type == EventType.TOOL_RESULT
        and event.data["success"] is False
        for event in events
    )


def test_native_reasoning_is_replayed_with_tool_calls():
    engine, llm, _events = _engine([
        [
            StreamChunk(reasoning="中文计划", response_type="thinking"),
            StreamChunk(
                tool_calls=[LLMToolCall("call-1", "echo", "{}")],
                finish_reason="tool_calls",
                response_type="tool_call",
            ),
        ],
        [StreamChunk(content="答案", finish_reason="stop")],
    ])

    state = asyncio.run(engine.execute("session", "问题"))

    assert state.final_answer == "答案"
    assert llm.messages_by_call[1][-2] == {
        "role": "assistant",
        "content": "",
        "reasoning_content": "中文计划",
        "tool_calls": [{
            "id": "call-1",
            "type": "function",
            "function": {"name": "echo", "arguments": "{}"},
        }],
    }


def test_tagged_thinking_crosses_provider_chunks():
    classifier = PlainContentClassifier()
    fragments = []
    for delta in ("<thi", "nk>why</thin", "k>answer"):
        fragments.extend(classifier.feed(delta))
    fragments.extend(classifier.finalize("text"))

    reasoning = "".join(f.text for f in fragments if f.kind == "reasoning")
    text = "".join(f.text for f in fragments if f.kind == "text")
    assert reasoning == "why"
    assert text == "answer"


def test_sse_uses_channel_event_names():
    from app.agent.events import AgentEvent

    reasoning = _agent_event_to_sse(AgentEvent(
        EventType.REASONING_DELTA, "session", {"content": "why", "iteration": 0},
    ))
    text = _agent_event_to_sse(AgentEvent(
        EventType.TEXT_DELTA, "session", {"content": "answer", "iteration": 1},
    ))
    turn_end = _agent_event_to_sse(AgentEvent(
        EventType.TURN_END, "session", {"finish_reason": "stop"},
    ))
    tool_result = _agent_event_to_sse(AgentEvent(
        EventType.TOOL_RESULT,
        "session",
        {
            "tool_call_id": "call-1",
            "tool_name": "echo",
            "success": True,
            "duration_ms": 3,
            "files": [],
            "output": "observed",
            "structured_content": {
                "kind": "dev.artoo.test.echo.v1",
                "data": {"value": "observed"},
            },
        },
    ))

    assert reasoning == {"type": "reasoning_delta", "content": "why", "iteration": 0}
    assert text == {"type": "text_delta", "content": "answer", "iteration": 1}
    assert turn_end == {"type": "turn_end", "finish_reason": "stop"}
    assert tool_result == {
        "type": "tool_result",
        "tool_call_id": "call-1",
        "tool_name": "echo",
        "success": True,
        "duration_ms": 3,
        "files": [],
        "output": "observed",
        "structured_content": {
            "kind": "dev.artoo.test.echo.v1",
            "data": {"value": "observed"},
        },
    }


def test_history_reconstructs_new_and_legacy_agent_steps():
    new_steps = [
        {"type": "reasoning_delta", "content": "plan", "iteration": 0},
        {"type": "tool_call", "tool_name": "echo", "tool_call_id": "call-1", "arguments": {}, "iteration": 0},
        {"type": "tool_result", "tool_call_id": "call-1", "iteration": 0},
        {"type": "text_delta", "content": "new answer", "iteration": 1},
    ]
    new_messages = _reconstruct_assistant_turn("new answer", new_steps)
    assert new_messages[0]["role"] == "assistant"
    assert new_messages[0]["content"] == "plan"
    assert new_messages[0]["tool_calls"][0]["function"]["name"] == "echo"
    assert new_messages[1]["role"] == "tool"
    assert new_messages[-1] == {"role": "assistant", "content": "new answer"}

    legacy_steps = [
        {"type": "thought", "content": "legacy plan", "iteration": 0},
        {"type": "tool_call", "tool_name": "grep_chunks", "tool_call_id": "old-1", "arguments": {}, "iteration": 0},
        {"type": "final_answer", "content": "", "done": True, "iteration": 1},
    ]
    legacy_messages = _reconstruct_assistant_turn("legacy answer", legacy_steps)
    assert legacy_messages[0]["content"] == "legacy plan"
    assert legacy_messages[0]["tool_calls"][0]["function"]["name"] == "grep_chunks"
    assert legacy_messages[-1] == {"role": "assistant", "content": "legacy answer"}
