"""Artifact listing and authorized download endpoints."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select

from app.api.deps import require_authenticated
from app.auth.identity import IdentityContext
from app.artifacts.service import ArtifactService
from app.schema.db import Artifact, ArtifactVersion
from app.storage.database import async_session
from app.storage.object_store import get_object_store

router = APIRouter(prefix="/api", tags=["Artifacts"])


@router.get("/sessions/{session_id}/artifacts")
async def list_artifacts(session_id: str, identity: IdentityContext = Depends(require_authenticated())):
    return await ArtifactService().list_for_session(identity.tenant_id or "", identity.acting_subject_id or "", session_id)


@router.get("/artifacts/{artifact_id}/versions/{version}/download")
async def download_artifact(artifact_id: str, version: int, identity: IdentityContext = Depends(require_authenticated())):
    async with async_session() as db:
        artifact = await db.get(Artifact, artifact_id)
        if artifact is None or artifact.owner_user_id != identity.acting_subject_id or artifact.tenant_id != identity.tenant_id:
            raise HTTPException(status_code=404, detail="artifact not found")
        ver = (await db.execute(select(ArtifactVersion).where(ArtifactVersion.artifact_id == artifact_id, ArtifactVersion.version == version))).scalar_one_or_none()
        if ver is None:
            raise HTTPException(status_code=404, detail="artifact version not found")
    store = get_object_store()
    if store is None:
        raise HTTPException(status_code=503, detail="object store unavailable")
    data = await store.get_bytes(ver.object_key)
    disposition = f"attachment; filename*=UTF-8''{quote(artifact.name)}"
    return Response(
        content=data,
        media_type=ver.mime_type,
        headers={"Content-Disposition": disposition},
    )
