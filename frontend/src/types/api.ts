export interface HealthStatus {
  qdrant_connected: boolean;
  qdrant_collection: string;
  indexed_documents: number;
  duckdb_ready: boolean;
  physical_tables: number;
  total_warehouse_rows: number;
  embedding_model_loaded: boolean;
  dense_model: string;
  sparse_model: string;
  llm_configured: boolean;
  llm_model: string;
  knowledge_version: string;
  active_verified_docs: number;
  stale_docs: number;
}

export interface RetrievalHit {
  rank: number;
  document_id: string;
  document_type: string;
  title: string;
  source_file: string;
  verified: boolean;
  status: string;
  team: string;
  domain: string;
  version: number;
  score: number;
  score_type: string;
  excerpt: string;
  sql?: string | null;
  referenced_tables: string[];
  dense_rank?: number | null;
  sparse_rank?: number | null;
  in_both_dense_and_sparse: boolean;
}

export interface ExecutionResult {
  success: boolean;
  columns: string[];
  rows: (string | number | boolean | null)[][];
  row_count: number;
  truncated: boolean;
  primary_value: string | number | boolean | null;
  formatted_answer: string;
  execution_time_ms: number;
  error?: string | null;
}

export interface AnalystArmResult {
  arm: "standard" | "metricmind";
  label: string;
  llm_available: boolean;
  sql: string;
  explanation: string;
  assumptions: string[];
  referenced_tables: string[];
  cited_document_ids: string[];
  validated_citations: string[];
  needs_clarification: boolean;
  clarification_question?: string | null;
  safety_passed: boolean;
  safety_error?: string | null;
  execution?: ExecutionResult | null;
  retrieval_method?: string | null;
  retrieval_latency_ms: number;
  generation_latency_ms: number;
  total_latency_ms: number;
  input_tokens?: number | null;
  output_tokens?: number | null;
  retrieved_documents: RetrievalHit[];
  verified_sql_count: number;
  ground_truth_match?: boolean | null;
  ground_truth_value?: string | number | null;
  error?: string | null;
}

export interface CompareResponse {
  question: string;
  timestamp: string;
  model: string;
  knowledge_version: string;
  is_replay: boolean;
  replay_warning?: string | null;
  standard: AnalystArmResult;
  metricmind: AnalystArmResult;
  numeric_difference?: number | null;
  difference_summary?: string | null;
  ground_truth_available: boolean;
  ground_truth_value?: string | number | null;
  ground_truth_explanation?: string | null;
}

export interface RetrievalCompareResponse {
  query: string;
  filters_applied: Record<string, unknown>;
  dense_latency_ms: number;
  sparse_latency_ms: number;
  hybrid_latency_ms: number;
  dense_results: RetrievalHit[];
  sparse_results: RetrievalHit[];
  hybrid_results: RetrievalHit[];
  overlap_doc_ids: string[];
}

export interface KnowledgeDocSummary {
  document_id: string;
  document_type: string;
  title: string;
  owner: string;
  team: string;
  domain: string;
  verified: boolean;
  status: string;
  version: number;
  source_file: string;
  content_hash: string;
  referenced_tables: string[];
  referenced_metrics: string[];
  stale_reason?: string | null;
  content: string;
}

export interface SyncReport {
  steps: string[];
  total_loaded: number;
  active_verified: number;
  stale_invalidated: number;
  deprecated_or_draft: number;
  upserted_points: number;
  deleted_points: number;
  knowledge_version: string;
  invalidated_queries: string[];
}

export interface ReplaySummary {
  filename: string;
  question: string;
  timestamp: string;
  model: string;
  knowledge_version: string;
  version_matches_current: boolean;
}
