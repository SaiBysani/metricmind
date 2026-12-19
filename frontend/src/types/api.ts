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
  admin_protection_enabled?: boolean;
  read_only_public?: boolean;
  demo_write_enabled?: boolean;
  compare_rate_limit_per_min?: number;
  query_normalization_enabled?: boolean;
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
  outcome?: Outcome | null;
  formatted_answer?: string | null;
  value_unit?: string | null;
  cited_documents?: { document_id: string; title: string; document_type: string; source_file: string }[];
  invalid_cited_document_ids?: string[];
  business_rules?: BusinessRulesResult | null;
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
  query_understanding?: QueryUnderstanding | null;
  retrieval_queries?: {
    normalization_enabled: boolean;
    scope: string;
    metric_query: string;
    schema_query: string;
    sql_query: string;
    applied: boolean;
  } | null;
  temporal_coverage?: { start_date: string; end_date: string; reference_date: string } | null;
  why_answers_differ?: WhyAnswersDifferData | null;
  replay_recorded_at?: string | null;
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
  query_understanding?: QueryUnderstanding | null;
  normalization_applied?: boolean;
  retrieval_query?: string | null;
  raw_results?: { dense: RetrievalHit[]; sparse: RetrievalHit[]; hybrid: RetrievalHit[] } | null;
  rank_changes?: { dense: RankChange[]; sparse: RankChange[]; hybrid: RankChange[] } | null;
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

// ---- V2 additions ----
export type OutcomeStatus =
  | "CORRECT"
  | "INCORRECT"
  | "CLARIFICATION_REQUESTED"
  | "GENERATION_ERROR"
  | "VALIDATION_ERROR"
  | "EXECUTION_ERROR"
  | "EXECUTED_UNVERIFIED"
  | "RETRIEVAL_ERROR"
  | "LLM_NOT_CONFIGURED";

export interface Outcome {
  status: OutcomeStatus;
  match_type?: string;
  match_evaluation?: { absolute_diff?: number | null; accepted_tolerance?: number | null; tolerance_rule?: string; reason?: string } | null;
  sql_generated: boolean;
  validation_attempted: boolean;
  execution_attempted: boolean;
  execution_success: boolean;
  ground_truth_available: boolean;
  answer_correct: boolean | null;
  clarification: boolean;
  clarification_question?: string | null;
  error?: string | null;
  failure_reason?: string | null;
  reason?: string | null;
  actual_value?: unknown;
}

export type RuleStatus = "satisfied" | "missing" | "conflicting" | "unknown" | "not_applicable";

export interface BusinessRule {
  rule_id: string;
  label: string;
  status: RuleStatus;
  evidence?: string | null;
  table?: string | null;
  column?: string | null;
  source_file: string;
  metric_version: number;
}

export interface BusinessRulesResult {
  metric_id: string | null;
  version: number | null;
  rules: BusinessRule[];
  note?: string | null;
}

export interface QueryUnderstanding {
  original_question: string;
  normalized_query: string;
  reporting_period: string | null;
  start_date: string | null;
  end_date_exclusive: string | null;
  month_end: string | null;
  was_normalized: boolean;
  preserved_temporal_terms: string[];
  reason?: string;
}

export interface WhyAnswersDifferData {
  case: string;
  headline: string;
  summary?: string | null;
  unit: string;
  standard_answer: string | null;
  metricmind_answer: string | null;
  difference: {
    absolute: number | null;
    absolute_formatted: string;
    relative_pct: number | null;
    relative_formatted: string;
    unit: string;
    reference?: string;
  } | null;
  ground_truth_formatted: string | null;
  metric: { metric_id: string; version: number } | null;
  official_definition: string | null;
  definition_source: string | null;
  checklist: {
    rule_id: string;
    label: string;
    source_file: string;
    metric_version: number;
    standard: { status: RuleStatus; evidence?: string | null };
    metricmind: { status: RuleStatus; evidence?: string | null };
  }[];
  checklist_note?: string | null;
  retrieved_candidate_ids: string[];
  cited_document_ids: string[];
  invalid_cited_document_ids: string[];
  support_note?: string | null;
}

export interface RankChange {
  document_id: string;
  raw_rank: number | null;
  normalized_rank: number | null;
  change: "improved" | "degraded" | "unchanged" | "entered" | "dropped";
}
