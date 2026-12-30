# Agent Note: Chunk preview renders empty inside dialog

Status: implemented

## Problem

The knowledge-base document chunk preview modal showed the slice header
(character count and child-chunk count) but an empty body. The API returned
the parent content correctly. After the shared UI migration to beUI,
`DialogContent` walked its children and rebuilt every valid element, passing
the result of `React.Children.map` down as `props.children`. That turned
primitive text children into one-element arrays. `Streamdown` in `static` mode
only accepts a string child (`typeof children !== "string"` renders an empty
div), so `ChunkViewer`'s highlighted Markdown string was dropped even though
the data was present.

## Decision

`DialogContent` now tracks whether a subtree actually needs an injected
`DialogTitle`/`DialogDescription` id. Unchanged nodes, including primitive
text children and elements that only contain them, are returned by reference
instead of being wrapped in new arrays or rebuilt. Title and description
injection and readable-name derivation are unchanged.

Regression coverage in
`frontend/src/components/ui/beui-migration.test.tsx` opens a dialog that has a
`DialogTitle` plus a sibling probe component, and asserts the probe still
receives a string child rather than an array.

## Alternatives considered

**Change `ChunkViewer` to pre-render Markdown outside Streamdown or adapt its
children shape.** Rejected because it papers over a shared `DialogContent`
contract violation; any string-only child component inside a beUI dialog
(markdown renderers, syntax highlighters, animation wrappers) would still
break.

**Remove child decoration from `DialogContent` entirely.** Rejected because
the dialog adapter relies on injecting ids into `DialogTitle` and
`DialogDescription` for accessible naming and descriptions; only rebuilding
unrelated branches is unnecessary.

## Consequences

`ChunkViewer` renders the returned parent-chunk content again, and other
components that require a string child stay safe inside beUI dialogs. Nested
title/description elements still receive generated ids; branches without them
now keep referential identity, which also avoids needless child re-renders.
No API or persisted structure changes.

## Testing

`cd frontend && npx vitest run src/components/ui/beui-migration.test.tsx`
verifies the dialog contract, including the primitive-children regression.
