"""Upload admission gate regression coverage."""

from __future__ import annotations

import fakeredis.aioredis
import pytest

from app.api.errors import UploadAdmissionBusyError
from app.api.upload_admission import UploadAdmissionGate

pytestmark = pytest.mark.asyncio


def _gate(
    *,
    redis=None,
    max_global: int = 2,
    max_tenant: int = 1,
    wait_seconds: float = 0.05,
) -> UploadAdmissionGate:
    return UploadAdmissionGate(
        redis,
        max_global=max_global,
        max_tenant=max_tenant,
        wait_seconds=wait_seconds,
        lease_ttl_seconds=10,
    )


async def test_gate_enforces_global_limit_and_releases():
    gate = _gate(
        redis=fakeredis.aioredis.FakeRedis(decode_responses=False),
        max_global=1,
        max_tenant=1,
    )

    token = await gate.acquire("tenant-a")
    assert token
    with pytest.raises(UploadAdmissionBusyError):
        await gate.acquire("tenant-b")

    await gate.release("tenant-a", token)
    second = await gate.acquire("tenant-b")
    assert second
    await gate.release("tenant-b", second)


async def test_gate_enforces_per_tenant_limit():
    gate = _gate(
        redis=fakeredis.aioredis.FakeRedis(decode_responses=False),
        max_global=2,
        max_tenant=1,
    )

    tenant_a = await gate.acquire("tenant-a")
    with pytest.raises(UploadAdmissionBusyError):
        await gate.acquire("tenant-a")
    tenant_b = await gate.acquire("tenant-b")

    await gate.release("tenant-a", tenant_a)
    await gate.release("tenant-b", tenant_b)


async def test_gate_uses_bounded_local_fallback_without_redis():
    gate = _gate(redis=None, max_global=1, max_tenant=1)

    token = await gate.acquire("tenant-a")
    with pytest.raises(UploadAdmissionBusyError):
        await gate.acquire("tenant-b")

    await gate.release("tenant-a", token)
    second = await gate.acquire("tenant-b")
    await gate.release("tenant-b", second)
