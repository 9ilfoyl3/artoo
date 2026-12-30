# Agent Note: Composer snowfall decoration

Status: implemented

## Problem

The chat composer is the most persistent visual surface in the product. A
seasonal winter treatment should echo the reference design with snow falling
onto the top edge without disturbing typing, menus, upload controls, or the
shared prompt-input primitive.

## Decision

`ChatInput` wraps `PromptInput` in a positioned container and renders
`ComposerSnowfall` as its sibling. The decoration is a pointer-transparent,
`aria-hidden` overlay: it cannot receive focus, intercept clicks, or change the
form contract of `PromptInput`.

The overlay contains only a full-width snow drift along the top border and
falling particles above it; there is no decoration on the sides or bottom. The
drift uses the input-box width as its exact coordinate space, starts inside the
rounded top corners, and centers its contour on the input-box top edge. A
solid cool-blue fill covers the input border rather than letting it show
through; there is no gradient or transparency mask. Shapes are SVG and CSS;
the 30 particles use deterministic positions and durations rather than random
server or client state.

Local CSS variables use only cool-blue fills for the drift and particles in
both themes, with stronger tinted edges and shadow in light mode so the snow
stays visible on the light background. Entrance animation grows the drift from
the top edge, followed by restrained breathing driven by CSS `transform` and
`opacity`. `prefers-reduced-motion: reduce` removes the falling particles and
disables the drift animations while leaving the settled winter silhouette
visible. The treatment has no persistence, runtime configuration, or backend
contract.

In the centered empty state, the particle field reaches upward to the greeting
title area and travels about 100px to the drift; particle durations scale by
1.65 so the longer distance keeps a gentle fall speed. The active-conversation
composer retains a 44px fall distance so decoration does not cross message
content.

## Alternatives considered

**Draw the effect with canvas or WebGL.** Rejected because a bounded decorative
border does not justify another rendering context, resize loop, or animation
frame loop. DOM shapes and compositor-friendly CSS keep the layer isolated and
inspectable.

**Build the decoration into `PromptInput`.** Rejected because `PromptInput` is
a reusable interaction primitive. Embedding an always-on seasonal theme there
would couple every consumer to product decoration and blur focus and form
behavior with presentation.

**Add a saved enable/disable preference.** Rejected because the requested
surface is a seasonal visual treatment, not a user setting. A preference would
add configuration, storage, and control clutter without changing the
interaction model.

## Consequences

Both empty-state and active-conversation composers carry the winter treatment
without changing input behavior or data flow. The top-only treatment keeps the
interaction controls visually clear, adds confined decorative DOM and
lightweight compositor animations, and disappears under reduced motion.
Removing or restyling the effect only requires changing the wrapper and its
feature-local component.

## Testing

`ComposerSnowfall.test.tsx` verifies that the layer is hidden from assistive
technology, contains no interactive elements, and renders the expected SVG and
particle structure. Existing `ChatInput.test.tsx` interaction coverage continues
to exercise submit, stop, upload, paste, slash-command, selector, and context
meter behavior with the decoration mounted.
