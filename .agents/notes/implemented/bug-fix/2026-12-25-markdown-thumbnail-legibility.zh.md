# Agent Note: Legible Markdown/TXT thumbnail text card

Status: implemented

## Problem

无封面图的 Markdown/TXT 文档会得到 fitz 渲染的文字卡片缩略图
（`backend/app/pipeline/thumbnail.py:render_text_card`）。文档网格中的卡片
只有 64x80 CSS 像素，旧版排版在这个尺寸下无法辨认：顶部绿色装饰条占据视觉
中心，480x600 画布上 30pt 的标题缩到约 4px，而 `fitz.insert_textbox` 在文本
放不进矩形时会返回负数并且**什么都不画**。因此长标题、长正文的文档只生成一张
只有绿条的空白卡片，这就是用户看到的 `要素规则说明.md`、`deployment-ports-2026….md`
这类文件的样子。

另外两个缺陷加剧了问题：`_split_title_body` 把整份原文当作正文返回（标题行
没有剥离，YAML front matter 也未跳过）；`china-s` 把拉丁字符排成疏排的等宽
字形。

## Decision

`render_text_card` 现在绘制一张无顶部色条的浅色卡片：大号标题块、细分隔线、
正文摘要。文字用 `fitz.TextWriter` 绘制，拉丁字符用 Helvetica、CJK 用 MuPDF
内置 `china-s`，按行混合。标题与正文各自从较大逻辑字号（480x600 画布上标题
54pt、正文 44pt，2x 输出 960x1200）开始逐级缩小直到换行后的文本放得下；超出
行数预算的文本在末行截断并补 `…`。因此排版一定会画出可见内容，而不再依赖
`insert_textbox` 的「要么全放要么全丢」行为。

顶部留白为前端右上角文件类型角标（`MD`/`TXT`）预留空间。`_split_title_body`
跳过 YAML front matter 并把标题行从正文中剥离；`_normalize_markdown` 去掉
front matter、代码围栏、水平线、来源行、行内格式标记和链接 URL，保留链接/
alt 文本。

链接转存的封面图缩略图（方案 A）保持不变，仍优先于文字卡片。预览接口契约与
存储对象形态（`thumbnails/{doc_id}.png`）均未改变。

## Alternatives considered

**只把现有顶部色条缩小。** 拒绝，因为色条从来不是可读性问题；文本字号和
`insert_textbox` 静默溢出才是。

**改用无头浏览器或 HTML 截图渲染。** 拒绝，因为对一个 64x80 的预览来说会
引入沉重的运行时依赖；fitz 已经用于 PDF 缩略图且毫秒级出图。

**把 Markdown 渲染成富文本。** 拒绝，缩略图尺度下没有必要；大字号纯文本
换行在 64x80 下比语法高亮或样式化输出更易读。

**入库后异步预生成缩略图。** 拒绝，因为生成已经在上传/转存时于事件循环外
执行且足够快；缺陷是排版而不是时机。

## Consequences

MinIO 中已存在的 Markdown/TXT 缩略图在文档重新上传或对象重新生成之前仍是旧的
不可读图片。新上传和链接转存会得到改进后的卡片。渲染器除 PyMuPDF 外仍无新
依赖，存储宽高比（4:5）不变，前端无需改动。

## Testing

`backend/tests/test_thumbnail_render.py` 断言中英文内容的标题区与正文区都有
墨迹、顶部区域没有绿色像素、超长标题/正文仍能渲染、空正文文档显示标题，以及
Markdown 规整会去掉 front matter、链接 URL 与格式标记。运行命令：
`cd backend && python3 -m pytest tests/test_thumbnail_render.py -q`。
