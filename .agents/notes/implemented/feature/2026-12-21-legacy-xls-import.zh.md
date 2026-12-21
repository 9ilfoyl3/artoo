# Agent Note: Legacy XLS spreadsheet import

Status: implemented

## Problem

旧版 Excel 工作簿常用二进制 `.xls` 格式，但 Artoo 的上传白名单和 loader
工厂此前只接受 `.xlsx`。因此，即使下游切分和检索流水线已经能处理带工作表
上下文的 Markdown 表格，用户仍无法导入常见的旧版表格。

## Decision

Artoo 把 `.xls` 作为正式表格格式接入知识库与会话上传、浏览器文件选择器、
loader 工厂、原件 MIME 处理和表格入库链路。

`XlsLoader` 是 `.xls` 入口。公共预检会识别真实容器并选择 `xlrd` 或
`openpyxl`，仅对非标准工作簿使用有界 LibreOffice 回退。两种格式都会输出带
工作表上下文的 Markdown、父子块和表格元数据。表头、修复、资源上限和回退
规则由链接的架构记录负责说明。

后续的入库加固决策记录在
[Spreadsheet ingestion hardening](../architecture/2026-12-21-spreadsheet-ingestion-hardening.md)。

## Alternatives considered

**先用 LibreOffice 把 XLS 转成 XLSX 再加载。** 拒绝，因为这会给每次旧版文件
上传增加子进程、临时文件、等待时间和电子表格引擎依赖。直接读取让 loader
保持同步且自包含。

**复用现有 openpyxl loader 读取 XLS。** 拒绝，因为 openpyxl 不能解析旧版
二进制 BIFF 容器。

**用 pandas 作为表格抽象层。** 拒绝，因为它读取 XLS 时仍会委托给 `xlrd`，
却会为少量行遍历增加 dataframe 语义和额外抽象。

## Consequences

用户可以通过与 `.xlsx` 相同的知识库和会话链路上传并索引 `.xls` 文件，并获得
一致的表格切分与检索形态。原始工作簿仍是保存的源文件；仅在需要受限回退时
创建临时转换副本。

`xlrd` 返回单元格中保存的值，不会重新计算公式。索引文本不保留工作簿样式，
受密码保护或损坏的文件会走正常的文档解析错误路径。后端镜像必须安装
`xlrd`，该依赖已在 `backend/requirements.txt` 声明。

## Testing

`backend/tests/test_excel_loaders.py` 覆盖真实 BIFF 工作簿中的文本、数值、
合并单元格、百分比、日期、布尔值和多行数据，也覆盖大小写不敏感的 loader
选择、损坏文件处理、按内容覆盖扩展名选择，以及公共 Excel loader 的 XLSX 回归。会话上传
API 测试还验证了大小写不敏感的 `.xls` 扩展名校验会接受该格式。
