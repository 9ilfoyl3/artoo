# Agent Note: Legible Markdown/TXT thumbnail text card

Status: implemented

## Problem

Markdown/TXT documents without a cover image get a fitz-rendered text-card
thumbnail (`backend/app/pipeline/thumbnail.py:render_text_card`). In the
document grid the card is only 64x80 CSS pixels, and the previous layout was
unreadable there: a green top bar dominated the card, the title (30pt on a
480x600 page) shrank to roughly 4px, and `fitz.insert_textbox` returns a
negative value **without drawing anything** when the text does not fit its
rectangle. Long titles and bodies therefore produced a blank card with just a
green bar, which is what users saw for files such as `要素规则说明.md` and
`deployment-ports-2026….md`.

Two secondary bugs compounded this: `_split_title_body` returned the entire
input as the body (title line included, YAML front matter never skipped), and
`china-s` rendered Latin characters as widely spaced monospace glyphs.

## Decision

`render_text_card` now lays out a light card with no top color bar: a large
title block, a thin separator, and a body excerpt. Text is drawn with
`fitz.TextWriter` using Helvetica for Latin runs and MuPDF's built-in `china-s`
for CJK runs, mixed per line. Title and body each start at a large logical
font size (54pt title, 44pt body on the 480x600 page, rendered 2x to 960x1200)
and step down until the wrapped text fits; text beyond the line budget is
truncated with `…` on the last line. Layout therefore always draws visible
content instead of relying on `insert_textbox`'s fit-or-nothing behavior.

The top margin reserves space for the frontend's upper-right file-type badge
(`MD`/`TXT`). `_split_title_body` skips YAML front matter and strips the title
line from the body; `_normalize_markdown` drops front matter, code fences,
horizontal rules, source lines, inline formatting markers, and link URLs while
keeping link/alt text.

Cover-image thumbnails (Plan A, for URL imports) are unchanged and still take
precedence over the text card. The preview endpoint contract and stored object
shape (`thumbnails/{doc_id}.png`) are unchanged.

## Alternatives considered

**Only shrink the existing top bar.** Rejected because the bar was never the
legibility problem; the text sizing and the silent `insert_textbox` overflow
were.

**Switch to a headless browser or HTML screenshot renderer.** Rejected because
it adds a heavy runtime dependency for a 64x80 preview; fitz is already used
for PDF thumbnails and renders in milliseconds.

**Render Markdown as formatted rich text.** Rejected as unnecessary at
thumbnail scale; plain wrapped text at large size is more legible in 64x80 than
syntax-highlighted or styled output.

**Pre-generate thumbnails asynchronously after ingestion.** Rejected because
generation already happens at upload/import time outside the event loop and is
fast enough; the defect was the layout, not timing.

## Consequences

Existing Markdown/TXT thumbnails stored in MinIO keep the old unreadable image
until the document is re-uploaded or the object is regenerated. New uploads and
URL imports get the improved card. The renderer stays dependency-free beyond
PyMuPDF, and the stored aspect ratio (4:5) is unchanged so the frontend needs
no change.

## Testing

`backend/tests/test_thumbnail_render.py` asserts that title and body regions
contain ink for Chinese and English content, that the top bar has no green
pixels, that overlong title/body still renders, that empty-body documents show
the title, and that Markdown normalization drops front matter, link URLs, and
formatting markers. Run with `cd backend && python3 -m pytest
tests/test_thumbnail_render.py -q`.
