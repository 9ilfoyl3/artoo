from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.api import artifacts


class _FakeSession:
    def __init__(self, artifact, version):
        self.artifact = artifact
        self.version = version

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, model, key):
        return self.artifact if key == self.artifact.id else None

    async def execute(self, statement):
        return SimpleNamespace(scalar_one_or_none=lambda: self.version)


class _FakeStore:
    async def get_bytes(self, key):
        assert key == "artifacts/a1/v1/判决书.txt"
        return b"judgment"


@pytest.mark.asyncio
async def test_download_supports_chinese_filename(monkeypatch):
    artifact = SimpleNamespace(
        id="a1",
        owner_user_id="u1",
        tenant_id="t1",
        name="判决书.txt",
    )
    version = SimpleNamespace(
        object_key="artifacts/a1/v1/判决书.txt",
        mime_type="text/plain",
    )
    identity = SimpleNamespace(tenant_id="t1", acting_subject_id="u1")
    session = _FakeSession(artifact, version)
    monkeypatch.setattr(artifacts, "async_session", lambda: session)
    monkeypatch.setattr(artifacts, "get_object_store", lambda: _FakeStore())

    response = await artifacts.download_artifact("a1", 1, identity)

    assert response.status_code == 200
    assert response.body == b"judgment"
    assert "filename*=UTF-8''" in response.headers["content-disposition"]
    assert "%E5%88%A4%E5%86%B3%E4%B9%A6.txt" in response.headers["content-disposition"]


@pytest.mark.asyncio
async def test_list_for_session_includes_latest_version_metadata(monkeypatch):
    from app.artifacts import service as artifact_service

    artifact = SimpleNamespace(
        id="a1",
        session_id="s1",
        name="report.docx",
        kind="docx",
    )
    versions = [
        SimpleNamespace(artifact_id="a1", version=2, size=2048, mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        SimpleNamespace(artifact_id="a1", version=1, size=1024, mime_type="application/octet-stream"),
    ]

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return SimpleNamespace(all=lambda: self._rows)

    class _Session:
        calls = 0

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def execute(self, statement):
            _Session.calls += 1
            return _Result([artifact] if _Session.calls == 1 else versions)

    monkeypatch.setattr(artifact_service, "async_session", lambda: _Session())

    listed = await artifact_service.ArtifactService().list_for_session("t1", "u1", "s1")

    assert listed == [
        {
            "id": "a1",
            "session_id": "s1",
            "name": "report.docx",
            "kind": "docx",
            "version": 2,
            "size": 2048,
            "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }
    ]
