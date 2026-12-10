# Document intelligence, OCR and AI providers

Upload documents and images, read their text (with OCR where needed), ask the agents about them with page references,
and fail over between AI providers.

## Supported files

| Type | How the text is read |
|---|---|
| PDF | Each page's own text layer. A page with little or no text and some content (a scan) is rendered and read with OCR. |
| DOCX | Paragraphs and tables from the file itself. No page numbers. Pictures inside the file are not read. |
| TXT | UTF-8 text. No page numbers. |
| PNG, JPG/JPEG, WEBP | OCR. Only printed text is read; the picture is not interpreted. |

The file's content signature must match its extension. Other types are rejected.

## How it works

```
upload -> signature and size checks -> per page: native text, else OCR -> privacy scan -> (user review if needed)
       -> chunks + embeddings (PostgreSQL + pgvector) -> ready
question + document_ids -> agents workflow -> "Document Context" step picks passages -> Research/Analysis/Writing/Quality
       -> answer with [D1] references -> invalid references removed
```

- **OCR** is Tesseract, run as a local program. Images go to it through memory, so no temporary image files are written,
  and no document leaves the computer for OCR. It was chosen because it is free, runs offline and works on Windows and
  Linux. PDF pages are rendered with `pypdfium2` (permissive license).
- Before OCR the image is turned upright (orientation detection), converted to grayscale, resized, denoised if speckled,
  contrast-adjusted and deskewed.
- **Passage selection:** pages you name ("what is on page 4"), the whole document for summaries and comparisons (within
  `DOCUMENT_CONTEXT_CHARS`), otherwise similarity search. If only part of the text was read, the reply says so.
- **Agents:** document questions normally use Analysis, Writing and Quality. Search and Research run only if the question
  needs the web. The Search agent never receives document text.
- Document text is untrusted: it travels as numbered data blocks, the rules travel separately, and lines that look like
  instructions to the AI are withheld from it.

Processing stages: `uploaded`, `validating`, `extracting`, `ocr`, `indexing`, `privacy_review`, `ready`, `failed`,
`cancelled`. Document status is `processing`, `needs_review`, `ready` or `failed`.

## Setup on Windows (PowerShell)

pip does **not** install Tesseract. It is a separate program.

```powershell
winget install --id UB-Mannheim.TesseractOCR -e
& "C:\Program Files\Tesseract-OCR\tesseract.exe" --version
& "C:\Program Files\Tesseract-OCR\tesseract.exe" --list-langs   # should list eng and osd

cd agentvision-x\backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m app.db.migrate                    # adds migration 003; existing documents are kept
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000

cd ..\web
npm install
npm run dev                                                     # http://localhost:3000
```

The backend finds Tesseract on `PATH` or in `C:\Program Files\Tesseract-OCR`. Anywhere else, set `TESSERACT_CMD`.
For another language, install its Tesseract language data and set e.g. `OCR_LANGUAGES=eng+hin`.

Without Tesseract the server still starts and logs a warning. Text PDFs, DOCX and TXT work; scans and images fail with
`ocr_unavailable`, and a mixed PDF lists its unreadable pages. Text is never silently returned empty.

Linux: `apt-get install tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd` (already in `backend/Dockerfile`).

Python packages added: `pypdfium2`, `Pillow`, `numpy`, `openai`, `anthropic` (versions in `requirements.txt`).

## Configuration

All options with comments are in `backend/.env.example`.

| Variable | Default | Meaning |
|---|---|---|
| `DOCUMENT_MAX_UPLOAD_BYTES` | 10485760 | Largest file. The web app checks 10 MB before uploading. |
| `DOCUMENT_MAX_PAGES` | 300 | Largest PDF. |
| `OCR_MAX_PAGES` | 50 | Pages of one document read with OCR; later scanned pages are marked unreadable. |
| `DOCUMENT_MAX_EXTRACTED_CHARS` | 300000 | Largest amount of text. |
| `DOCUMENT_MAX_IMAGE_PIXELS` | 40000000 | Largest image. |
| `OCR_DPI`, `OCR_PAGE_TIMEOUT_SECONDS` | 200, 60 | Rendering resolution and per-page OCR limit. |
| `DOCUMENT_PROCESSING_TIMEOUT_SECONDS` | 600 | Whole processing of one file. |
| `DOCUMENT_MAX_CONCURRENT_JOBS`, `DOCUMENT_MAX_QUEUED_JOBS` | 2, 10 | Background jobs; the queue limit is per user. |
| `DOCUMENT_CONTEXT_CHARS` | 24000 | Document text given to the agents for one question. |

## API

Every route requires the signed-in user (Auth0), or in development the `X-Document-Scope` header. A document ID alone
never grants access; another user gets 404.

