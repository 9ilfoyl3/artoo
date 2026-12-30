# Agent Note: Landing hero single primary action

Status: implemented

## Problem

The landing hero exposed GitHub twice: once in the fixed navigation through a
glowing `StarBorder` and again in the bottom action row beside the `/login`
button. The duplicate entry diluted the primary action, and the animated
border made GitHub look visually different from the rest of the translucent
pill controls. The centered serif wordmark also used a medium weight that did
not give the brand enough visual weight against the full-screen Heatwave.

## Decision

The fixed navigation positioning described below is superseded by
[Landing accent tokens and scroll-away navigation](2026-12-30-landing-accent-tokens-and-navigation.md).
The single primary action and GitHub pill styling remain current.

The centered `Artoo` `h1` uses `font-bold` while retaining its fluid sizing,
tight tracking, white fill, and shadow.

The bottom hero action row contains only the `/login` call to action. The
GitHub link rendered beside it is removed.

The GitHub link in the fixed navigation becomes a plain anchor using the
non-glowing translucent pill treatment previously used by the removed bottom
GitHub button: a rounded full border, white/20 border, white/8 fill, backdrop
blur, white text, and a white/15 hover fill. It keeps a compact `h-10` and
`px-4` navigation size, the GitHub icon, `Star on GitHub` label, and optional
star-count badge.

## Alternatives considered

**Keep GitHub in both the navigation and bottom action row.** Rejected because
the two links have the same destination; one persistent navigation entry is
enough and leaves the hero focused on `/login`.

**Keep `StarBorder` and disable only its animation.** Rejected because the
component has no non-glowing variant, and adding one would maintain a second
styling path for a single navigation link. A plain anchor matches the existing
translucent pill surface directly.

**Use the semibold weight for the serif wordmark.** Rejected because the
centered Georgia wordmark still read as close to regular weight; the bold
weight gives the brand the requested emphasis without changing its typeface.

## Consequences

The hero now has one visual primary action and one persistent GitHub entry.
Navigation no longer runs a continuous glow animation around GitHub, reducing
motion and keeping the navigation treatment consistent with the product's
translucent controls.

The `/login` route, GitHub destination, star-count request, wordmark size,
Heatwave background, and sections below the hero are unchanged. No state,
storage, backend contract, or configuration changes.

## Testing

`npm run build` validates TypeScript and Tailwind changes.
`git diff --check` validates the patch. Local preview confirms the bold
wordmark, single bottom action, and non-glowing navigation GitHub button on
desktop and narrow viewports.
