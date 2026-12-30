# Agent Note: Inline artifact card placement and generic publish failure copy

Status: implemented

## Problem

Published artifacts were rendered after every body group at the end of an
assistant message, so a card announcing a delivered file could appear separated
from the answer text and after the copy/retry action row. Failed publishes also
displayed raw backend errors such as path-validation messages in the
transcript, exposing internal tool details instead of a user-actionable
recovery message.

## Decision

The final text group in an assistant message passes `ArtifactCard` to
`AssistantResponse` through a `contentFooter` slot. The slot renders inside the
response body immediately after the answer content and before the action row.
Messages with no text group keep the existing end-of-message fallback card.

`ArtifactCard` no longer renders per-item errors or raw model errors. When the
publish state is failed, it renders one generic localized message
(`文件发布失败，请重新生成或稍后重试。`), keeps retry guidance, and keeps the
download action hidden. The artifact API, SSE events, and persisted data are
unchanged.

## Alternatives considered

**Keep rendering the card after the action row.** Rejected because the card
belongs to the answer that produced the file and should precede the
copy/retry/feedback controls.

**Continue showing the raw `present_files` error.** Rejected because paths and
validation details are internal tool output; users need a recovery action, not
implementation detail. The raw tool result remains available to the model and
server logs for diagnosis.

## Consequences

Artifact cards read as part of the answer while preserving the existing card
component and data contract. The displayed failure reason is intentionally less
specific, so debugging relies on server-side logs and tool results.

## Testing

`frontend/src/components/chat/MessageBubble.test.tsx` verifies that the card
sits inside the response body before the copy action and that failed publishes
show the generic message without the raw backend error.
