## 环境要求

- Docker 与 Docker Compose
- Python 3.12
- Node.js 18+
- 可访问的 LLM 与 Embedding 服务

## 本地启动

```bash
git clone https://github.com/9ilfoyl3/artoo.git
cd artoo
cp backend/.env.example backend/.env
```

至少设置 `JWT_SECRET`。初始超级管理员由 `SUPER_ADMIN_USERNAME` 与
`SUPER_ADMIN_PASSWORD` 创建，首次登录会强制修改密码。

```bash
make infra
make install
make dev
```

启动后访问：

| 服务 | 地址 |
| --- | --- |
| Web UI | `http://localhost:3000` |
| API 文档 | `http://localhost:8000/docs` |
| MCP Server | `http://localhost:8000/mcp` |

## 首次配置

1. 登录超级管理员账号。
2. 在「Embedding & Rerank 配置」添加并启用 Embedding 服务。
3. 在「模型管理」配置 LLM，设置默认模型并执行连通性测试。
4. 创建知识库并上传文档。
5. 选择知识库与 Agent 预设后开始提问。

## 开启沙箱与产物

沙箱默认关闭。启用 `SANDBOX_ENABLED=true` 并启动 `sandbox-manager` 后，Agent 才能调用
`bash` 与 `present_files`。最终交付文件必须写入会话的 `../outputs` 目录，再通过
`present_files` 发布。

## 验证安装

- 上传一份短文档，确认 Worker 完成解析与索引。
- 在检索测试页查看各路召回、RRF、Rerank、MMR 与父块扩展结果。
- 在智能推理对话中确认思考、工具调用、引用与 Token 使用事件正常显示。
