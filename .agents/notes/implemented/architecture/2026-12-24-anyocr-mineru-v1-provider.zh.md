# Agent Note: AnyOCR MinerU v1 Provider

Status: implemented

## 问题

OCR Provider 注册表已经支持自部署 MinerU 端点，但旧适配器使用同步的
`/file_parse` 契约。AnyOCR 暴露 MinerU 4.0.12 公共 API，其 Task 生命周期是
异步的，并使用质量档位、页码范围以及文件产物。如果把它当成另一个旧版
MinerU 端点处理，就会丢失契约错误，并可能静默选择错误的识别档位。

## 决策

新增独立的 `anyocr` OCR Provider，并通过现有 Provider 注册表注册；其
`api_url` 指向 AnyOCR `/v1` 基础地址。已有部署使用的旧 `mineru` Provider
保持不变。

适配器使用公共契约中的单文件 Tasks 流程：通过 multipart `files` 调用
`POST /v1/tasks`，显式请求 `output_formats=markdown`，轮询
`GET /v1/tasks/{task_id}` 直到终态，然后调用
`GET /v1/tasks/{task_id}/result?response_format=json`。它优先读取 `content`
中的内联 Markdown；当内联内容为空时，通过公共 Files API 下载
`output_files.markdown.file_id` 指向的文件。跨域下载重定向会跟随，但不会
转发 Artoo 的 Bearer token。只要选中的文件完成，`partial` Task 也视为有效的
部分结果；失败和取消的 Task 会抛出明确的 OCR 错误。

AnyOCR 被声明为整文档、按页对齐的 Provider，而不是逐图 OCR 引擎。PDF 页码
选择会编码为契约的 `page_range` 查询参数，而不是把页面渲染成图片后提交多个
独立 Job。当前 Provider 按页对齐时，pipeline 只提交一次原始源文件，并把返回的
Markdown 映射到匹配的页面槽位。Provider 还声明原生文档输入（`txt`、`csv`、
Office/OpenDocument、HTML/MHTML、EPUB 和 OFD），使这些文件能通过现有 loader
与上传契约进入该能力。

Provider 配置继续放在现有 `extra_config` JSON 中。支持 `tier`
（`flash`、`basic`、`balanced`、`standard`）、`ocr_mode`
（`auto`、`txt`、`ocr`）以及轮询间隔配置。配置的 tier 会原样发送，
Artoo 不会降级；公共 Artoo 请求面不增加 VLM endpoint 或 provider 字段。
创建或更新 OCR 配置时会拒绝无效配置。

## 考虑过的替代方案

**扩展现有 `mineru` Provider，让它探测 v1 或旧端点。** 已否决，因为协议探测
会掩盖配置错误，并把两种不兼容的 API 生命周期耦合到一个 Provider。

**始终下载 ZIP 产物并在本地解析。**
已否决，因为 Artoo 索引只需要 Markdown，Tasks 结果契约已经直接暴露 Markdown；
ZIP 解压会增加不必要的重复解析和产物处理。

**只使用服务端默认 tier，忽略 tier 配置。**
已否决，因为不同部署发布的 tier 不同，静默改变调用方要求的质量会让失败和
输出差异难以诊断。

## 后果

现有 OCR 服务 UI 会通过 Provider 注册表自动列出 AnyOCR，并支持填写服务基础
地址、API Key 和超时。可选的 `tier`、`ocr_mode` 以及轮询设置通过 OCR 配置
API 保存到 `extra_config`。现有 MinerU、PaddleOCR 和 VL 配置保持原有行为。

Artoo 现在依赖 AnyOCR v1 的 Task 轮询和结果文件语义。Task 创建不会重试，
也不假定幂等；轮询受配置的服务超时限制。超时的 Task 会报告为 OCR 失败，
不能假定服务端已经取消。

## 测试

`backend/tests/test_anyocr_provider.py` 验证 multipart Task 请求和查询参数、
queued 到 completed 的轮询、内联 Markdown、Markdown 文件下载回退、显式失败
Task 错误、tier/mode 配置校验、page range 传递以及 Provider 注册。
