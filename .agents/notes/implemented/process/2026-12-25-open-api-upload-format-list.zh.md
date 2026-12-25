# Agent Note: Open API upload format inventory

Status: implemented

## Problem

Open API 手册列出的上传格式与服务端共享上传白名单不一致。`.doc` 自旧版 Word
loader 落地后就被知识库和会话上传接受，但格式说明一直遗漏它。格式清单靠人工
维护，因此文档 OCR 格式加入时再次出现漂移。

把格式写成“支持”还混淆了上传准入与成功入库。部分格式依赖已部署的解析器或
Provider，201 或 202 上传响应不能保证后台异步处理一定成功。

## Decision

Open API 中知识库上传章节、会话文件上传章节和变更日志的格式清单以
`backend/app/api/document.py` 共享的 `_ALLOWED_EXTENSIONS` 集合为依据。手册
列出每个被接受输入的扩展名，并在解析能力不是内置时写明服务前提。

文档把上传准入与可解析性分开说明。`.doc` 使用 LibreOffice，需要 `soffice`；
默认后端镜像已安装。OpenDocument、HTML/MHTML、EPUB 和 OFD 使用
`DocumentOCRLoader`，需要配置支持文档输入的 OCR Provider（当前是 AnyOCR）。
音频格式需要 ASR。缺少这些前提时，请求仍会通过准入，但文档或会话文件的异步
处理会失败。

## Alternatives considered

**在每个 API 章节继续分别维护格式清单。** 已否决，因为人工维护的副本已经与
后端白名单漂移；共享清单和明确的前提说明让后续更新可审计。

**把所有被接受的扩展名都无条件写成“支持”。** 已否决，因为调用方会把上传
成功理解成解析一定完成，而依赖部署服务的格式并非如此。

**把依赖 Provider 的格式移出上传白名单。** 已否决，因为上传契约有意采用异步
模型，并且已经接受依赖 ASR 或 OCR 配置的格式；改变准入会破坏现有调用方和
部署。

## Consequences

第三方集成方能从 Open API 手册发现 `.doc` 和文档 OCR 格式，并理解上传被接受
后为什么仍可能失败。`_ALLOWED_EXTENSIONS` 变化，或某格式的解析前提增减时，
必须同步更新手册。

请求字段、响应字段、状态码和上传校验均不变。文档记录现有的准入行为并补充
前提边界，不改变运行时行为。

## Testing

已对照 `backend/app/api/document.py` 的 `_ALLOWED_EXTENSIONS`、
`backend/app/api/session_upload.py` 的共享会话校验、
`backend/app/pipeline/loader.py` 的 `SUPPORTED_TYPES` 与 loader 工厂，以及
`backend/app/pipeline/ocr/providers/anyocr.py` 的 Provider 能力，核对手册中的
格式清单。运行了 `git diff --check`，并检查变更文档中的相对 Markdown 链接。
本次只修改文档和 Agent Note，无需运行时测试。
