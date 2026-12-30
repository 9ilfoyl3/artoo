# Agent Note: Tool-result image input for vision-capable models

Status: implemented

## Problem

Sandbox previews can produce screenshots through the virtual display, but the
Agent tool contract only carried text. Even a vision-capable model could not
observe a generated preview, while a text-only model could be told that a
screenshot existed and incorrectly claim to have inspected it.

## Decision

`ToolResult` carries an optional list of immutable `ToolImage` values containing
bytes, MIME type, and a display name. The tool registry preserves these values
when it truncates a long text output or appends an error hint.

When sandbox tools are enabled, Artoo registers the general-purpose `view_image`
tool. It reads PNG, JPEG, GIF, or WebP bytes from the current session's `work`
directory through the sandbox-manager work-file endpoint, sniffs the format,
enforces a 10 MiB limit, and returns one `ToolImage`. It is not a document
validator; it is the sandbox counterpart of Pi's image-aware `read` tool.

`LLMConfig.supports_image_input` is an explicit boolean, default false, exposed
by the model configuration API and management UI. Its database column is added
through the idempotent startup migration. The value is copied into `AgentConfig`
and the provider instance.

When image input is enabled and a tool returns images, the Agent loop first
keeps the normal text `role=tool` messages, then adds one user message whose
content contains captions and real `image_url` data-URL blocks. Keeping image
blocks out of the tool-role message avoids provider-specific rejection of image
content in tool results. The vLLM/OpenAI-compatible provider passes the blocks
through; the Ollama adapter translates them into its message `images` array.

When image input is disabled, no image bytes enter the model request. The
corresponding tool message receives an explicit payload-free omission note and
the model is instructed not to claim visual inspection. The system prompt also
states the active configuration: an enabled model is directed to capture a
preview and call `view_image`; a disabled model is directed to programmatic
checks.

Image payloads are ephemeral request data. SSE `tool_result`, persisted
`agent_steps`, and compaction checkpoints retain only name/MIME/count metadata
or an omission marker, never base64 image bytes. Checkpoint loading strips any
legacy image payload defensively. This avoids database bloat and keeps durable
history provider-neutral.

This extends the sandbox execution surface in
[User-scoped AIO sandbox and artifact delivery](../architecture/2026-12-25-user-scoped-aio-sandbox.md).

## Alternatives considered

**Embed images directly in the `role=tool` message.** Rejected because
OpenAI-compatible providers differ in whether tool messages accept multipart
content, while a following user message carrying the image works across the
supported vLLM and Ollama paths and preserves the tool-call protocol.

**Send images to every model configuration.** Rejected because text-only
providers reject multimodal payloads or turn them into misleading placeholders.
Capability is explicit rather than guessed from model-name substrings.

**Persist image bytes in SSE, agent steps, or checkpoints.** Rejected because
base64 inflates durable rows and SSE replay traffic. The model needs images only
while the active tool result is being processed.

**Create a dedicated rendering validator.** Still rejected: `view_image` is
format-agnostic and only transports a real image result. Domain-specific
generation, rendering, and assertions remain script and prompt responsibilities.

## Consequences

Operators must mark a model configuration as image-capable before screenshots
reach it; false negatives use programmatic checks, while an incorrect true value
can make a text-only endpoint reject a multimodal request. The UI exposes this
as an explicit checkbox rather than relying on model-name heuristics.

The current transport supports inline base64 data URLs and caps each returned
image at 10 MiB. Larger images must be resized by the script. Image payloads do
not survive into a later user turn; durable history keeps only metadata and the
earlier textual observation.

## Testing

Tests cover `view_image` MIME detection and rejection, preservation of images
through registry text truncation, explicit vision-enabled delivery as an
`image_url` user content block, explicit omission for a non-vision configuration,
vLLM pass-through, and Ollama image-array translation. Prompt tests cover both
enabled and disabled capability statements.
