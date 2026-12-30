# Agent Note: In-app documentation center

Status: implemented

## Problem

Artoo documentation was split between repository Markdown files and no public
in-product entry point. The landing navigation had no route for users to learn
the current runtime, retrieval model, deployment topology, or capability
boundaries without leaving the product site.

Dedicated documentation frameworks such as Docusaurus, VitePress, Mintlify,
Fumadocs, or Nextra could be used, but this change needs a focused docs surface
inside the existing Vite/React SPA with the current theme, router, and beUI
components rather than a second application and build pipeline.

The inspected `orca.dev/docs` response identifies Next.js and does not expose a
Mintlify, Docusaurus, VitePress, Fumadocs, or Nextra signature. beUI is a
component library, not a documentation framework.

## Decision

The public SPA gains `/docs` and `/docs/:slug` routes rendered by `Docs.tsx`.
The landing navigation includes a `Docs` link. Invalid slugs redirect to
`/docs`.

The landing navigation is extracted into shared `SiteNav`. Landing renders it
as an absolute overlay and Docs renders it sticky at the top; both use the same
`#070708` backdrop, border, brand, Docs entry, and GitHub action. On Docs, the
Docs entry's active state changes text contrast only, with no background or
border.

Documentation content lives in maintainable Markdown files under
`frontend/src/content/docs/`. `frontend/src/content/docs/index.ts` owns the
ordered document registry, groups, summaries, and reading-time metadata.
Markdown is rendered with the existing Streamdown renderer and CJK plugin, so
editing a guide does not require editing page JSX.

The docs shell uses repository beUI components:

- The official beUI `AnimatedSidebar` package provides the collapsible desktop
  sidebar and icon rail.
- On mobile, the same `AnimatedSidebar` switches to its focus-managed drawer,
  opened by `AnimatedSidebarTrigger`.
- The sidebar panel is transparent with no border or shadow; only the current
  item receives the shared animated active pill.
- `Button` drives the right-hand "On this page" table of contents.
- `Card` and `ButtonLink` form the overview entry cards and previous/next
  navigation.

The initial registry contains five guides: overview, quickstart, ReAct Agent,
retrieval and evidence, and deployment/security. The overview explicitly keeps
current capability boundaries visible: no cross-session long-term memory, no
subagent delegation, and no recoverable state graph claims.

The official sidebar source targets React 19 types while this repository uses
React 18. The local copy changes only two type boundaries: `triggerRef` is a
mutable ref and the closed mobile sheet passes the runtime `inert` attribute
through a compatibility type.

## Alternatives considered

**Adopt Docusaurus, VitePress, Fumadocs, or Nextra now.** Rejected for this
iteration because each introduces another routing/build/theme layer for five
short guides. The existing SPA already has Markdown rendering, theme tokens,
icons, motion, and the required UI primitives.

**Embed only external links to repository Markdown.** Rejected because users
would leave the product site and lose structured navigation, responsive
sidebar behavior, and readable CJK typography.

**Build static sidebar markup instead of beUI.** Rejected because the project
already migrated shared UI to beUI components. Reusing its Card, motion
buttons, and Tabs keeps keyboard behavior, touch sizing, and theme treatment
consistent with the rest of Artoo.

## Consequences

Docs content is maintained as Markdown in the frontend source tree and ships
inside the web bundle. A content change requires the normal frontend build and
deployment. There is no separate docs search index, version switcher, or
localization pipeline yet.

The docs page is public, responsive, and intentionally fixed to the same dark
`#070708` canvas as the landing page. Desktop gets a collapsible beUI
AnimatedSidebar with no container surface and a right-hand table of contents;
mobile gets the component's dark, focus-managed drawer. The sidebar can also be
toggled with its rail or the component's keyboard shortcut.
The Docs content wrapper is centered with a `1440px` maximum width and uses
the same responsive horizontal padding on both sides, so the sidebar cannot
pin to the viewport edge or create an asymmetric left margin.

Documentation links, deployment routing, landing navigation, and the docs
registry now have one maintained home. No backend API, storage, model, or
deployment configuration changes.

## Testing

`npm run build` validates the Markdown imports, TypeScript, and production
bundle. Local browser inspection verifies the shared dark navigation, active
Docs button, transparent desktop sidebar in expanded and collapsed states,
right-hand contents, overview cards, mobile drawer open/close behavior, and
`/docs` → `/docs/agent` routing.
`ScrollRevealText.test.tsx` continues to pass after the shared frontend
rebuild.
