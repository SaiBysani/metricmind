"""Pydantic data models for MetricMind."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class KnowledgeDocument(BaseModel):
    document_id: str
    point_id: str
    document_type: Literal["metric", "schema", "verified_sql"]
    title: str
    content: str
    dense_text: str
    sparse_text: str
    team: str
    domain: str
    owner: str = ""
    verified: bool
    status: str  # active, deprecated, draft, stale
    version: int = 1
    source_file: str
    content_hash: str
    referenced_tables: list[str] = Field(default_factory=list)
    referenced_metrics: list[str] = Field(default_factory=list)
    metric_versions: dict[str, int] = Field(default_factory=dict)
    aliases: list[str] = Field(default_factory=list)
    sql: str | None = None
    updated_at: str = ""
    stale_reason: str | None = None


class RetrievalFilter(BaseModel):
    verified_only: bool = True
    active_only: bool = True
    team: str | None = None
    domain: str | None = None
    document_types: list[str] | None = None


class RetrievalHit(BaseModel):
    rank: int
    document_id: str
    document_type: str
    title: str
    source_file: str
    verified: bool
    status: str
    team: str
    domain: str
    version: int = 1
    score: float
    score_type: str  # "cosine", "bm25", "rrf"
    excerpt: str
    sql: str | None = None
    referenced_tables: list[str] = Field(default_factory=list)
    dense_rank: int | None = None
    sparse_rank: int | None = None
    in_both_dense_and_sparse: bool = False


class RetrievalCompareRequest(BaseModel):
    query: str
    top_k: int = Field(default=5, ge=1, le=20)
    dense_limit: int = Field(default=20, ge=5, le=50)
    sparse_limit: int = Field(default=20, ge=5, le=50)
    verified_only: bool = True
    active_only: bool = True
    team: str | None = None
    document_type: str | None = None
    normalize_query: bool = False


class RetrievalCompareResponse(BaseModel):
    query: str
    filters_applied: dict[str, Any]
    dense_latency_ms: float
    sparse_latency_ms: float
    hybrid_latency_ms: float
    dense_results: list[RetrievalHit]
    sparse_results: list[RetrievalHit]
    hybrid_results: list[RetrievalHit]
    overlap_doc_ids: list[str]
    # V2: raw vs normalized comparison
    query_understanding: dict[str, Any] | None = None
    normalization_applied: bool = False
    retrieval_query: str | None = None
    raw_results: dict[str, list[RetrievalHit]] | None = None
    rank_changes: dict[str, list[dict[str, Any]]] | None = None


class GeneratedSQLOutput(BaseModel):
    sql: str = ""
    explanation: str = ""
    assumptions: list[str] = Field(default_factory=list)
    referenced_tables: list[str] = Field(default_factory=list)
    cited_document_ids: list[str] = Field(default_factory=list)
    needs_clarification: bool = False
    clarification_question: str | None = None


class ExecutionResult(BaseModel):
    success: bool
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    primary_value: Any = None
    formatted_answer: str = ""
    execution_time_ms: float = 0.0
    error: str | None = None


class AnalystArmResult(BaseModel):
    arm: Literal["standard", "metricmind"]
    label: str
    llm_available: bool = True
    sql: str = ""
    explanation: str = ""
    assumptions: list[str] = Field(default_factory=list)
    referenced_tables: list[str] = Field(default_factory=list)
    cited_document_ids: list[str] = Field(default_factory=list)
    validated_citations: list[str] = Field(default_factory=list)
    needs_clarification: bool = False
    clarification_question: str | None = None
    safety_passed: bool = False
    safety_error: str | None = None
    execution: ExecutionResult | None = None
    retrieval_method: str | None = None
    retrieval_latency_ms: float = 0.0
    generation_latency_ms: float = 0.0
    total_latency_ms: float = 0.0
    input_tokens: int | None = None
    output_tokens: int | None = None
    retrieved_documents: list[RetrievalHit] = Field(default_factory=list)
    verified_sql_count: int = 0
    ground_truth_match: bool | None = None
    ground_truth_value: Any = None
    error: str | None = None
    # V2 structured outcome (explicit enum; see outcomes.py)
    outcome: dict[str, Any] | None = None
    formatted_answer: str | None = None
    value_unit: str | None = None
    cited_documents: list[dict[str, Any]] = Field(default_factory=list)
    invalid_cited_document_ids: list[str] = Field(default_factory=list)
    business_rules: dict[str, Any] | None = None


class CompareRequest(BaseModel):
    question: str
    top_k: int = Field(default=6, ge=1, le=15)
    save_replay: bool = False
    normalize_query: bool | None = None


class CompareResponse(BaseModel):
    question: str
    timestamp: str
    model: str
    knowledge_version: str
    is_replay: bool = False
    replay_warning: str | None = None
    standard: AnalystArmResult
    metricmind: AnalystArmResult
    numeric_difference: float | None = None
    difference_summary: str | None = None
    ground_truth_available: bool = False
    ground_truth_value: Any = None
    ground_truth_explanation: str | None = None
    # V2 additions
    query_understanding: dict[str, Any] | None = None
    retrieval_queries: dict[str, Any] | None = None
    temporal_coverage: dict[str, Any] | None = None
    temporal_validation: dict[str, Any] | None = None
    why_answers_differ: dict[str, Any] | None = None
    replay_recorded_at: str | None = None


class SyncReport(BaseModel):
    steps: list[str]
    total_loaded: int
    active_verified: int
    stale_invalidated: int
    deprecated_or_draft: int
    upserted_points: int
    deleted_points: int
    knowledge_version: str
    invalidated_queries: list[str] = Field(default_factory=list)


class MetricUpdateRequest(BaseModel):
    yaml_content: str
