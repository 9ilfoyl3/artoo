"""Artifact publication and retrieval over the existing object store."""

from __future__ import annotations

import hashlib
import mimetypes
import uuid
from pathlib import Path

from sqlalchemy import select

from app.schema.db import Artifact, ArtifactVersion
from app.storage.database import async_session
from app.storage.object_store import get_object_store


class ArtifactService:
    def __init__(self, object_store=None) -> None:
        self._object_store = object_store

    async def _store(self):
        return self._object_store if self._object_store is not None else get_object_store()

    @staticmethod
    def object_key(artifact_id: str, version: int, name: str) -> str:
        return f"artifacts/{artifact_id}/v{version}/{name}"

    async def publish_bytes(self, *, tenant_id: str, owner_id: str, session_id: str, name: str, data: bytes, kind: str | None = None, source_path: str | None = None) -> dict:
        if not data:
            raise ValueError("artifact is empty")
        digest = hashlib.sha256(data).hexdigest()
        mime_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        artifact_id = str(uuid.uuid4())
        version = 1
        key = self.object_key(artifact_id, version, name)
        store = await self._store()
        if store is not None:
            await store.put_bytes(key, data, mime_type)
        artifact_kind = (kind or Path(name).suffix.lstrip(".") or "file")[:50]
        try:
            async with async_session() as db:
                db.add(Artifact(id=artifact_id, tenant_id=tenant_id, owner_user_id=owner_id, session_id=session_id, name=name, kind=artifact_kind))
                db.add(ArtifactVersion(id=str(uuid.uuid4()), tenant_id=tenant_id, artifact_id=artifact_id, version=version, mime_type=mime_type, size=len(data), sha256=digest, object_key=key, source_path=source_path))
                await db.commit()
        except Exception:
            if store is not None:
                await store.remove(key)
            raise
        return {"artifact_id": artifact_id, "version": version, "name": name, "size": len(data), "mime_type": mime_type, "sha256": digest}

    async def list_for_session(self, tenant_id: str, owner_id: str, session_id: str) -> list[dict]:
        async with async_session() as db:
            rows = (await db.execute(select(Artifact).where(Artifact.tenant_id == tenant_id, Artifact.owner_user_id == owner_id, Artifact.session_id == session_id).order_by(Artifact.created_at))).scalars().all()
            if not rows:
                return []
            versions = (await db.execute(
                select(ArtifactVersion)
                .where(ArtifactVersion.artifact_id.in_([row.id for row in rows]))
                .order_by(ArtifactVersion.artifact_id, ArtifactVersion.version.desc())
            )).scalars().all()
            latest: dict[str, ArtifactVersion] = {}
            for version in versions:
                latest.setdefault(version.artifact_id, version)
            result = []
            for row in rows:
                version = latest.get(row.id)
                result.append({
                    "id": row.id,
                    "session_id": row.session_id,
                    "name": row.name,
                    "kind": row.kind,
                    "version": version.version if version else 1,
                    "size": version.size if version else None,
                    "mime_type": version.mime_type if version else None,
                })
            return result

async def bind_message_artifacts(message_id: str, tenant_id: str | None, steps: list[dict]) -> None:
    """Bind structured artifact_published tool results to an assistant message."""
    import uuid
    from app.schema.db import MessageArtifact

    artifact_ids: set[str] = set()
    for step in steps or []:
        if step.get("type") != "tool_result":
            continue
        structured = step.get("structured_content") or {}
        if structured.get("kind") != "artifact_published":
            continue
        data = structured.get("data") or {}
        records = data.get("artifacts") if isinstance(data, dict) else None
        if not isinstance(records, list):
            records = [data]
        for record in records:
            if isinstance(record, dict) and record.get("artifact_id"):
                artifact_ids.add(str(record["artifact_id"]))
    if not artifact_ids:
        return
    async with async_session() as db:
        for artifact_id in artifact_ids:
            ver = (await db.execute(select(ArtifactVersion).where(ArtifactVersion.artifact_id == artifact_id).order_by(ArtifactVersion.version.desc()))).scalars().first()
            if ver is None:
                continue
            db.add(MessageArtifact(id=str(uuid.uuid4()), message_id=message_id, artifact_id=artifact_id, artifact_version_id=ver.id))
        await db.commit()