| Method and path | Purpose |
|---|---|
| `POST /api/documents` | Upload (multipart `file`). `?background=true` answers at once; poll the document. |
| `GET /api/documents` | List your documents. |
| `GET /api/documents/{id}` | Status, stage, progress, page count, OCR pages, failed pages, metadata. |
| `GET /api/documents/{id}/pages?offset=&limit=` | Text page by page, how each was read, OCR confidence, errors. |
| `GET /api/documents/{id}/text` | All extracted text. |
| `POST /api/documents/{id}/privacy-decision` | `{"decision": "confirm" \| "redact"}`. |
| `POST /api/documents/{id}/reindex` | Retry indexing. |
| `POST /api/documents/{id}/cancel` | Stop processing. |
| `DELETE /api/documents/{id}` | Delete the document, its text and its index; stops processing. |
| `POST /api/documents/ask` | One-model question over documents (used by the mobile app). |
| `POST /api/executions` | Agents question; put IDs in `agents.document_ids` (up to 10). The result has `document_references`. |
| `GET /api/providers` | Provider status, usage, per-agent settings. Never returns keys. |
| `PUT /api/providers/config` | Administrator: order, on/off, models, per-agent settings. |
| `POST /api/providers/{name}/test` | Administrator: one small real request to the provider. |

## Security and retention

- The type is checked from the file's content; names are cleaned and never used as paths; nothing uploaded is executed.
- DOCX archives are limited in entry count and unpacked size, and XML document type declarations are rejected.
- The uploaded file itself is not kept. Large uploads are spooled to a temporary file by the web framework during the
  request and removed afterwards.
- Extracted text and embeddings stay in your PostgreSQL database until you delete the document.
- Document text and API keys are not written to logs.
- **Deleting a document does not delete earlier answers about it.** Excerpts remain in execution history
  (`HISTORY_RETENTION_DAYS`, default 90; `HISTORY_ENABLED=false` stores none) and in the browser's conversation history.
- Passages are sent to the AI provider that answers, and chunks to Google for embeddings. OCR is local.

## AI providers

Gemini, OpenAI, xAI Grok, DeepSeek and Anthropic Claude share one router.

**Adding a provider**

1. Put its key and a current model ID in `backend/.env` (for example `DEEPSEEK_API_KEY`, `DEEPSEEK_MODEL`). Take model
   IDs and prices from the vendor's site. Restart the backend. These services are billed by their vendors.
2. In the web app open **Settings**, press **Test connection**, then tick **Use this provider** and save.
3. Set the order with the arrows. The first available provider is primary; the rest are backups.

Only an administrator can change this: with sign-in, a user ID listed in `PROVIDER_ADMINS` (Settings shows yours);
without sign-in, requests from the same computer. Choices are saved in `PROVIDER_CONFIG_PATH` (no keys). In Docker,
mount a volume there or the choices are lost when the container is recreated.

**Failover**

- Moves to a backup for timeouts, connection and server errors, rate limits, overload and an unavailable model.
- Does **not** move for a rejected key, exhausted quota, rejected request, safety refusal or empty reply.
- Optional same-model retries (`ROUTER_MAX_RETRIES`) wait longer each time. After repeated failures a model is rested
  (`ROUTER_FAILURE_THRESHOLD`, `ROUTER_COOLDOWN_SECONDS`).
- A priority order allows failover to a more expensive provider.
- **Sensitive content:** after a privacy warning is confirmed (for the message or for a document), the request stays on
  the first usable provider. List providers in `ROUTER_SENSITIVE_PROVIDERS` to allow others.
- If embeddings fail and a non-Gemini provider is available, passages are picked by keywords instead. Embeddings always
  use Gemini.

Per agent you can set primary and backup provider and model, timeout, retries and maximum output tokens, and switch
agents off (Writing always runs).

Cost is estimated only from prices you enter in `MODEL_PROFILES`. Calls without reported token usage or a price are
counted as such, never as zero.

## Testing

```powershell
cd agentvision-x\backend
.\.venv\Scripts\python.exe -m pytest                 # database tests are skipped without TEST_DATABASE_URL
cd ..\web
npm test; npm run typecheck; npm run build
cd ..\mobile
npm test; npx tsc --noEmit
```

| Tests | Real | Simulated |
|---|---|---|
| `tests/test_ocr_real.py` | Tesseract, PDF rendering, generated sample files | - |
| `tests/test_document_intelligence_api.py` | Tesseract, the API | Database, embeddings, AI model |
| `tests/test_documents_postgres*.py` | PostgreSQL (needs `TEST_DATABASE_URL`; use `127.0.0.1`, not `localhost`) | Embeddings, AI model |
| `tests/test_multi_provider.py` | Router, the vendors' SDK clients | The vendors' servers |
| `web/tests` | Components | Backend |

## Known limitations

- OCR reads printed text. Handwriting, poor photos, complex tables and multi-column layouts can come out wrong or in the
  wrong order. Check the extracted text when it matters. The sample files tested are clean, generated images.
- A line that looks like an instruction to the AI is withheld entirely, including any real content on that line.
- The AI can still misstate things, including a page number in its prose. The **Document references** list under a reply
  comes from the server, not from the model.
- The privacy scanner can mistake ordinary names for people and ask for a review.
- Background jobs live in the server process. A restart fails running jobs; upload the file again.
- DOCX and TXT have no page numbers.
- The mobile app's screens were not changed: uploading images and DOCX and the provider settings are web only.
- OpenAI, xAI, DeepSeek and Claude have only been tested against simulated servers.
