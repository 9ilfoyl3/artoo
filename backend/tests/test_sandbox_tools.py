from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.agent.tools.base import ToolContext
from app.agent.tools.sandbox_bash import SandboxBashTool
from app.agent.tools.present_files import PresentFilesTool
from app.agent.tools.view_image import ViewImageTool


class FakeSandboxClient:
    def __init__(self):
        self.calls = []
        self.uploads = []
        self.work_files = []

    async def exec(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs.get("on_output"):
            await kwargs["on_output"]("stdout", "done\n")
        return {"exit_code": 0, "stdout": "done\n", "stderr": "", "duration_ms": 12}

    async def write_work_file(self, **kwargs):
        self.work_files.append(kwargs)
        return kwargs["path"]

    async def read_artifact(self, **kwargs):
        return "report bytes"

    async def read_work_file(self, **kwargs):
        return b"\x89PNG\r\n\x1a\npayload"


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
async def test_present_files_explains_wrong_work_outputs_directory():
    class MissingOutputClient(FakeSandboxClient):
        async def read_artifact(self, **kwargs):
            raise FileNotFoundError(kwargs["path"])

    result = await PresentFilesTool(
        MissingOutputClient(),
        FakeArtifactService(),
    ).execute(
        {"paths": ["outputs/report.docx"]},
        ctx=ToolContext(tenant_id="t1", subject_id="u1", session_id="s1"),
    )

    assert not result.success
    assert "../outputs/report.docx" in result.error
    assert "./outputs inside work" in result.error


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


@pytest.mark.asyncio
async def test_sandbox_bash_saves_full_output_when_model_view_is_truncated():
    full_output = "head-" + ("x" * 20_000) + "-tail"

    class LargeOutputClient(FakeSandboxClient):
        async def exec(self, **kwargs):
            return {
                "exit_code": 0,
                "stdout": full_output,
                "stderr": "",
                "duration_ms": 12,
                "events": [{"stream": "stdout", "chunk": full_output}],
            }

    client = LargeOutputClient()
    result = await SandboxBashTool(client).execute(
        {"command": "emit-large-output"},
        ctx=ToolContext(tenant_id="t1", subject_id="u1", session_id="s1"),
    )

    assert result.success
    assert result.data["truncated"] is True
    assert result.data["full_output_path"].startswith(".artoo/logs/bash/")
    assert f"[Full output: {result.data['full_output_path']}]" in result.output
    assert client.work_files[0]["path"] == result.data["full_output_path"]
    assert client.work_files[0]["content"] == full_output


@pytest.mark.asyncio
async def test_sandbox_bash_preserves_command_result_when_full_output_cannot_be_saved():
    full_output = "x" * 20_000

    class FailingSpillClient(FakeSandboxClient):
        async def exec(self, **kwargs):
            return {"exit_code": 0, "stdout": full_output, "stderr": "", "duration_ms": 12}

        async def write_work_file(self, **kwargs):
            raise RuntimeError("workspace is read-only")

    result = await SandboxBashTool(FailingSpillClient()).execute(
        {"command": "emit-large-output"},
        ctx=ToolContext(tenant_id="t1", subject_id="u1", session_id="s1"),
    )

    assert result.success
    assert result.data["truncated"] is True
    assert "full_output_path" not in result.data
    assert result.data["full_output_error"] == "workspace is read-only"
    assert "Full output could not be saved: workspace is read-only" in result.output


@pytest.mark.asyncio
async def test_sandbox_bash_coalesces_live_output_progress():
    chunks = [f"{index:04d}" for index in range(100)]
    output = "".join(chunks)

    class NoisyClient(FakeSandboxClient):
        async def exec(self, **kwargs):
            for chunk in chunks:
                await kwargs["on_output"]("stdout", chunk)
            return {"exit_code": 0, "stdout": output, "stderr": "", "duration_ms": 12}

    progress = []

    async def record(event):
        progress.append(event)

    result = await SandboxBashTool(NoisyClient()).execute(
        {"command": "emit-noise"},
        ctx=ToolContext(
            tenant_id="t1",
            subject_id="u1",
            session_id="s1",
            progress=record,
        ),
    )

    output_events = [event for event in progress if event["phase"] == "output"]
    assert result.success
    assert 1 <= len(output_events) <= 2
    assert "".join(event["chunk"] for event in output_events) == output


@pytest.mark.asyncio
async def test_view_image_returns_real_image_content():
    result = await ViewImageTool(FakeSandboxClient()).execute(
        {"path": ".artoo/previews/page.png"},
        ctx=ToolContext(tenant_id="t1", subject_id="u1", session_id="s1"),
    )

    assert result.success
    assert result.images[0].mime_type == "image/png"
    assert result.images[0].data == b"\x89PNG\r\n\x1a\npayload"
    assert result.images[0].name == ".artoo/previews/page.png"


@pytest.mark.asyncio
async def test_view_image_rejects_non_image_bytes():
    class TextClient(FakeSandboxClient):
        async def read_work_file(self, **kwargs):
            return b"not an image"

    result = await ViewImageTool(TextClient()).execute(
        {"path": "notes.txt"},
        ctx=ToolContext(tenant_id="t1", subject_id="u1", session_id="s1"),
    )

    assert not result.success
    assert "unsupported image format" in result.error
