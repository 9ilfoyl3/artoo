# Agent Note: Landing hero brand-first layout

Status: implemented

## Problem

The landing hero stacked an open-source badge, a rotating headline, an
explanatory paragraph, and the primary action in one centered column. Together
with the full-screen Lightfall background, that density made the first
viewport feel text-heavy and left little visual weight on the Artoo brand.

## Decision

Superseded by
[Landing Heatwave background](2026-12-30-landing-heatwave-background.md) for the
hero background. The Lightfall retention below is kept as historical rationale;
the brand-first hero layout remains current.

The bottom GitHub action and unchanged navigation treatment below are
superseded by
[Landing hero single primary action](2026-12-30-landing-hero-single-primary-action.md).
The centered wordmark and `/login` primary action remain current.

`frontend/src/pages/Landing.tsx` renders the hero as a full-viewport column.
The animated `Lightfall` background, its props, and the bottom fade remain
unchanged.

The center of the hero contains only the large `Artoo` wordmark as the page's
`h1`. The open-source badge, descriptive paragraph, and rotating phrase title
are removed from the hero because the `AgentDemo` and capability sections below
already carry the detailed product explanation.

The primary `/login` action and the GitHub repository link sit together in a
wrapped, bottom-docked row of pill buttons. Desktop and narrow viewports keep
the same order and use fluid wordmark sizing so the center remains open. The
fixed navigation, including its GitHub star count, is unchanged.

## Alternatives considered

**Keep the rotating phrase as a subtitle under the wordmark.** Rejected because
it restores a second information layer to the center of the hero. The brand
wordmark alone gives the background and primary action clearer roles.

**Keep the primary action directly below the headline.** Rejected because
bottom-docking the actions recreates the reference composition and separates
the call to action from the visual focal point without changing its route.

**Replace Lightfall with a single luminous orb.** Rejected because the existing
background is intentionally retained for this iteration; only the hero's
information hierarchy changes.

## Consequences

The first viewport becomes brand-first and visually quieter, while product
capabilities remain available immediately below the hero. The hero has less
copy to maintain and no longer imports `ShinyText` or `RotatingText`; the
shared components themselves remain available for other uses.

Navigation targets, authentication routing, GitHub links, the star-count
request, the background effect, and the sections below the hero are unchanged.
There is no storage, configuration, or backend contract impact.

## Testing

The Vite production build validates the TypeScript and Tailwind changes. Local
preview inspection verifies the centered wordmark, bottom action row, and
narrow-viewport wrapping.
