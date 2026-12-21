# Agent Note: Dynamic backend resolution in frontend nginx

Status: implemented

## Problem

在 v1.0.1 部署中，重建 `backend` 会改变其 Docker 网络 IP。例如 nginx 持续向
`10.18.4.8:8000` 代理，而 `arag-backend` 已获得 `10.18.4.6`。由于
`frontend/nginx.conf` 使用静态 `proxy_pass http://backend:8000/...`，开源 nginx
只在启动时解析一次 Compose 服务名，之后一直保留旧地址。即使后端本身健康，登录请求
也会持续返回 502，直到重启前端容器。

## Decision

`frontend/nginx.conf` 声明 Docker 内嵌 DNS（`127.0.0.11`），配置
`valid=10s ipv6=off`，将 `backend:8000` 存入 `$backend_upstream`，并在 `/api/` 和
`/v1/` 中使用 `proxy_pass http://$backend_upstream`。通过变量配置的
`proxy_pass` 会在解析缓存过期后重新解析，而不是在整个 nginx 生命周期内固定后端容器
IP。`proxy_pass` 不附带 URI 时会保留原始请求 URI，因此 `/api/`、`/v1/`、WebSocket
升级头和 SSE 代理行为均保持不变。

对于仍运行旧前端镜像的现场，确认 `arag-backend` 健康后，立即恢复方式是执行
`docker restart arag-frontend`（或 `bash install.sh restart frontend`）。后续部署包
必须包含更新后的前端镜像，才能带上新的 nginx 配置。

## Alternatives considered

**每次更新后端后重启前端。** 否决作为唯一修复，因为后端崩溃、手动重建和部分更新同样
会改变 IP，而且重启前端会增加一次额外中断。

**在 Compose 中为后端固定静态 IP。** 否决，因为容器 IP 是临时分配的，固定地址可能
与其它网络或主机冲突，并让部署拓扑变得脆弱。

**在 nginx `upstream` 块中使用 `resolve` 参数。** 否决，因为动态上游解析是 NGINX
Plus 功能，而发布镜像使用 `nginx:alpine`。

**继续使用静态 `proxy_pass` 并依赖健康检查。** 否决，因为 nginx 启动后不会刷新地址，
后端重建后无论健康状态如何，代理都会一直失败。

## Consequences

重建后端容器不再需要重启前端。Docker DNS 记录变化后，nginx 最多仍可能继续使用旧 IP
`10s`，因此更新期间仍可能出现短暂的 502 窗口。该配置依赖 Docker 内嵌 DNS 地址
`127.0.0.11`，面向 Compose 部署；如果脱离 Docker 运行前端镜像，需要提供可访问的 DNS
解析器。

## Testing

`docker run --rm -v "$PWD/frontend/nginx.conf:/etc/nginx/conf.d/default.conf:ro" nginx:alpine nginx -t`
验证配置语法。临时双容器网络测试在不重启前端的情况下，将带 `backend` 别名的容器从
`172.31.240.10` 重建为 `172.31.240.11`；`10s` 解析缓存过期后，`/api/probe` 和
`/v1/probe` 均到达新容器并保留原始请求路径。
