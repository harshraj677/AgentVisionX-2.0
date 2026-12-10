import type { PromptSource, ResponseMetadata, RoutingPolicy } from '@/types/chat';

export interface DocumentInfo {
  id: string;
  filename: string;
  file_type: 'pdf' | 'txt' | 'docx' | 'png' | 'jpg' | 'webp';
  size_bytes: number;
  page_count: number | null;
  char_count: number | null;
  status: 'processing' | 'needs_review' | 'ready' | 'failed';
  error_code: string | null;
  /** Category names and counts only; never document text. */
  privacy: {
    required_action: 'none' | 'confirm' | 'redact';
    decision: 'none' | 'not_required' | 'confirmed' | 'redacted';
    categories: Record<string, number>;
  };
  embedding_model: string | null;
  chunk_count: number;
  uploaded_at: string | null;
  processed_at: string | null;
  /** Processing step and page progress of a background upload. */
  stage?: string | null;
  progress?: { done: number; total: number };
  /** Page numbers read with OCR, and pages that could not be read. */
  ocr_pages?: number[];
  failed_pages?: { page: number | null; code: string | null }[];
  metadata?: Record<string, string | number>;
  /** Questions can be asked about it. */
  usable?: boolean;
}

export interface AskDocumentsRequest {
  question: string;
  document_ids: string[];
  top_k?: number;
  routing_policy?: RoutingPolicy;
  model?: string;
  privacy_ack: boolean;
  prompt_source?: PromptSource;
}

export interface DocumentPassage {
  ref: string; // "D1"
  document_id: string;
  filename: string;
  chunk_id: string;
  chunk_index: number;
  page_number: number | null;
  similarity: number;
  /** Null if the response privacy policy withheld it. */
  excerpt: string | null;
  flags: string[];
  cited: boolean;
  extraction_method?: 'native' | 'ocr' | 'none' | 'failed';
}

export interface AskDocumentsResponse {
  answer: string;
  /** 'cited' = references retrieved passages. It does NOT mean every claim was verified. */
  evidence_status: 'cited' | 'uncited' | 'insufficient_evidence';
  passages: DocumentPassage[];
  invalid_citations_removed: number;
  unverified_links_removed: number;
  metadata: ResponseMetadata;
}

export interface DocumentPageResult {
  page_number: number | null;
  method: 'native' | 'ocr' | 'none' | 'failed';
  confidence: number | null;
  error_code: string | null;
  text: string;
}

export interface DocumentPages {
  document_id: string;
  filename: string;
  total: number;
  offset: number;
  pages: DocumentPageResult[];
}

export type DocumentReference = Pick<DocumentPassage, 'ref' | 'document_id' | 'filename' | 'page_number' | 'extraction_method' | 'excerpt' | 'flags' | 'cited'>;

/** What an agents execution read from the attached documents. */
export interface DocumentReferences {
  documents: { id: string; filename: string; page_count: number | null }[];
  selection: string;
  /** False when only part of the documents was read. */
  complete: boolean;
  evidence_status: AskDocumentsResponse['evidence_status'];
  invalid_citations_removed: number;
  passages: DocumentReference[];
}
