from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.agent.tools.base import ToolContext
from app.agent.tools.sandbox_bash import SandboxBashTool
from app.agent.tools.present_files import PresentFilesTool


class FakeSandboxClient:
    def __init__(self):
        self.calls = []
        self.uploads = []

    async def exec(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs.get("on_output"):
            await kwargs["on_output"]("stdout", "done\n")
        return {"exit_code": 0, "stdout": "done\n", "stderr": "", "duration_ms": 12}

    async def read_artifact(self, **kwargs):
        return "report bytes"


class FakeArtifactService:
    def __init__(self):
        self.published = []

    async def publish_bytes(self, *, tenant_id, owner_id, session_id, name, data, kind=None):
        self.published.append((tenant_id, owner_id, session_id, name, data))
        return {"artifact_id": "art_1", "version": 1, "name": name, "size": len(data)}


@pytest.mark.asyncio
async def test_sandbox_bash_requires_session_and_uses_context_identity():
    client = FakeSandboxClient()
    tool = SandboxBashTool(client)
    ctx = ToolContext(tenant_id="t1", subject_id="u1", session_id="s1")

    result = await tool.execute({"command": "pwd"}, ctx=ctx)

    assert result.success
    assert client.calls[0]["tenant_id"] == "t1"
    assert client.calls[0]["owner_id"] == "u1"
    assert client.calls[0]["session_id"] == "s1"
    assert "done" in result.output


@pytest.mark.asyncio
async def test_sandbox_bash_rejects_missing_identity():
    result = await SandboxBashTool(FakeSandboxClient()).execute({"command": "pwd"}, ctx=ToolContext())
    assert not result.success
    assert "identity" in result.error.lower()


@pytest.mark.asyncio
async def test_present_files_publishes_only_current_session_outputs(tmp_path):
    client = FakeSandboxClient()
    artifacts = FakeArtifactService()
    tool = PresentFilesTool(client, artifacts)
    ctx = ToolContext(tenant_id="t1", subject_id="u1", session_id="s1")

    result = await tool.execute({"paths": ["outputs/report.docx"]}, ctx=ctx)

    assert result.success
    assert artifacts.published[0][2] == "s1"
    assert result.structured_content["data"]["artifact_id"] == "art_1"


@pytest.mark.asyncio
async def test_present_files_rejects_other_session_prefix():
    result = await PresentFilesTool(FakeSandboxClient(), FakeArtifactService()).execute(
        {"paths": ["../s2/outputs/report.docx"]},
        ctx=ToolContext(tenant_id="t1", subject_id="u1", session_id="s1"),
    )
    assert not result.success
    assert "outputs" in result.error


@pytest.mark.asyncio
async def test_present_files_returns_every_published_artifact():
    artifacts = FakeArtifactService()
    tool = PresentFilesTool(FakeSandboxClient(), artifacts)
    ctx = ToolContext(tenant_id="t1", subject_id="u1", session_id="s1")

    result = await tool.execute(
        {"paths": ["outputs/judgment.docx", "outputs/notice.pdf"]},
        ctx=ctx,
    )

    assert result.success
    assert len(artifacts.published) == 2
    published = result.structured_content["data"]["artifacts"]
    assert [item["name"] for item in published] == ["judgment.docx", "notice.pdf"]


@pytest.mark.asyncio
async def test_sandbox_bash_reports_streaming_events_to_progress():
    class StreamClient(FakeSandboxClient):
        async def exec(self, **kwargs):
            if kwargs.get("on_output"):
                await kwargs["on_output"]("stdout", "hello\n")
            return {"exit_code": 0, "stdout": "ok", "stderr": "", "events": [{"stream": "stdout", "chunk": "hello\n"}]}

    seen = []
    async def progress(event):
        seen.append(event)

    result = await SandboxBashTool(StreamClient()).execute(
        {"command": "echo hello"}, ctx=ToolContext(tenant_id="t1", subject_id="u1", session_id="s1", progress=progress)
    )
    assert result.success
    assert any(event["phase"] == "output" for event in seen)
