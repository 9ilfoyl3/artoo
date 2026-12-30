# Agent Note: Landing ReAct Agent demo and bento capabilities

Status: implemented

## Problem

The landing page still described Artoo primarily as a retrieval system. Its
chat-style demo hid the Agent's actual decision loop, and the capability grid
did not reflect current agent-runtime features such as parallel read-only tool
calls, session context management, Skills, MCP, sandbox execution, durable
artifacts, multi-service routing, and private deployment.

The reference capability layout uses two large cards followed by four smaller
cards. Artoo matches most of those themes, but it does not yet provide
cross-session long-term memory, subagent delegation, or a recoverable state
graph. The landing copy must show the real runtime rather than copy those
claims.

## Decision

`AgentDemo` is rewritten as a simulated, once-per-view ReAct run. The page
shows the task, planning, parallel read-only calls, observation, a sandbox
execution, artifact publication, and the cited final answer. Tool names and
behaviour come from the current implementation: `todo_write`,
`list_documents`, `search_knowledge` with hybrid four-way retrieval,
`read_skill`, `bash`, and `present_files`.

The demo is explicitly marked as simulated in the run header and output panel.
Its sequence starts when the section enters the viewport, plays once instead of
looping, and resolves immediately to the completed state under reduced motion.
It makes no backend request.

`AgentBento` restores the `MagicBento` rendering surface as an irregular 4×4
mosaic with varied card spans: a wide 2×1 card, a 2×2 square, a tall 1×3 card,
a compact 1×1 card, another 2×2 square, and a 1×2 tall card. The six main
themes are:

1. Context engineering within a task: session history, attachments, Usage
   tracking, LLM summary consolidation, grouping truncation, and compaction
   checkpoints. The card intentionally does not claim cross-session long-term
   memory.
2. Long-running execution: ReAct planning and Observe decisions, bounded
   parallel read-only tools, and Progressive RAG evidence discipline. The card
   intentionally does not claim subagents or a recoverable state graph.
3. Skills and tools: standard Agent Skills, MCP Client/Server, and built-in
   tools.
4. Persistent sandbox: an owner-scoped workspace with filesystem access,
   `bash`, Office/data output generation, and `present_files` artifacts.
5. Flexible routing: OpenAI-compatible LLM endpoints, Ollama, and independently
   configurable Embedding, Rerank, OCR, and ASR providers.
6. Open source and control: MIT license, Docker and offline private deployment,
   Web UI, and Open API.

`MagicBento` cards gain an optional `tags` line for these capability keywords.
The section has no accent-colored eyebrow; `AgentDemo` also removes its accent
eyebrow so the content leads directly with the headline.

The scroll-reveal statement migration from hand-written scroll listeners to
Motion `useScroll` and `useTransform` is recorded in the existing scroll-reveal
note.

## Alternatives considered

**Keep the earlier chat-and-skills-mockup demo.** Rejected because it showed
conversation decoration instead of the Agent's planning, tool selection,
parallel execution, observation, and delivery decisions.

**Present the six reference capabilities verbatim.** Rejected because Artoo
does not have cross-session long-term memory, subagent dispatch, or a
recoverable state graph. The shipped copy keeps five matched themes and adapts
the first two to implemented context engineering and parallel tool execution.

**Keep the radial Agent capability map.** Rejected after review because the
restored irregular bento better exposes the breadth of platform capabilities
while retaining Artoo's Agent-first framing.

## Consequences

The landing page now leads with a concrete Agent run instead of a generic chat
example. The fourth section keeps the established interactive bento surface
with tilt, magnetism, particles, spotlight, border glow, and click feedback,
but uses current Agent capability language and explicitly avoids unsupported
memory, subagent, and state-graph claims.

The simulated demo uses a fixed scenario and does not represent live backend
results. The scroll sequence plays once per view and reduced-motion readers see
the final state immediately. Routes, API contracts, storage, and configuration
are unchanged.

## Testing

`npm run build` validates TypeScript and the production bundle.
`git diff --check` validates the patch. `ScrollRevealText.test.tsx` continues to
verify accessible text and reduced-motion behavior after the Motion migration.

Real-browser screenshots at 1440×900 and 390×844 validate the completed demo,
mobile stacking, restored bento layout, text contrast, and absence of
horizontal overflow. The remaining multi-card border lint warning is an
intentional requirement of the restored bento design. The GitHub star request
returns an environment-side 403 during screenshots and does not affect the
landing layout.
