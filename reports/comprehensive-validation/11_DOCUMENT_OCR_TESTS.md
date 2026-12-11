# 11. Documents and OCR

Date 2026-12-11. Tesseract 5.4.0 (English only on this machine). `harness/test_audit_documents.py` (real parsing and OCR,
in-memory store, fake embeddings), `harness/test_audit_security.py` (upload validation), existing PostgreSQL suites, and the
live test in report 08.

## OCR accuracy against known text

Accuracy = 1 − edit distance ÷ length of the true text. Confidence is Tesseract's own score and is **not** accuracy.
Samples are four lines of clean, computer-rendered English.

| Sample | Character accuracy | Tesseract confidence |
|---|---|---|
| PNG, JPG, JPEG, WEBP, scanned PDF | 100% | 95.8–96.1 |
| rotated 90°, 180°; skewed 4° | 100% | 95.9 |
| blur plus noise; quarter resolution | 100% | 96.1 |
| sixth resolution | 100% | 93.5 |
| fifth resolution, strong blur | 99.1% | 89.6 |

These samples are too easy to say anything about **photographs, handwriting, tables, columns or other languages**. Do not
quote them as an OCR accuracy for the product.

## Handling (all pass)

TXT, DOCX with a table, 3-page PDF (exact text and page numbers); mixed native/scanned PDF; blank page marked as such; blank
image refused (`document_no_text`); 200-page PDF in 2.6 s; 301 pages refused; cancel, delete and re-upload; damaged and
password-protected files refused; renamed executables refused; DOCX zip bomb refused; path-traversal filenames reduced to a
plain name.

## Questions over documents

Page-specific, scanned-page, "page N", unsupported and two-document questions were run against real Gemini: see report 08.

## Defects

- **BUG-004 (fixed):** the per-page OCR time limit could be overrun, so a page that should have failed returned text. This was
  the one failing test reported in the paper's test run.
- **BUG-007 (open):** one instruction-like sentence removes the whole passage it is in.

## Not tested

Mixed-language and non-English OCR (language packs not installed); real photographs; large files near the byte limit with
heavy OCR.
