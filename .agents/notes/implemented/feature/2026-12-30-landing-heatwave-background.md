# Agent Note: Landing Heatwave background

Status: implemented

## Problem

The brand-first landing hero still used Lightfall while the requested visual
direction moved to ReactBits Heatwave with a center-origin ring composition.
The reference URL encodes playground values in its query string, including a
demo-only preset token, so the rendered page must map those values explicitly
without changing the component's public props. Its neutral gray-white palette
also needs adaptation to Artoo's blue system accent.

## Decision

`frontend/src/components/reactbits/Heatwave.tsx` and `Heatwave.css` add the
official ReactBits Heatwave WebGL2 shader and runtime behavior to the frontend.
The implementation keeps its canvas sizing cap, DPR cap, reduced-motion
handling, visibility pause, pointer warmth, drag response, and click waves.

`frontend/src/pages/Landing.tsx` replaces Lightfall in the existing absolute
background layer. The hero layout, wordmark, bottom actions, and bottom fade
remain unchanged. The colors are the only values changed from the reference
URL: `['#172a45', '#2f71e3', '#8fb3ff']` map the rings to the system dark
theme's `--accent`, `--primary`, and light chart-blue tokens instead of neutral
gray-white.

The other reference values are passed explicitly: `source="center"`,
`spread={4}`, `stretch={1.2}`, `fill={0}`, `tilt={-6}`, `spacing={2.1}`,
`heat={1.3}`, `haze={0.44}`, `grain={0.27}`, `speed={0.4}`, and
`shimmer={1.3}`. `preset=rings` is a ReactBits demo/playground token rather
than a Heatwave prop; the URL overrides the preset values that differ, and the
remaining values use the component defaults.

## Alternatives considered

**Keep Lightfall and change only its colors.** Rejected because the requested
ring composition, motion, grain, shimmer, and click-wave behavior come from
Heatwave's shader rather than a palette swap.

**Keep the reference neutral gray-white colors.** Rejected because the pale
rings washed out the fixed navigation and did not connect visually with the
blue system palette used by the product. Mapping the ramp to `--accent`,
`--primary`, and the light chart blue preserves contrast and the established
accent.

**Expose a `preset` prop on the local component.** Rejected because the
official Heatwave component has no such prop. The preset belongs to the demo
configuration; the landing page already supplies a complete explicit
configuration.

## Consequences

The hero background now follows the requested ReactBits composition and
behavior while retaining the brand-first layout. The Heatwave component adds a
local WebGL2 renderer and configurable prop surface; browsers without WebGL2
keep the page background but do not receive the animated canvas.

The implementation depends on the upstream Heatwave shader. Updating it needs
the component and CSS to be synchronized together. Hero routes, state,
storage, backend contracts, and configuration are unaffected.

## Testing

`npm run build` validates TypeScript and the production bundle.
`git diff --check` validates the patch. Local preview confirms that the
center-origin rings render with the accent palette, remain behind the hero
content, and keep the wordmark, navigation, and bottom actions legible.
