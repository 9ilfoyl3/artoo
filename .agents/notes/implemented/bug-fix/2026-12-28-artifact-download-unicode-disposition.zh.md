# Agent Note: Artifact download Unicode content disposition

Status: implemented

## Problem

文件名包含非拉丁字符的产物下载会返回 HTTP 500。对象实际存在于 MinIO，但下载
处理器把原始文件名直接写入 `Content-Disposition`；Starlette 使用 Latin-1
编码响应头，在发送响应体前抛出 `UnicodeEncodeError`。

## Decision

使用 RFC 5987 编码下载文件名：

```text
attachment; filename*=UTF-8''<percent-encoded-name>
```

产物 API 继续按租户、owner、会话和版本完成鉴权与授权，然后以原始 MIME 类型
返回存储字节。浏览器从响应头取得 UTF-8 文件名；前端的 `anchor.download`
仍以产物名称作为回退。

## Alternatives considered

**删除文件名中的非 ASCII 字符。** 可以避免编码错误，但会静默改变用户的交付物
名称，并可能造成文件名冲突。

**通过 JSON 或 base64 包装后在浏览器解码。** 这会新增协议并把响应体积放大，
对下载没有收益；HTTP 头已有标准的 Unicode 文件名机制。

## Consequences

中文及其他 Unicode 产物名称可以正常下载。ASCII 名称通过 RFC 5987 的
`filename*` 参数保持兼容，现代浏览器均支持。存储与产物元数据无需迁移。

## Testing

`backend/tests/test_artifacts_api.py` 覆盖中文文件名并验证 UTF-8 disposition
响应头。真实本地请求返回 HTTP 200、9779 bytes，SHA-256 与
`artifact_versions` 记录一致。
