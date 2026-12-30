# Agent Note: Landing accent tokens and scroll-away navigation

Status: implemented

## Problem

Several landing-only surfaces still used legacy green literals after the system
accent moved to the blue theme tokens. `Landing`, `AgentDemo`, `GradientText`,
`StarBorder`, and `MagicBento` therefore mixed green highlights with the blue
system palette. `MagicBento` also expected comma-separated RGB channels, which
prevented it from consuming a CSS theme variable directly.

The landing navigation was fixed to the viewport, so it remained over every
section after the hero had scrolled away.

## Decision

The landing navigation is absolutely positioned at the top of the landing
root instead of fixed to the viewport. It still overlays the hero at rest but
scrolls away naturally with the page.

Landing and `AgentDemo` highlights use the existing semantic theme classes:
`text-primary`, `bg-primary`, `border-primary`, `text-primary-foreground`,
and opacity variants of those tokens. The AgentDemo user bubble uses the
primary background and foreground pair.

`GradientText` receives `var(--primary)`, `var(--chart-2)`,
`var(--chart-3)`, and `var(--primary)` as its flow gradient. Its default color
list uses the same variables. `StarBorder` receives `var(--primary)` for its
border gradient.

`MagicBento` now treats `glowColor` as a CSS color instead of an RGB channel
triplet. Its default is `var(--primary)`, and alpha variants are composed with
`color-mix(in srgb, <color> <alpha>, transparent)`. The landing page passes
`var(--primary)` explicitly for particles, spotlight, border glow, hover
shadow, ripples, and particle halos.

The CSS theme remains the source of truth. Light and dark mode therefore select
their own blue `--primary`, `--chart-*`, and accent values without landing-page
duplicates.

## Alternatives considered

**Hardcode the current blue hex values in each landing component.** Rejected
because the light and dark themes define different blue values. CSS variables
keep the landing page synchronized automatically when those themes change.

**Keep MagicBento's RGB-channel prop and resolve variables in JavaScript.**
Rejected because it would duplicate theme parsing and require updates when
theme classes change. Accepting a CSS color and composing opacity with
`color-mix` keeps resolution in the browser's CSS engine.

**Keep the navigation fixed but hide it after scrolling.** Rejected because
the requested behavior is normal page flow, not another scroll-driven visibility
state. Absolute positioning preserves the initial hero overlay with less
runtime behavior.

## Consequences

All landing-rendered brand highlights now follow the blue theme accent,
including the AgentDemo, capability-card interactions, community gradient, and
GitHub contribution border. Updating the theme tokens updates those surfaces
without editing the landing page.

`MagicBento.glowColor` has a semantic API change: callers must pass a CSS color
rather than comma-separated RGB channels. `Landing` is its only current caller,
and its default now uses `var(--primary)`.

The navigation is no longer available after scrolling past the hero. The
Heatwave palette, hero layout, routes, star-count request, state, storage,
backend contracts, and configuration are unchanged.

## Testing

`npm run build` validates TypeScript and CSS generation. `git diff --check`
validates the patch. Local preview confirms that the navigation scrolls away,
the community gradient and AgentDemo use theme blue, and the MagicBento
spotlight and border glow resolve `var(--primary)` through `color-mix`.
