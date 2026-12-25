"""文档缩略图渲染（复用 pymupdf/fitz，无新依赖）。

为没有「原生页面可渲染」的文本类文档（md / txt）生成预览缩略图：

- :func:`image_bytes_to_png`：把任意图片字节（如链接转存抓到的 og:image 封面）
  转成统一的 PNG，供前端 preview 接口返回（方案 A）。
- :func:`render_text_card`：用 fitz 把「标题 + 正文摘要」画成一张文字卡片 PNG
  （方案 B 兜底）。纯 CPU、毫秒级，英文用内置 Helvetica、CJK 用 MuPDF 内置
  ``china-s`` 字体，无需字体文件。

两者均为纯函数，失败返回 ``None``（由调用方静默降级，不影响主流程）。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# 卡片尺寸（与前端文件卡片 w-16 h-20 的 4:5 宽高比一致），单位为逻辑点。
_CARD_W = 480
_CARD_H = 600
# 输出像素倍数：480x600 逻辑点下标题 52pt 已足够醒目，2x 输出 960x1200。
_RENDER_ZOOM = 2

# 排版常量。前端卡片只有 64x80 CSS 像素，文字必须足够大才能在缩略图上辨认：
# 100pt 逻辑字号缩到 64px 宽后约等于 9-10px 实际字高。
_MARGIN_X = 36
# 顶部留白避开前端卡片右上角的文件类型角标（MD 角标约占顶部 14% 高度）。
_MARGIN_TOP = 112
_MARGIN_BOTTOM = 24
_TITLE_MAX_FONTSIZE = 54
_TITLE_MIN_FONTSIZE = 34
_TITLE_MAX_HEIGHT = 210
_BODY_MAX_FONTSIZE = 44
_BODY_MIN_FONTSIZE = 24
_GAP_AFTER_TITLE = 0.26  # 标题底部到分隔线的间距（相对标题字号）
_GAP_BELOW_SEPARATOR = 16

_TITLE_LINE_HEIGHT = 1.13
_BODY_LINE_HEIGHT = 1.32
_TITLE_MAX_CHARS = 120
_BODY_MAX_CHARS = 600
_ELLIPSIS = "…"
# 行首禁则：这些标点不能出现在新的一行行首。
_NO_LINE_START = "，。、；：？！）》」』】,.;:?!)]}"

# 配色：浅色卡片底 + 深色文字，保证缩到 64x80 仍清晰可读。
_BG_COLOR = (0.972, 0.976, 0.984)
_TITLE_COLOR = (0.070, 0.090, 0.130)
_BODY_COLOR = (0.260, 0.290, 0.360)
_SEPARATOR_COLOR = (0.820, 0.840, 0.880)

# 缩略图封面图的最大边长（等比缩放上限，控制存储体积）。
_COVER_MAX_EDGE = 600


def image_bytes_to_png(data: bytes) -> bytes | None:
    """把任意格式的图片字节转为 PNG（并按最大边长等比缩小）。

    用于链接转存抓到的封面图（jpeg/png/webp 等）统一成 PNG 存储。无法解码时返回 None。
    """
    if not data:
        return None
    try:
        import fitz

        pix = fitz.Pixmap(data)
        # 带 alpha 的图先转 RGB，避免某些查看器显示异常。
        if pix.alpha:
            pix = fitz.Pixmap(fitz.csRGB, pix)
        # 等比缩小到最大边长以内（放大无意义，仅缩小）。
        max_edge = max(pix.width, pix.height)
        if max_edge > _COVER_MAX_EDGE:
            scale = _COVER_MAX_EDGE / max_edge
            mat = fitz.Matrix(scale, scale)
            pix = fitz.Pixmap(pix, 0) if pix.alpha else pix
            # 用 fitz 的图片重采样：经由临时 Pixmap 变换。
            pix = _scale_pixmap(pix, mat)
        return pix.tobytes("png")
    except Exception as e:  # noqa: BLE001 - 解码失败静默降级
        logger.warning("封面图转 PNG 失败: %s", e)
        return None


def _scale_pixmap(pix, mat):
    """对 Pixmap 应用矩阵缩放（fitz 无直接 resize，借助 shrink 近似）。

    采用 ``Pixmap.shrink`` 的整数因子降采样：取最接近的 2 的幂因子，简单高效，
    缩略图场景对精度不敏感。失败则原样返回。
    """
    try:
        import math

        scale = mat.a  # 等比缩放，a==d
        if scale >= 1.0:
            return pix
        # shrink(n) 将边长缩为 1/2**n。取满足 1/2**n >= scale 的最小 n（不过度缩小）。
        n = max(0, int(math.floor(math.log2(1.0 / scale))))
        if n > 0:
            pix.shrink(n)
        return pix
    except Exception:  # noqa: BLE001
        return pix


def render_text_card(title: str, body: str) -> bytes | None:
    """把标题 + 正文摘要渲染为一张文字卡片 PNG（方案 B 兜底）。

    排版策略：
    - 不使用顶部色条（避免与文档状态色混淆），只保留浅底 + 细分隔线。
    - 标题与正文分别从最大字号向下尝试，直到文本能完整落入各自区域；
      仍放不下时截断并补 ``…``，绝不出现「文本放不下导致整块空白」。
    - 标题最多占内容区的约三分之一高度，给正文留出足够行数。
    - 英文与 CJK 分别用 Helvetica / china-s 绘制并混排，避免 china-s 把
      拉丁字符排成等宽疏排。

    Args:
        title: 文档标题（通常取文件名去扩展名 / 文章标题）。
        body: 正文纯文本（取前若干字符作为摘要）。

    Returns:
        PNG 字节；渲染失败返回 None。
    """
    try:
        import fitz

        title_text = _clean(title)[:_TITLE_MAX_CHARS].strip()
        body_text = _normalize_markdown(body)[:_BODY_MAX_CHARS].strip()
        if not title_text:
            title_text = body_text[:_TITLE_MAX_CHARS].strip() or "文档"

        doc = fitz.open()
        try:
            page = doc.new_page(width=_CARD_W, height=_CARD_H)
            page.draw_rect(page.rect, color=None, fill=_BG_COLOR)

            title_rect = fitz.Rect(
                _MARGIN_X, _MARGIN_TOP, _CARD_W - _MARGIN_X,
                _MARGIN_TOP + _TITLE_MAX_HEIGHT,
            )
            title_fs, title_bottom = _fit_block(
                page, title_text, title_rect,
                _TITLE_MAX_FONTSIZE, _TITLE_MIN_FONTSIZE, _TITLE_LINE_HEIGHT,
                _TITLE_COLOR, max_lines=3,
            )
            if title_fs <= 0:
                # 极端情况（标题没有可渲染字符）：退回固定文案，卡片仍可见。
                title_fs, title_bottom = _fit_block(
                    page, "文档", title_rect,
                    _TITLE_MIN_FONTSIZE, _TITLE_MIN_FONTSIZE, _TITLE_LINE_HEIGHT,
                    _TITLE_COLOR, max_lines=1,
                )

            if body_text:
                sep_y = title_bottom + title_fs * _GAP_AFTER_TITLE + 14
                page.draw_line(
                    fitz.Point(_MARGIN_X, sep_y),
                    fitz.Point(_CARD_W - _MARGIN_X, sep_y),
                    color=_SEPARATOR_COLOR, width=1.5,
                )
                body_rect = fitz.Rect(
                    _MARGIN_X, sep_y + _GAP_BELOW_SEPARATOR,
                    _CARD_W - _MARGIN_X, _CARD_H - _MARGIN_BOTTOM,
                )
                _fit_block(
                    page, body_text, body_rect,
                    _BODY_MAX_FONTSIZE, _BODY_MIN_FONTSIZE, _BODY_LINE_HEIGHT,
                    _BODY_COLOR, max_lines=8,
                )

            pix = page.get_pixmap(matrix=fitz.Matrix(_RENDER_ZOOM, _RENDER_ZOOM))
            return pix.tobytes("png")
        finally:
            doc.close()
    except Exception as e:  # noqa: BLE001 - 渲染失败静默降级
        logger.warning("文字卡片缩略图渲染失败: %s", e)
        return None


def _fit_block(
    page,
    text: str,
    rect,
    max_fontsize: float,
    min_fontsize: float,
    lineheight: float,
    color,
    *,
    max_lines: int,
) -> tuple[float, float]:
    """在 ``rect`` 内绘制 ``text``，返回 ``(实际字号, 最后一行底部 y)``。

    逐级缩小字号，取第一条能至少放下一行且不超过 ``max_lines`` 的排版；
    超出容量的文本截断并在末行补省略号，保证一定有可见内容。
    """
    fontsize = max_fontsize
    while fontsize >= min_fontsize:
        line_height = fontsize * lineheight
        available_lines = max(1, int((rect.y1 - rect.y0) // line_height))
        limit = min(available_lines, max_lines)
        lines = _wrap_text(text, fontsize, rect.width)
        if lines:
            truncated = len(lines) > limit
            lines = lines[:limit]
            if truncated:
                lines[-1] = _ellipsize(lines[-1], fontsize, rect.width)
            # 兜底：单个超长英文 token 仍可能超过行宽，按字符硬拆。
            lines = _split_overlong_lines(lines, fontsize, rect.width, limit)
            bottom = _draw_lines(
                page, lines, fontsize, line_height, color, rect.x0, rect.y0, rect.y1
            )
            return fontsize, bottom
        fontsize -= 2
    return 0.0, rect.y0


def _draw_lines(
    page,
    lines: list[str],
    fontsize: float,
    line_height: float,
    color,
    x: float,
    top: float,
    max_bottom: float,
) -> float:
    """用 TextWriter 逐行混排绘制（Latin 用 Helvetica，CJK 用 china-s）。

    返回末行实际占用区域的底部 y（不超过 ``max_bottom``）。
    """
    import fitz

    writer = fitz.TextWriter(page.rect)
    baseline = top + fontsize * 0.96
    bottom = top
    for line in lines:
        if baseline > max_bottom:
            break
        x_cursor = x
        for chunk, is_cjk in _split_script_runs(line):
            font = _font_for(is_cjk)
            writer.append((x_cursor, baseline), chunk, font=font, fontsize=fontsize)
            x_cursor += font.text_length(chunk, fontsize)
        bottom = baseline + fontsize * 0.26
        baseline += line_height
    if lines:
        writer.write_text(page, color=color)
    return min(bottom, max_bottom)


def _font_for(is_cjk: bool):
    import fitz

    return fitz.Font("china-s" if is_cjk else "helv")


def _split_script_runs(line: str) -> list[tuple[str, bool]]:
    """把一行拆成连续的 CJK / 非 CJK 片段，便于分别选字体。"""
    runs: list[tuple[str, bool]] = []
    if not line:
        return runs
    start = 0
    current = _is_cjk(line[0])
    for idx in range(1, len(line)):
        flag = _is_cjk(line[idx])
        if flag != current:
            runs.append((line[start:idx], current))
            start = idx
            current = flag
    runs.append((line[start:], current))
    return runs


def _is_cjk(ch: str) -> bool:
    code = ord(ch)
    return (
        0x2E80 <= code <= 0x9FFF
        or 0xF900 <= code <= 0xFAFF
        or 0xFF00 <= code <= 0xFFEF
        or 0x3000 <= code <= 0x303F
    )


def _char_width(ch: str, fontsize: float) -> float:
    return _font_for(_is_cjk(ch)).text_length(ch, fontsize)


def _line_width(line: str, fontsize: float) -> float:
    return sum(_char_width(ch, fontsize) for ch in line)


def _wrap_text(text: str, fontsize: float, max_width: float) -> list[str]:
    """按宽度换行：CJK 逐字可断，Latin 尽量整词不拆，标点不落行首。"""
    tokens = _tokenize(text)
    lines: list[str] = []
    current = ""
    for token in tokens:
        if token == " ":
            if current:
                current += " "
            continue
        candidate = (current + token).rstrip()
        # 行首禁则：标点若让本行超宽，允许它悬挂在行尾（最多悬挂一个标点宽度），
        # 避免句号、逗号单独落到下一行。
        hanging = token in _NO_LINE_START and current.strip()
        if current.strip() and _line_width(candidate, fontsize) > max_width and not hanging:
            lines.append(current.rstrip())
            current = token
        else:
            current += token
    if current.strip():
        lines.append(current.rstrip())
    return lines


def _tokenize(text: str) -> list[str]:
    """CJK 单字成 token；连续的非 CJK 非空白字符成词；空格单独保留。"""
    tokens: list[str] = []
    buf = ""
    for ch in text:
        if ch.isspace():
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(" ")
        elif _is_cjk(ch):
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(ch)
        else:
            buf += ch
    if buf:
        tokens.append(buf)
    return tokens


def _ellipsize(line: str, fontsize: float, max_width: float) -> str:
    trimmed = line.rstrip()
    while trimmed and _line_width(trimmed + _ELLIPSIS, fontsize) > max_width:
        trimmed = trimmed[:-1].rstrip()
    return (trimmed + _ELLIPSIS) if trimmed else _ELLIPSIS


def _split_overlong_lines(
    lines: list[str], fontsize: float, max_width: float, max_lines: int
) -> list[str]:
    """把仍超宽的英文长词按字符硬拆，必要时在断点优先贴住连字符/空格。"""
    fixed: list[str] = []
    for line in lines:
        remaining = line
        while _line_width(remaining, fontsize) > max_width and len(remaining) > 1:
            limit = len(remaining) - 1
            while limit > 1 and _line_width(remaining[:limit], fontsize) > max_width:
                limit -= 1
            cut = limit
            for sep in ("-", " "):
                pos = remaining.rfind(sep, 0, limit)
                if pos >= max(3, limit // 2) and pos + 1 <= limit:
                    cut = pos + 1
                    break
            fixed.append(remaining[:cut].rstrip())
            remaining = remaining[cut:].lstrip()
        if remaining:
            fixed.append(remaining)
    # 硬拆后若出现以禁则标点开头的行，把它收回到上一行末尾（允许悬挂）。
    for idx in range(1, len(fixed)):
        while fixed[idx] and fixed[idx][0] in _NO_LINE_START:
            fixed[idx - 1] += fixed[idx][0]
            fixed[idx] = fixed[idx][1:].lstrip()
    fixed = [line for line in fixed if line][:max_lines]
    return fixed


def _normalize_markdown(text: str) -> str:
    """去掉标题行、元信息与 markdown 干扰符号，只留下适合缩略图的正文文本。"""
    if not text:
        return ""
    raw_lines = text.splitlines()
    # 跳过 YAML front matter：首行 --- 到下一个 --- 之间的元信息不参与摘要。
    start = 0
    if raw_lines and raw_lines[0].strip() == "---":
        for idx in range(1, len(raw_lines)):
            if raw_lines[idx].strip() == "---":
                start = idx + 1
                break
    lines: list[str] = []
    for raw in raw_lines[start:]:
        line = raw.strip()
        if not line:
            continue
        # 跳过 YAML front matter 分隔线、代码围栏与水平线。
        if line.startswith(("---", "===", "<!--", "```", "~~~")):
            continue
        # 去掉 markdown 前缀标记（标题、引用、列表、表格、代码）。
        line = line.lstrip("#>*-|`~ ").strip()
        if not line:
            continue
        # 跳过来源抬头行（url 转存时拼进来的元信息）。
        if line.startswith(("原文链接", "来源", "作者", "发布时间", "http://", "https://")):
            continue
        # 链接 / 图片语法：保留可读文本，去掉 URL。
        line = _strip_inline_links(line)
        # 去掉行内加粗/斜体/行内代码标记。
        line = line.replace("**", "").replace("__", "").replace("`", "")
        if line:
            lines.append(line)
    return " ".join(lines)


def _strip_inline_links(line: str) -> str:
    """把 ``[文字](url)`` / ``![alt](url)`` 替换为可读的文字。"""
    import re

    def _replacement(match: re.Match) -> str:
        return (match.group(1) or "").strip()

    return re.sub(r"!?\[([^\]]*)\]\([^)]*\)", _replacement, line)


def _clean(text: str) -> str:
    """标题清洗：折叠空白并把 markdown 抬头符号去掉。"""
    if not text:
        return ""
    out: list[str] = []
    for raw in text.splitlines():
        line = raw.strip().lstrip("#>*-|`~ ").strip()
        if line:
            out.append(line)
    return " ".join(out)
