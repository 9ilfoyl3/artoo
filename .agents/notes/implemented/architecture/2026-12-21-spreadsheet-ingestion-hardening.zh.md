# Agent Note: Spreadsheet ingestion hardening

Status: implemented

## Problem

生产环境中的 XLS 与 XLSX 来自不同版本的 Excel、WPS 等工具，常见非标准
OOXML 包装、合并单元格、按显示格式存储的百分比、没有缓存结果的公式、含义
不明确的表头和异常稀疏 dimension。原 Excel loader 按扩展名选择解析器，先
把全部行读入内存，总是把首行当表头，并且只生成父块，没有行级子块和来源定位。

## Decision

Excel 入库使用专用预检和流式流水线。文件内容决定真实 XLS/XLSX 容器。WPS
`.xls` 可能内嵌 theme ZIP，因此必须先检查 OLE 魔数，再检查 ZIP 签名。XLSX
在交给 openpyxl 前校验条目数、目录大小、声明大小、压缩方式和实际展开大小；
ZIP 结束目录从文件尾部定位，因此也支持超出前 64 KiB 搜索窗口的大文件。
压缩包默认保留 WeKnora 的 8192 个条目、中央目录 4 MiB、总展开数据
256 MiB 和转换产物 128 MiB。由于 Artoo 采用流式工作表读取而不是物化整张表，
单条目默认提高到 128 MiB，总展开数据上限保持不变。校验同时检查声明大小和
实际解压结果，并比声明大小多探测一个字节。openpyxl 流式读取前，先通过流式
OOXML 扫描计算
真正包含值、公式、内联字符串或合并区域的最后行列。有效范围之外的纯样式行不会
被访问，因此整列设置格式导致 dimension 接近 104 万行的文件也能正常处理。
常见包装问题会修复到临时副本：共享字符串路径错误、幽灵共享字符串引用、无效
validation range 和损坏的样式 fill。

原生读取器按行流式读取。`openpyxl` 使用 `read_only` 模式，`xlrd` 读取旧版
BIFF。两种读取器都会归一化文本、数值、日期、布尔值、错误值和常见百分比显示
格式。合并区域按有效单元格值解析，并受单区域和单工作表展开预算限制。WPS
`DISPIMG` 与 Office `IMAGE` 函数文本会从索引内容中排除。公式不会执行，缺失
缓存值的数量写入文档元数据。
`xlrd` 只在打开旧版读取器时导入，因此 worker 环境缺少这个旧版依赖时，XLSX
上传不会连带失败。

表头默认采用保守的 `auto`：只有结构证据充分时才把一行作为表头。不确定时
首行保留为数据，并使用稳定的 `A/B/C` 列名。非年份数值和日期会阻止一行被
当作表头，因此混合类型的数据行不会丢失。`EXCEL_HEADER_MODE` 可强制
`first_row` 或 `none`。显式表头会保证唯一，空标签回退为列字母，检测到的表头
之前的行会作为可检索的 preamble 块保留。

Excel 输出为 `PreChunkGroup` 列表。每个父块包含表头和连续数据行；每个子块
包含相同表头和单行。子块携带工作表名、行号、表头行、表头模式和区段。知识库
持久化链路把它写入 chunk metadata 的 `spreadsheet` 对象；会话 chunk 继续只
保存父子内容。通用绝对大小护栏拆分某个子块时会继续携带来源元数据；当它重新
拆分父块时，派生子块保留该父块的工作表和行范围定位。

Loader 对工作表、扫描行、单元格、单单元格字符、合并展开、输出字符、压缩包
展开和行迭代耗时施加可配置预算。超出预算会使文档明确失败。原生解析失败时，
只有内容仍可识别为 XLS/XLSX 的文件才会使用临时 LibreOffice 转换。`.et`
继续处于上传白名单和转换契约之外。

CSV 保持既有 `pre_chunked` 路径。其他文档类型继续使用原有 loader 和
chunker 路径。

## Alternatives considered

**把每个工作表读入 pandas 后处理 DataFrame。** 拒绝，因为这会物化整张表，
并引入与 Artoo 流式读取和存储安全目标冲突的类型推断与内存行为。

**用 LibreOffice 把所有工作簿都转换成 XLSX。** 拒绝，因为普通文件不应承担
子进程延迟和电子表格引擎依赖。LibreOffice 只作为非标准 XLS/XLSX 输入的
临时回退。

**加载完整 openpyxl 工作簿来发现合并单元格和样式。** 拒绝，因为这会破坏
只读流式读取。合并区域直接从 OOXML 读取，数据行继续流式处理。

**替换公共 `TableChunker`，让 CSV 也走新的结构。** 拒绝，因为 CSV 已有稳定
的 loader 和检索行为，表格改进不需要改变这一契约。

## Consequences

XLS 和 XLSX 对真实导出文件的解析更可靠，并获得行级检索子块和表格来源定位。
现有 `.xlsx` 文档可能产生不同文本、父子映射和元数据，因此依赖旧首行表头行为
的部署应设置 `EXCEL_HEADER_MODE=first_row`，并在需要时重建索引。

公式值依赖生成文件的应用写入缓存，loader 不会计算公式。索引文本不保留工作簿
样式。超大或恶意工作簿通过明确预算错误失败，不做静默截断。

后端镜像会安装 `libreoffice-calc` 以支持 XLS/XLSX 回退。关闭
`EXCEL_LIBREOFFICE_FALLBACK_ENABLED` 后仍可只使用原生 XLS/XLSX 解析。
处理原生 `.xls` 的 worker 必须安装 `xlrd`；否则 loader 会明确报告依赖缺失，
或使用已启用的 LibreOffice 回退。XLSX 只依赖 `openpyxl` 仍可使用。

CSV、PDF、Word、PowerPoint、图片和音频链路保持原有切分契约。

## Testing

`backend/tests/test_excel_loaders.py` 覆盖真实 BIFF 工作簿中的合并单元格、
百分比、日期、布尔值和多行数据；XLSX 父子映射与行定位；保守表头识别；
重复与空表头；百分比显示；公式缓存告警；三类 XLSX 包装修复；按内容覆盖
扩展名；ZIP 与行数预算；损坏文件；LibreOffice 回退边界；以及 CSV 兼容性。

`backend/tests/test_weknora_excel_compat.py` 移植 WeKnora 中与 Artoo 目标相关的
Excel 行为用例：不可解析的 validation 和 scenarios range、共享字符串路径变体、
合并后的字面值、WPS 图片函数、chartsheet、类型与字面值保真、百分比格式分段、
合并单元格后的百分比尺度，以及工作簿生命周期。`.et` 明确不在该兼容目标内。
Loader 测试还会阻止 `xlrd` 导入，验证 XLSX 在缺少它时仍成功，以及关闭回退
时原生 XLS 会给出明确失败。
回归用例还覆盖 ZIP 结束目录位于前 64 KiB 之外的大 XLSX，以及内嵌 ZIP 签名的
WPS 风格 OLE XLS。
另一项回归测试在有效范围后添加纯样式行，验证有效行列和行数预算按真实内容
计算，而不是采用虚大的 worksheet dimension。
压缩包测试固定保留的 WeKnora 边界与 128 MiB 流式单条目默认值，并验证中央
目录低报条目大小时会被拒绝。

现有空文档、会话上传和文档 loader 测试继续验证其未改变路径。
