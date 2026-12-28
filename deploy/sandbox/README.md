# AIO sandbox-manager

`sandbox-manager` is a first-class Artoo component and an independent service.
It is included in the `app` Compose profile, `make dev`, the application image
package, and the offline deployment scripts.

## Development

```bash
make infra
make dev
```

`make dev` starts `sandbox-manager` on `http://localhost:8100`. Set
`SANDBOX_ENABLED=true` in `backend/.env` to register `bash` and
`present_files`; `SANDBOX_MANAGER_URL` should then point at
`http://127.0.0.1:8100`.

`make dev` also builds the thin `artoo-aio:latest` image from the official AIO
base (`AIO_BASE_IMAGE`) and preinstalls pinned `python-docx`. The first Agent
request warms the owner's AIO container asynchronously, so the first `bash`
normally does not pay the full container startup cost.

## Compose / production

The `sandbox-manager` Compose service is the only Artoo service that mounts
`/var/run/docker.sock`. It uses `/var/lib/artoo/sandboxes` for persistent
workspaces and launches one thin `artoo-aio` container (derived from the
official AIO image) per active owner.

Backend configuration:

```env
SANDBOX_ENABLED=true
SANDBOX_MANAGER_URL=http://sandbox-manager:8100
```

Build/deployment configuration:

```env
AIO_BASE_IMAGE=enterprise-public-cn-beijing.cr.volces.com/vefaas-public/all-in-one-sandbox@sha256:...
SANDBOX_IMAGE=artoo-aio@sha256:...
```

The base must remain the official AIO image; `artoo-aio` is the thin derived
runtime image with `python-docx` preinstalled. Pin both in production. Do not
publish port 8100 to the public network, do not mount the Docker socket into
backend, and keep `/var/lib/artoo/sandboxes` on durable storage.
