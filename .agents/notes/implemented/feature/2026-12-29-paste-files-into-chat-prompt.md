# Agent Note: Paste files into the chat prompt

Status: implemented

## Problem

The Artoo chat composer accepted session files through its add menu, but
pasting a clipboard file such as a screenshot did nothing. Users had to save
the clipboard file to disk and pick it again before they could ask about it,
even though clipboard images are a common way to share questions with an
assistant.

## Decision

`ChatInput` handles `paste` events bubbling from its `PromptInput` textarea
and around the composer's attachment area. It reads files from
`clipboardData.files`, falling back to file-kind `clipboardData.items` when
the browser exposes files only through items. The extracted `File[]` goes to
the existing `onUploadSessionFiles` callback, so pasted files share the add
menu's session creation, serial upload, pending state, progress, removal, and
error handling rather than using a separate API path.

Plain-text paste stays with the textarea. When only files are present,
`ChatInput` suppresses the browser's default paste so a file is not inserted
as text. When a clipboard carries both files and `text/plain`, it uploads the
files and preserves the default text paste so accompanying notes reach the
composer. File paste follows the same streaming gate as the add menu.
`onUploadSessionFiles` accepts `File[]` because clipboard files are not an
`HTMLInputElement.files` list; the file picker converts its selection to the
same shape.

## Alternatives considered

**Copy clipboard files into the hidden file input and reuse its change
event.** Rejected because the clipboard is not user-chosen input state and
browser support for assigning `input.files` varies. Passing `File[]` directly
keeps the upload callback independent of how files were selected.

**Allow only image MIME types on paste.** Rejected because the session upload
pipeline already owns the supported filename extensions and user-facing
validation. Filtering in the composer would duplicate that contract and
silently skip valid clipboard files such as PDFs.

**Prevent every paste that contains files.** Rejected because a clipboard from
a screenshot tool can carry both an image and a caption. Suppressing all such
pastes would discard the caption.

## Consequences

Users can upload a screenshot or other supported clipboard file directly from
the chat prompt in both the empty state and an existing conversation. The
upload callback and UI state remain shared with file-picker uploads, so no
backend or transport contract changes.

The composer extracts files only when the paste event reaches the prompt
tree. Files copied from an operating-system file manager may not be exposed as
file entries in the browser clipboard; the existing add menu remains the
fallback for those files. If the upload gate is closed, a files-only paste is
still suppressed rather than inserting its name into the prompt.

## Testing

`frontend/src/components/chat/ChatInput.test.tsx` covers clipboard files,
the `items` fallback including ignored non-file items, plain-text paste,
files alongside text, and the streaming gate. The focused Vitest suite and
`npx tsc --noEmit` pass for this surface.
