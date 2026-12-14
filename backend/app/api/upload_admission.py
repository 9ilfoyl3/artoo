"""Cross-process admission control for expensive upload requests."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

import redis.asyncio as aioredis
from fastapi import Depends, Request

from app.api.deps import require_authenticated, require_member
from app.api.errors import UploadAdmissionBusyError
from app.auth.identity import IdentityContext

logger = logging.getLogger(__name__)

_ROOT_KEY = "upload:admission:v1"
_GLOBAL_KEY = f"{_ROOT_KEY}:global"
UPLOAD_MEMBER_GUARD = require_member()
UPLOAD_AUTH_GUARD = require_authenticated()


def _tenant_key(tenant_id: str | None) -> str:
    return f"{_ROOT_KEY}:tenant:{tenant_id or '__anonymous__'}"


_ACQUIRE_SCRIPT = """
local now = tonumber(ARGV[1])
local expiry = tonumber(ARGV[2])
local ttl_ms = tonumber(ARGV[3])
local token = ARGV[4]
local max_global = tonumber(ARGV[5])
local max_tenant = tonumber(ARGV[6])

redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, now)
redis.call('ZREMRANGEBYSCORE', KEYS[2], 0, now)
if redis.call('ZCARD', KEYS[1]) >= max_global then
  return 0
end
if redis.call('ZCARD', KEYS[2]) >= max_tenant then
  return 0
end
redis.call('ZADD', KEYS[1], expiry, token)
redis.call('PEXPIRE', KEYS[1], ttl_ms)
redis.call('ZADD', KEYS[2], expiry, token)
redis.call('PEXPIRE', KEYS[2], ttl_ms)
return 1
"""

_RELEASE_SCRIPT = """
redis.call('ZREM', KEYS[1], ARGV[1])
redis.call('ZREM', KEYS[2], ARGV[1])
return 1
"""


class UploadAdmissionGate:
    """Bound concurrent uploads globally and per tenant.

    Redis leases provide a cross-process limit. When Redis is unavailable the
    gate falls back to process-local semaphores so uploads remain bounded within
    each API process instead of becoming unbounded.
    """

    def __init__(
        self,
        redis_client: aioredis.Redis | None,
        *,
        max_global: int,
        max_tenant: int,
        wait_seconds: float,
        lease_ttl_seconds: float,
    ) -> None:
        self._redis = redis_client
        self.max_global = max(0, int(max_global))
        self.max_tenant = max(0, int(max_tenant))
        self.wait_seconds = max(0.1, float(wait_seconds))
        self.lease_ttl_seconds = max(1.0, float(lease_ttl_seconds))
        self._local_global = asyncio.Semaphore(max(1, self.max_global))
        self._local_tenants: dict[str, asyncio.Semaphore] = {}

    @classmethod
    async def create(
        cls,
        redis_url: str,
        *,
        max_global: int,
        max_tenant: int,
        wait_seconds: float,
        lease_ttl_seconds: float,
    ) -> "UploadAdmissionGate":
        client: aioredis.Redis | None = None
        if max_global > 0 and max_tenant > 0 and redis_url:
            try:
                client = aioredis.from_url(
                    redis_url,
                    decode_responses=False,
                    socket_connect_timeout=5,
                    socket_timeout=10,
                )
                await client.ping()
            except Exception as exc:  # noqa: BLE001 - local fallback is intentional
                logger.warning(
                    "Upload admission Redis unavailable; using process-local gate: %s",
                    exc,
                )
                if client is not None:
                    try:
                        await client.aclose()
                    except Exception:
                        pass
                client = None
        return cls(
            client,
            max_global=max_global,
            max_tenant=max_tenant,
            wait_seconds=wait_seconds,
            lease_ttl_seconds=lease_ttl_seconds,
        )

    def _local_tenant(self, tenant_id: str | None) -> asyncio.Semaphore:
        key = tenant_id or "__anonymous__"
        semaphore = self._local_tenants.get(key)
        if semaphore is None:
            semaphore = asyncio.Semaphore(max(1, self.max_tenant))
            self._local_tenants[key] = semaphore
        return semaphore

    async def acquire(self, tenant_id: str | None) -> str:
        """Wait for an upload slot or raise the client-safe busy error."""
        if self.max_global <= 0 or self.max_tenant <= 0:
            return ""

        deadline = time.monotonic() + self.wait_seconds
        token = uuid.uuid4().hex
        while True:
            if self._redis is not None:
                try:
                    now_ms = int(time.time() * 1000)
                    acquired = await self._redis.eval(
                        _ACQUIRE_SCRIPT,
                        2,
                        _GLOBAL_KEY,
                        _tenant_key(tenant_id),
                        now_ms,
                        now_ms + int(self.lease_ttl_seconds * 1000),
                        int(self.lease_ttl_seconds * 1000),
                        token,
                        self.max_global,
                        self.max_tenant,
                    )
                    if acquired:
                        return token
                except Exception as exc:  # noqa: BLE001 - degrade to local gate
                    logger.warning(
                        "Upload admission Redis failed; switching to local gate: %s",
                        exc,
                    )
                    self._redis = None
            else:
                acquired = await self._acquire_local(tenant_id, token, deadline)
                if acquired == token:
                    return token

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise UploadAdmissionBusyError()
            await asyncio.sleep(min(0.05, remaining))

    async def _acquire_local(
        self, tenant_id: str | None, token: str, deadline: float
    ) -> str | None:
        try:
            await asyncio.wait_for(
                self._local_global.acquire(),
                timeout=max(0.0, deadline - time.monotonic()),
            )
        except asyncio.TimeoutError:
            return None
        try:
            await asyncio.wait_for(
                self._local_tenant(tenant_id).acquire(),
                timeout=max(0.0, deadline - time.monotonic()),
            )
        except asyncio.TimeoutError:
            self._local_global.release()
            return None
        return token

    async def release(self, tenant_id: str | None, token: str) -> None:
        if not token:
            return
        if self._redis is not None:
            try:
                await self._redis.eval(
                    _RELEASE_SCRIPT,
                    2,
                    _GLOBAL_KEY,
                    _tenant_key(tenant_id),
                    token,
                )
                return
            except Exception as exc:  # noqa: BLE001 - lease TTL is the fallback
                logger.warning("Upload admission release failed: %s", exc)
                return
        self._local_global.release()
        self._local_tenant(tenant_id).release()

    @asynccontextmanager
    async def hold(self, tenant_id: str | None) -> AsyncIterator[None]:
        token = await self.acquire(tenant_id)
        try:
            yield
        finally:
            await self.release(tenant_id, token)

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()


@asynccontextmanager
async def _hold_upload_slot(
    request: Request,
    identity: IdentityContext,
) -> AsyncIterator[None]:
    gate = getattr(request.app.state, "upload_admission_gate", None)
    if gate is None:
        yield
        return
    async with gate.hold(identity.tenant_id):
        yield


async def upload_member_admission_slot(
    request: Request,
    identity: IdentityContext = Depends(UPLOAD_MEMBER_GUARD),
) -> AsyncIterator[None]:
    async with _hold_upload_slot(request, identity):
        yield


async def upload_authenticated_admission_slot(
    request: Request,
    identity: IdentityContext = Depends(UPLOAD_AUTH_GUARD),
) -> AsyncIterator[None]:
    async with _hold_upload_slot(request, identity):
        yield
