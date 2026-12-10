-- Document intelligence: more file types, processing progress, and how each page was read. Additive only: no row is
-- changed or removed; the file_type rule is widened.
ALTER TABLE rag_documents DROP CONSTRAINT IF EXISTS rag_documents_file_type_check;
ALTER TABLE rag_documents ADD CONSTRAINT rag_documents_file_type_check
    CHECK (file_type IN ('pdf', 'txt', 'docx', 'png', 'jpg', 'webp'));

ALTER TABLE rag_documents
    ADD COLUMN stage          text,                              -- processing step; NULL for documents from before
    ADD COLUMN progress_done  integer NOT NULL DEFAULT 0,
    ADD COLUMN progress_total integer NOT NULL DEFAULT 0,
    ADD COLUMN doc_info       jsonb   NOT NULL DEFAULT '{}'::jsonb;  -- file metadata and page counts, no body text

ALTER TABLE rag_document_pages
    ADD COLUMN method     text NOT NULL DEFAULT 'native',        -- native | ocr | none | failed
    ADD COLUMN confidence real,                                  -- OCR word confidence 0-100
    ADD COLUMN error_code text;
