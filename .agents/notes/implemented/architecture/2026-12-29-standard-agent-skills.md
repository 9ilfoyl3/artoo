# Agent Note: Standard Agent Skills, explicit invocation, and link import

Status: implemented

## Problem

Artoo exposed progressive disclosure through name and description, but a skill
was only a database-backed text instruction. It could not carry the reference
files, assets, or scripts described by a standard `SKILL.md` package. Skill
selection depended on the model choosing `read_skill`; a user could not
deterministically force a skill the way a local coding agent does with
`/skill:name`. Creation was limited to the form and one-shot AI generation, with
no standards-compatible import or export and no safe way to bring in a skill
from a link.

The old merge also silently let a personal skill override a built-in skill with
the same name. That made model behavior depend on an undocumented collision
rule and made downloaded content more dangerous.

## Decision

An Artoo skill is now a standard Agent Skills package. The canonical `slug`
uses lowercase letters, digits, and single hyphens and is the stable tool and
command identity. The existing `name` remains a user-facing display name.
`SKILL.md` contains `name` (the slug), `description`, body instructions, and
standard optional frontmatter such as `metadata` and
`disable-model-invocation`. The standard manifest is preserved on import and
export. Built-in skills use the same contract and put Chinese labels in
`metadata.display-name`.

Personal skills keep their main instructions in `custom_skills`, while package
resources live in `custom_skill_files` with relative path, bytes, size, media
type, and executable bit. Runtime catalog loading reads only resource metadata;
contents are fetched lazily when the skill is loaded or projected. A content
hash covers `SKILL.md` and all resources. Built-ins are loaded from recursively
discovered filesystem packages with the same resource model.

A newly created or updated slug cannot collide with a built-in or another skill
owned by the same user. Existing rows without a slug use a stable
`legacy-skill-<id>` fallback until edited and backfilled.

The chat API parses `/skill:<slug> <request>` and also accepts
`/skill <slug> <request>`. Resolution uses the authenticated owner and the
effective preset's `allowed_skills` whitelist. A successful invocation expands
the full instructions into the current model request and forces Agent routing;
the original command remains the visible and persisted user message. The
expanded text is stored separately as `chat_messages.model_content` and used
only during history replay, so later turns retain what the model originally
received without leaking the expansion into the user bubble.

The chat composer uses `PromptInput`'s native `commands` API. It loads
`GET /api/skills/available?preset_id=...`, the effective catalog of built-ins,
enabled personal skills, and manual-only skills for the selected preset, rather
than the personal CRUD list. Typing `/` therefore opens the skill picker even
when the user has not created a custom skill.

When the session has a sandbox, the skill package is projected into
`.artoo/skills/<slug>-<hash-prefix>/` in that session's work directory. The
runtime returns that location, preserves executable bits, and resolves relative
references there. Without a sandbox, `read_skill_file` reads text resources on
demand from the package; binary resources remain execution-environment assets.
`read_skill` and forced invocation both use the same projection path. Skill
files are data; they do not execute automatically.

`POST /api/skills/import-url/preview` turns a GitHub `tree` URL, a standard ZIP,
or a single `SKILL.md` URL into a skill selection. GitHub directory links map to
a codeload archive and the URL's directory becomes a discovery prefix; every
nested `SKILL.md` under that prefix becomes an independent package candidate.
The preview returns each candidate's source path, metadata, resource count, and
format or slug-collision error. `POST /api/skills/import-url/batch` re-downloads
the source, checks the preview archive hash to reject changed content, and
imports the selected paths. Each candidate uses its own transaction and result:
one malformed, oversized, or conflicting skill does not roll back the others.
The older single-skill `POST /api/skills/import-url` remains compatible.

Downloads are capped at 10 MB, collection archives at 100 MB unpacked and 5,000
entries, and each selected package at 20 MB and 200 resource files. The importer
rejects private, loopback, link-local, reserved, and nonstandard-port targets on
every redirect, encrypted archives, symlinks, unsafe paths, duplicate archive
paths, and non-Markdown web pages. Imported skills start disabled for review.
`GET /api/skills/{id}/export` emits a standard `<slug>/SKILL.md` ZIP. The
frontend exposes preview, select-all and per-skill selection, batch result
reporting, export, standard slug fields, manual-only invocation, and `/skill`
autocomplete in the chat composer.

Standard `allowed-tools` frontmatter is preserved but does not grant tools.
Actual capabilities remain bounded by the Agent preset's `allowed_tools`.
Enabling model invocation for a skill does not bypass the `allowed_skills`
filter, and `disable-model-invocation` removes it only from automatic model
selection while preserving explicit `/skill` use.

## Alternatives considered

**Keep skills as text-only database rows.** This is simpler and already fits
retrieval workflows, but it cannot implement the standard package model,
portable import/export, or references and scripts usable in the sandbox.

**Treat a link download as text extraction only.** Fetching only `SKILL.md`
would lose the defining resources of most real skills and make imported skills
behave differently from local ones. A bounded ZIP package preserves the
artifact while still keeping Markdown-only links supported.

**Install Pi/npm packages directly.** Pi packages may contain executable
extension code and are designed for a trusted local machine. Artoo is a hosted
multi-tenant service, so it accepts declarative skill packages and data files,
not arbitrary host extension code or automatic package lifecycle hooks.

**Enable imported skills immediately.** A downloaded archive can contain model
instructions and scripts that alter behavior. Keeping imports disabled until a
human enables them matches the review boundary of local project trust without
making every skill require administrator installation.

**Let a personal skill replace a built-in with the same name.** This preserves
an old accidental behavior, but hides which instruction set won. Stable slugs
and an explicit collision error keep routing and maintenance deterministic.

**Expose only a dedicated `read_skill` tool.** Tool selection remains
model-dependent, so a relevant skill can be missed. Explicit `/skill` expansion
provides the local-agent recovery path while automatic matching remains
available.

## Consequences

Existing text-only skills remain usable. API clients receive new response
fields, and new clients should send `slug`; callers that omit it retain a
derived-slug compatibility path. Operators must run the schema migration before
serving old databases. Package bytes consume database and session-workspace
storage, bounded per package and import but not yet governed by per-user quota.

The skill catalog remains fresh at each chat request, while a run uses the
snapshot it started with. The initial implementation does not add revision
history, rollback, tenant sharing, marketplace review, or behavioral skill
evaluations. Those remain lifecycle work on top of the standard package model.

The security checks prevent the common SSRF, archive traversal, symlink,
encryption, and resource-exhaustion cases. They do not sandbox a skill's content
during human review or prove that a script is benign; executable resources still
run only through the user's existing sandbox capability and policy.

## Testing

Backend coverage verifies standard Markdown parsing and round-trip rendering,
ZIP selection and traversal rejection, private-network rejection, built-in
discovery, collision precedence, manual-only filtering, `/skill` parsing and
expansion, lazy resource loading, binary/mode projection, personal skill CRUD,
standard import/export fields, and persisted model-content replay. Sandbox
tests verify binary work-file writes and executable modes. Frontend tests cover
slash autocomplete insertion, and the production build passes.
