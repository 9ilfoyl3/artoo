# Agent Note: Dynamic backend resolution in frontend nginx

Status: implemented

## Problem

On v1.0.1 deployments, recreating `backend` changed its Docker network IP. For
example, nginx kept proxying to `10.18.4.8:8000` while `arag-backend` had
`10.18.4.6`. Because `frontend/nginx.conf` used static
`proxy_pass http://backend:8000/...`, open-source nginx resolved the Compose
service name only when it started and kept the old address. Login requests
returned 502 until the frontend container was restarted, even though the backend
itself was healthy.

## Decision

`frontend/nginx.conf` declares Docker's embedded DNS resolver (`127.0.0.11`)
with `valid=10s ipv6=off`, stores `backend:8000` in `$backend_upstream`, and uses
`proxy_pass http://$backend_upstream` for both `/api/` and `/v1/`. A
variable-backed `proxy_pass` re-resolves after the resolver cache expires instead
of pinning the backend container IP for the lifetime of nginx. Omitting a URI in
`proxy_pass` preserves the original request URI, so `/api/`, `/v1/`, WebSocket
upgrade headers, and SSE proxy behavior remain unchanged.

For deployments still running an older frontend image, the immediate recovery is
`docker restart arag-frontend` (or `bash install.sh restart frontend`) after
verifying that `arag-backend` is healthy. The updated frontend image must be
shipped in the next deployment package so the nginx change is included.

## Alternatives considered

**Restart the frontend after every backend update.** Rejected as the only fix
because backend crashes, manual recreates, and partial updates can also change
the IP, and restarting the frontend adds another disruption.

**Pin the backend to a static IP in Compose.** Rejected because container IPs
are ephemeral and a fixed address can collide across networks or hosts, making
the deployment topology brittle.

**Use the `resolve` parameter in an nginx `upstream` block.** Rejected because
dynamic upstream resolution is an NGINX Plus feature, while the shipped image
uses `nginx:alpine`.

**Keep static `proxy_pass` and rely on health checks.** Rejected because nginx
never refreshes the address after startup, so a backend recreate remains broken
regardless of backend health.

## Consequences

A backend container can be recreated without restarting the frontend. Nginx may
continue using the old IP for at most `10s` after the Docker DNS record changes,
so a short 502 window is still possible during an update. The configuration
relies on Docker's embedded DNS address `127.0.0.11` and is intended for the
Compose deployment; running the frontend image outside Docker would require a
reachable resolver.

## Testing

`docker run --rm -v "$PWD/frontend/nginx.conf:/etc/nginx/conf.d/default.conf:ro" nginx:alpine nginx -t`
validates the configuration. A temporary two-container network test recreated a
`backend`-aliased container from `172.31.240.10` to `172.31.240.11` without
restarting the frontend; after the `10s` resolver cache expired, `/api/probe` and
`/v1/probe` reached the new container and preserved their original request paths.
