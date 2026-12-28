# Agent Note: Artifact download Unicode content disposition

Status: implemented

## Problem

Artifact downloads failed with HTTP 500 for deliverables whose names contain
non-Latin characters. The object was present in MinIO, but the download handler
put the raw artifact name into `Content-Disposition`; Starlette encodes response
headers as Latin-1 and raised `UnicodeEncodeError` before sending the body.

## Decision

Encode the download filename with RFC 5987:

```text
attachment; filename*=UTF-8''<percent-encoded-name>
```

The artifact API continues to authenticate and authorize the artifact by
tenant, owner, session, and version, then streams the stored bytes with the
original MIME type. The browser receives the UTF-8 filename from the response
header while the frontend's `anchor.download` uses the artifact name as a
fallback.

## Alternatives considered

**Strip non-ASCII characters from the filename.** This avoids the encoding
error but silently changes a user's deliverable name and can create collisions.

**Send a JSON or base64 envelope and decode in the browser.** This adds a new
contract and doubles payload size for no benefit; HTTP headers already have a
standard mechanism for Unicode filenames.

## Consequences

Chinese and other Unicode artifact names now download correctly. ASCII names
remain valid through the RFC 5987 `filename*` parameter, which modern browsers
support. No storage or artifact metadata migration is required.

## Testing

`backend/tests/test_artifacts_api.py` covers a Chinese filename and verifies
the UTF-8 disposition header. A real local request returned HTTP 200 with 9779
bytes and a SHA-256 matching the `artifact_versions` record.
