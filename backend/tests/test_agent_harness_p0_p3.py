"""Regression coverage for deterministic Agent harness P0-P3 policies."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

from app.agent.config import AgentConfig
from app.agent.engine import AgentEngine
from app.agent.events import EventBus, EventType
from app.agent.harness import (
    RepeatToolTracker,
    canonical_tool_signature,
    dedupe_queries,
)
from app.agent.memory.compress import prune_context
from app.agent.memory.consolidator import MemoryConsolidator
from app.agent.memory.message_roles import normalize_system_messages
from app.agent.memory.token_estimator import TokenEstimator
from app.agent.prompts.progressive_rag import (
    build_system_prompt_sections,
    render_system_prompt,
)
from app.agent.tools.base import BaseTool, ToolResult
from app.agent.tools.knowledge_search import KnowledgeSearchTool, SearchTarget
from app.agent.tools.registry import ToolRegistry
from app.agent.state import AgentState
from app.models.provider import LLMToolCall, StreamChunk
from app.retrieval.base import RetrievalResult
from app.retrieval.cache import RetrievalCache


class _EchoTool(BaseTool):
    @property
    def name(self) -> str:
        return "echo"

    @property
    def description(self) -> str:
        return "echo"

    @property
    def parameters(self) -> dict:
        return {"type": "object", "properties": {}}

    async def execute(self, args: dict) -> ToolResult:
        return ToolResult(success=True, output="observed")


class _RepeatAwareLLM:
    def __init__(self, repeat_limit: int = 3):
        self.calls = 0
        self.repeat_limit = repeat_limit

    async def stream_with_tools(self, messages, tools, **kwargs):
        self.calls += 1
        has_reminder = any(
            isinstance(message.get("content"), str)
            and (
                "repeating the exact same tool call" in message["content"]
                or "Repeated tool call detected" in message["content"]
            )
            for message in messages
        )
        if has_reminder:
            yield StreamChunk(content="finished", finish_reason="stop")
            return
        yield StreamChunk(
            tool_calls=[LLMToolCall(f"call-{self.calls}", "echo", "{}")],
            finish_reason="tool_calls",
        )


class _FakeRetriever:
    def __init__(self, results: list[RetrievalResult] | None = None):
        self.calls = 0
        self.results = results or []

    async def search_with_degraded(self, query, kb_id, top_k=10, expr=None, tenant_id=None):
        self.calls += 1
        return list(self.results), False


class _RecordingLLM:
    def __init__(self):
        self.kwargs: dict = {}

    async def stream_with_tools(self, messages, tools, **kwargs):
        self.kwargs = kwargs
        yield StreamChunk(content="final", finish_reason="stop")


class _RecordingMessagesLLM:
    def __init__(self):
        self.messages_by_call: list[list[dict]] = []

    async def stream_with_tools(self, messages, tools, **kwargs):
        self.messages_by_call.append([dict(message) for message in messages])
        yield StreamChunk(content="final", finish_reason="stop")


class _ScriptedLLM:
    def __init__(self, responses: list[list[StreamChunk]]):
        self.responses = responses
        self.calls = 0
        self.messages_by_call: list[list[dict]] = []

    async def stream_with_tools(self, messages, tools, **kwargs):
        self.messages_by_call.append([dict(message) for message in messages])
        chunks = self.responses[self.calls]
        self.calls += 1
        for chunk in chunks:
            yield chunk


class _SlowStreamingLLM:
    def __init__(self, delay: float):
        self.delay = delay
        self.calls = 0

    async def stream_with_tools(self, messages, tools, **kwargs):
        self.calls += 1
        yield StreamChunk(reasoning="thinking", response_type="thinking")
        await asyncio.sleep(self.delay)
        yield StreamChunk(content="answer", finish_reason="stop")


class _SummaryLLM:
    async def generate(self, messages, **kwargs) -> str:
        return "earlier conversation summary"


class _MessageLengthEstimator:
    @staticmethod
    def estimate_message(message: dict) -> int:
        return max(1, len(str(message.get("content") or "")) // 2)


class _MemoryCache:
    def __init__(self):
        self.values: dict[tuple, list[RetrievalResult]] = {}

    @staticmethod
    def _key(kb_id, query, mode, *, scope="", top_k=None, tenant_id=None, config_version=""):
        return kb_id, query, mode, scope, top_k, tenant_id, config_version

    async def get(self, kb_id, query, mode, **kwargs):
        return self.values.get(self._key(kb_id, query, mode, **kwargs))

    async def set(self, kb_id, query, mode, results, **kwargs):
        self.values[self._key(kb_id, query, mode, **kwargs)] = list(results)


def test_query_normalization_and_deduplication() -> None:
    assert dedupe_queries(["  Foo   Bar ", "foo bar", "baz", "", "qux"], limit=3) == [
        "Foo Bar",
        "baz",
        "qux",
    ]
    assert canonical_tool_signature(
        "search_knowledge",
        {"query": "CLAUSE 566", "mode": "hybrid", "limit": 5},
    ) == canonical_tool_signature(
        "search_knowledge",
        {"query": "clause 566", "mode": "hybrid", "limit": 5},
    )


def test_agent_system_prompt_can_exclude_volatile_clock() -> None:
    prompt = render_system_prompt(AgentConfig(), include_clock=False)

    assert "Current date:" not in prompt
    assert "Current time:" not in prompt


def test_system_prompt_remains_domain_neutral() -> None:
    prompt = render_system_prompt(
        AgentConfig(),
        available_tools=["search_knowledge", "bash", "present_files"],
        include_clock=False,
    )

    assert "draft" not in prompt.lower()
    assert "判决" not in prompt
    assert "legal" not in prompt.lower()


def test_system_prompt_sections_follow_pi_modular_layout() -> None:
    sections = build_system_prompt_sections(
        AgentConfig(),
        kb_names=["合同库"],
        available_tools=[
            "search_knowledge",
            "read_attachment",
            "bash",
            "view_image",
            "present_files",
            "read_skill",
        ],
        skills=[("contract-review", "Review contract clauses")],
        include_clock=False,
        supports_image_input=True,
    )

    assert set(sections) >= {
        "preamble",
        "rules",
        "evidence",
        "execution",
        "sandbox_guidance",
        "knowledge_bases",
        "tools",
        "skills",
        "web_search",
    }
    assert sections["preamble"].startswith("You are Artoo")
    assert "read_attachment" in sections["evidence"]
    assert "search_knowledge" in sections["evidence"]
    assert "execution" not in sections["preamble"]
    assert "`bash`" in sections["sandbox_guidance"]
    assert "`present_files`" in sections["sandbox_guidance"]
    assert "never create a delivery directory named `./outputs`" in sections["sandbox_guidance"]
    assert "Write final deliverables to the sibling directory `../outputs/`" in sections["sandbox_guidance"]
    assert "pass `outputs/report.docx`" in sections["sandbox_guidance"]
    assert "editable DOCX" in sections["sandbox_guidance"]
    assert "python-docx" in sections["sandbox_guidance"]
    assert "generating or modifying any file or artifact" in sections["sandbox_guidance"]
    assert "real execution environment" in sections["sandbox_guidance"]
    assert "native application's preview or model/API" in sections["sandbox_guidance"]
    assert "do not add an export or conversion step" in sections["sandbox_guidance"]
    assert "screenshot" in sections["sandbox_guidance"]
    assert "`view_image`" in sections["sandbox_guidance"]
    assert "configured to inspect images" in sections["sandbox_guidance"]
    assert "Do not publish a result whose verification" in sections["sandbox_guidance"]

    prompt = render_system_prompt(
        AgentConfig(),
        available_tools=[
            "search_knowledge",
            "read_attachment",
            "bash",
            "view_image",
            "present_files",
            "read_skill",
        ],
        include_clock=False,
        supports_image_input=True,
    )
    assert "<rules>" in prompt
    assert "<evidence>" in prompt
    assert "<execution>" in prompt
    assert "<sandbox_guidance>" in prompt
    assert prompt.index("<evidence>") < prompt.index("<execution>")


def test_system_prompt_does_not_advertise_unregistered_tools() -> None:
    sections = build_system_prompt_sections(
        AgentConfig(),
        available_tools=["search_knowledge"],
        include_clock=False,
    )

    assert "read_attachment" not in sections["evidence"]
    assert "sandbox_guidance" not in sections
    assert "skills" not in sections
    assert "bash" not in sections["evidence"]
    assert "search_knowledge" in sections["evidence"]


def test_system_prompt_explicitly_disables_visual_claims_for_non_vision_model() -> None:
    sections = build_system_prompt_sections(
        AgentConfig(),
        available_tools=["bash", "view_image", "present_files"],
        include_clock=False,
        supports_image_input=False,
    )

    assert "does not enable image input" in sections["sandbox_guidance"]
    assert "Do not claim visual inspection" in sections["sandbox_guidance"]
    assert "configured to inspect images" not in sections["sandbox_guidance"]


def test_reasoning_effort_is_only_sent_when_configured() -> None:
    llm = _RecordingLLM()
    engine = AgentEngine(
        AgentConfig(
            system_prompt="stable",
            reasoning_effort="low",
        ),
        llm,
        ToolRegistry(),
        EventBus(),
    )

    asyncio.run(engine.execute("session", "question"))

    assert llm.kwargs["reasoning_effort"] == "low"


def test_repeat_tool_tracker_reminds_at_thresholds() -> None:
    tracker = RepeatToolTracker()

    assert tracker.observe("echo", {"value": 1}) is None
    assert tracker.observe("echo", {"value": 1}) is None
    assert "repeating the exact same tool call" in (
        tracker.observe("echo", {"value": 1}) or ""
    )
    tracker.observe("echo", {"value": 2})
    assert tracker.observe("echo", {"value": 2}) is None


def test_engine_repeat_reminder_breaks_exact_loop() -> None:
    llm = _RepeatAwareLLM()
    registry = ToolRegistry()
    registry.register(_EchoTool())
    engine = AgentEngine(
        AgentConfig(
            system_prompt="stable",
            max_iterations=6,
            repeat_tool_reminder_enabled=True,
        ),
        llm,
        registry,
        EventBus(),
    )

    state = asyncio.run(engine.execute("session", "question"))

    assert state.final_answer == "finished"
    assert llm.calls == 4


def test_length_plain_text_continues_once_and_keeps_prefix() -> None:
    llm = _ScriptedLLM([
        [StreamChunk(content="第一段", finish_reason="length")],
        [StreamChunk(content="第二段", finish_reason="stop")],
    ])
    bus = EventBus()
    events: list = []

    async def collect(event):
        events.append(event)

    bus.on(None, collect)
    engine = AgentEngine(
        AgentConfig(system_prompt="stable", max_iterations=3),
        llm,
        ToolRegistry(),
        bus,
    )

    state = asyncio.run(engine.execute("session", "继续写"))

    assert state.final_answer == "第一段第二段"
    assert state.degraded is False
    assert llm.calls == 2
    assert llm.messages_by_call[1][-2] == {
        "role": "assistant",
        "content": "第一段",
    }
    assert "cut off by the output limit" in llm.messages_by_call[1][-1]["content"]
    assert not any(event.type == EventType.ERROR for event in events)
    assert [
        event.data["finish_reason"]
        for event in events
        if event.type == EventType.TURN_END
    ] == ["stop"]


def test_length_ending_after_one_continuation_is_explicitly_degraded() -> None:
    llm = _ScriptedLLM([
        [StreamChunk(content="第一段", finish_reason="length")],
        [StreamChunk(content="第二段", finish_reason="length")],
    ])
    bus = EventBus()
    events: list = []

    async def collect(event):
        events.append(event)

    bus.on(None, collect)
    engine = AgentEngine(
        AgentConfig(system_prompt="stable", max_iterations=3),
        llm,
        ToolRegistry(),
        bus,
    )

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


def test_length_empty_response_fails_without_nudging() -> None:
    llm = _ScriptedLLM([
        [StreamChunk(content="", finish_reason="length")],
    ])
    bus = EventBus()
    events: list = []

    async def collect(event):
        events.append(event)

    bus.on(None, collect)
    engine = AgentEngine(
        AgentConfig(system_prompt="stable", max_iterations=3),
        llm,
        ToolRegistry(),
        bus,
    )

    state = asyncio.run(engine.execute("session", "回答"))

    assert llm.calls == 1
    assert state.degraded is True
    assert "输出达到上限" in state.final_answer
    assert any(
        event.type == EventType.ERROR
        and event.data["code"] == "LLM_OUTPUT_LIMIT"
        for event in events
    )


def test_length_tool_call_is_rejected_without_execution() -> None:
    class _FailIfCalledTool(_EchoTool):
        async def execute(self, args: dict) -> ToolResult:
            raise AssertionError("truncated tool call must not execute")

    llm = _ScriptedLLM([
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
    events: list = []

    async def collect(event):
        events.append(event)

    bus.on(None, collect)
    engine = AgentEngine(
        AgentConfig(system_prompt="stable", max_iterations=3),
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


def test_length_on_last_iteration_terminates_without_overflowing_loop() -> None:
    llm = _ScriptedLLM([
        [StreamChunk(content="被截断", finish_reason="length")],
    ])
    bus = EventBus()
    events: list = []

    async def collect(event):
        events.append(event)

    bus.on(None, collect)
    engine = AgentEngine(
        AgentConfig(system_prompt="stable", max_iterations=1),
        llm,
        ToolRegistry(),
        bus,
    )

    state = asyncio.run(engine.execute("session", "回答"))

    assert llm.calls == 1
    assert state.final_answer == "被截断"
    assert state.degraded is True
    assert [
        event.data["finish_reason"]
        for event in events
        if event.type == EventType.TURN_END
    ] == ["length"]


def test_context_pruning_only_touches_history_tool_results() -> None:
    huge = "x" * 20_000
    messages = [
        {"role": "system", "content": "system"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "call-1", "function": {"name": "echo", "arguments": "{}"}}],
        },
        {"role": "tool", "tool_call_id": "call-1", "content": huge},
        {"role": "user", "content": "current query"},
    ]
    estimator = TokenEstimator()

    pruned, count = prune_context(
        messages,
        100,
        current_tokens=estimator.estimate_messages(messages),
        tail_start_index=3,
    )

    assert count == 1
    assert "[... tool result middle pruned ...]" in pruned[2]["content"]
    assert pruned[3]["content"] == "current query"


def test_agent_search_cache_avoids_repeated_retrieval() -> None:
    result = RetrievalResult(
        chunk_id="chunk-1",
        content="cached content",
        score=0.9,
        doc_id="doc-1",
    )
    retriever = _FakeRetriever([result])
    cache = _MemoryCache()
    tool = KnowledgeSearchTool(
        retriever,
        state=None,
        search_targets=[SearchTarget(kb_id="kb-1")],
        cache=cache,
    )

    first = asyncio.run(tool._search_with_cache(SearchTarget("kb-1"), "query", 5))
    second = asyncio.run(tool._search_with_cache(SearchTarget("kb-1"), "query", 5))

    assert retriever.calls == 1
    assert first[2] is False
    assert second[2] is True
    assert second[0][0].chunk_id == "chunk-1"


def test_knowledge_search_deduplicates_and_suggests_one_rewrite() -> None:
    result = RetrievalResult(
        chunk_id="chunk-1",
        content="content",
        score=0.9,
        doc_id="doc-1",
    )
    retriever = _FakeRetriever([result])
    state = AgentState()
    tool = KnowledgeSearchTool(
        retriever,
        state=state,
        search_targets=[SearchTarget("kb-1")],
    )

    with patch(
        "app.agent.tools.knowledge_search.build_tool_files",
        new=AsyncMock(return_value=[]),
    ):
        first = asyncio.run(tool.execute({"queries": ["alpha", " alpha ", "beta"]}))
        second = asyncio.run(tool.execute({"queries": ["alpha"]}))

    assert retriever.calls == 3
    assert first.data is not None and first.data["new_count"] == 1
    assert second.data is not None
    assert second.data["new_count"] == 0
    assert second.data["suggest_rewrite"] is True


def test_retrieval_cache_key_includes_scope_and_top_k() -> None:
    first = RetrievalCache._build_key("kb", "query", "agent", scope="session-a", top_k=5)
    second = RetrievalCache._build_key("kb", "query", "agent", scope="session-b", top_k=5)
    third = RetrievalCache._build_key("kb", "query", "agent", scope="session-a", top_k=10)

    assert len({first, second, third}) == 3


def test_session_scoped_retrieval_is_not_cached() -> None:
    result = RetrievalResult(
        chunk_id="chunk-1",
        content="session content",
        score=0.9,
        doc_id="doc-1",
    )
    retriever = _FakeRetriever([result])
    tool = KnowledgeSearchTool(
        retriever,
        search_targets=[SearchTarget("session-kb", 'session_id == "s-1"')],
        cache=_MemoryCache(),
    )
    target = SearchTarget("session-kb", 'session_id == "s-1"')

    asyncio.run(tool._search_with_cache(target, "query", 5))
    second = asyncio.run(tool._search_with_cache(target, "query", 5))

    assert retriever.calls == 2
    assert second[2] is False


def test_consolidation_keeps_summary_in_leading_system_message() -> None:
    consolidator = MemoryConsolidator(
        llm_provider=_SummaryLLM(),
        estimator=_MessageLengthEstimator(),
        max_context_tokens=100,
    )
    messages = [
        {"role": "system", "content": "base system"},
        {"role": "user", "content": "old question"},
        {"role": "assistant", "content": "old answer"},
        {"role": "user", "content": "current question"},
    ]

    consolidated = asyncio.run(consolidator.consolidate(messages))

    assert [message["role"] for message in consolidated].count("system") == 1
    assert consolidated[0]["role"] == "system"
    assert consolidated[0]["content"].startswith("base system\n\n[Memory Summary")
    assert "earlier conversation summary" in consolidated[0]["content"]
    assert consolidated[-1] == messages[-1]


def test_system_message_normalization_repairs_legacy_checkpoint_history() -> None:
    messages = [
        {"role": "system", "content": "base system"},
        {"role": "system", "content": "[Memory Summary]\nold summary"},
        {"role": "user", "content": "old question"},
        {"role": "assistant", "content": "old answer"},
    ]

    normalized = normalize_system_messages(messages)

    assert normalized == [
        {
            "role": "system",
            "content": "base system\n\n[Memory Summary]\nold summary",
        },
        {"role": "user", "content": "old question"},
        {"role": "assistant", "content": "old answer"},
    ]
    assert messages[0]["content"] == "base system"


def test_engine_repairs_duplicate_system_history_before_provider_call() -> None:
    llm = _RecordingMessagesLLM()
    engine = AgentEngine(
        AgentConfig(system_prompt="test"),
        llm,
        ToolRegistry(),
        EventBus(),
    )
    history = [
        {"role": "system", "content": "legacy summary"},
        {"role": "user", "content": "old question"},
        {"role": "assistant", "content": "old answer"},
    ]

    asyncio.run(engine.execute("session", "new question", llm_context=history))

    sent = llm.messages_by_call[0]
    assert [message["role"] for message in sent].count("system") == 1
    assert sent[0]["role"] == "system"
    assert "test" in sent[0]["content"]
    assert "legacy summary" in sent[0]["content"]
