# Agent Note: Landing scroll-reveal statement

Status: implemented

## Problem

The landing page moved directly from the brand hero into the Agent demo. It
lacked a quiet, full-screen transition that states Artoo's evidence-first
positioning while giving the reader a scroll-linked moment before the detailed
product surfaces.

The reference behavior keeps the statement centered while scrolling and
gradually moves each character from a dim color to white. The statement also
had to remain readable without motion and work inside the landing page's
existing horizontal clipping.

## Decision

`ScrollRevealText` adds a full-screen statement section immediately after the
hero and before `AgentDemo`. Its copy is:

> 让每一个复杂问题，都沿着可验证的证据，抵达值得信赖的答案。

The component uses a `200svh` relative wrapper with a `100svh` sticky inner
viewport. Motion's `useScroll` tracks progress from the wrapper's top reaching
the viewport top until its bottom reaches the viewport bottom.

The text is split with `Array.from` into individually rendered character
spans. Each character is a `motion.span` whose `useTransform` range maps its
slice of `scrollYProgress` from alpha `0.22` to `1`, producing a continuous
left-to-right transition while the sentence remains fixed in the viewport. The paragraph
keeps the complete sentence in `aria-label`; decorative per-character spans are
hidden from assistive technology.

The statement uses balanced centering, a `max-w-5xl` measure, and fluid
`clamp(2rem, 4.2vw, 4.25rem)` sizing so it wraps into a short block on desktop
and remains readable on narrow screens.

When `prefers-reduced-motion: reduce` is active, progress is fixed at 1 and the
sentence appears fully white without scroll-linked movement. The preference
can change while the component is mounted.

The landing root changes from `overflow-x-hidden` to `overflow-x-clip`.
`hidden` created an ancestor scroll container that prevented sticky
positioning; `clip` preserves horizontal containment without breaking the
sticky statement.

## Alternatives considered

**Use a normal `min-h-screen` section and reveal the text as it scrolls out.**
Rejected because the sentence would leave the viewport before the full
transition completed. A sticky viewport keeps the statement centered through
the entire reveal.

**Use CSS scroll-driven animations only.** Rejected because browser support
and testing constraints make the per-character color mapping less predictable
than Motion's explicit progress ranges, and reduced motion would need a
parallel fallback. Motion is already a project dependency.

**Animate whole words instead of characters.** Rejected because the requested
reference behavior is a character-level color transition. Individual spans
also preserve the full sentence as one accessible label.

## Consequences

The landing page gains one visually full-screen interlude and one extra
viewport of scroll travel between the hero and AgentDemo. The statement stays
centered while its characters progressively turn white, then releases
naturally into the next section.

The component adds no dependency, persistence, backend contract, or
configuration. Reduced-motion readers see the complete statement immediately,
and assistive technology reads the sentence as one paragraph.

Keeping the statement sticky depends on avoiding `overflow: hidden` on landing
ancestors. `overflow-x-clip` is the intentional root behavior.

## Testing

`ScrollRevealText.test.tsx` verifies the accessible full sentence, individual
character rendering, initial dim opacity, and immediate full reveal under
reduced motion.

`npm run build` validates TypeScript and the production bundle.
`git diff --check` validates the patch. Local preview at narrow and desktop
widths confirms the sticky statement remains centered, switches from dim to
partial white and then full white across scroll progress, and releases into
AgentDemo.
