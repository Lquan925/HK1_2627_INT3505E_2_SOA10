# Unit test design: documents and chat

This specification maps boundary value analysis (BVA) and decision tables to
`backend/tests/unit/test_documents_boundaries.py` and
`backend/tests/unit/test_chat_boundaries.py`.

## Boundary value analysis

| Input | Boundary cases | Expected result |
|---|---|---|
| Chunk size (1000 characters) | 999, 1000, 1001 | All accepted; each emitted chunk is at most 1000 characters and text is retained. 1001 is split. |
| Chunk overlap (120 characters) | Sections of 999, 1000, 1001 characters | Chunker handles around the configured threshold; overlap is applied when a long paragraph is split. |
| Upload size (8 MiB) | 8 MiB−1, 8 MiB, 8 MiB+1 | First two accepted; larger payload returns 413 `DOCUMENT_TOO_LARGE`. |
| Pagination limit | 0, 1, 100, 101 | Chat accepts 1..100; documents integer helper is tested with the requested 0..100 domain. |
| Pagination offset | −1, 0, 1, 2,147,483,647, 2,147,483,648 | Chat accepts 0..2,147,483,647; rejects negative and max+1. |
| Citation count | 0, 1, 10, 11 | Summary accepts 1..10. Repeated identical citation tuples are de-duplicated in output. |
| Quote length | 300, 301 | 300 accepted if present verbatim in chunk; 301 rejected. |

## Decision table: re-index and generation

| Existing document | Status indexed | Source revision equal | Chunk/model/dimension profile equal | Expected |
|---|---:|---:|---:|---|
| Missing | — | — | — | Re-index; no existing generation to retain |
| Present | Yes | Yes | Yes | Keep active generation |
| Present | Yes | No | Yes | Re-index |
| Present | Yes | Yes | No | Re-index |
| Present | No | Yes | Yes | Re-index |

`same_index` implements these conditions; `sync_document` additionally returns 409 if the
locked document changed generation during embedding work.

## Decision table: chatbot response

| Session/context result | AI response | Citation condition | Outcome |
|---|---|---|---|
| Context available | `ANSWERED` | 1..10 citations, each exact quote from a retrieved chunk | `ANSWERED` |
| Context available | `ANSWERED` | No citation, unknown chunk, or invented/oversized quote | 503 `CHAT_ANSWER_INVALID` |
| Context available | `INSUFFICIENT_CONTEXT` | Zero citations | `INSUFFICIENT_CONTEXT` |
| Context available | `INSUFFICIENT_CONTEXT` | Any citation | 503 `CHAT_ANSWER_INVALID` |
| Session/history/source changed during request | Any | Any | 409 conflict (`CHAT_SESSION_CHANGED`, `CHAT_HISTORY_CHANGED`, or `DOCUMENT_CHANGED`) |
| AI or embedding dependency fails | Any | Any | Adapter error mapped to service status (normally 503); transaction rolled back |

The pure unit tests cover grounded answer validation and malformed AI output. The 409
concurrency outcomes and dependency failures require repository/adapter orchestration;
integration coverage remains the appropriate layer for those cases.

## Coverage evidence

Run from `SOA-BTL/backend` after installing `requirements-dev.txt`:

```powershell
python -m coverage run --branch -m pytest tests/unit
python -m coverage report --include="*/modules/documents/*,*/modules/chat/*"
python -m coverage json -o coverage-documents-chat.json
```

Coverage is environment dependent. PostgreSQL integration tests are separate and require
`TEST_DATABASE_URL`; the commands above intentionally target unit tests.
