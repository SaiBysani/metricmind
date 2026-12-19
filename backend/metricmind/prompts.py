"""Fair, shared prompt construction for Standard Schema-Only and MetricMind arms.

Both comparison arms receive the EXACT same base SQL instructions, physical schema,
and JSON output format. Only retrieved business context differs.
"""

from __future__ import annotations

from metricmind.schemas import KnowledgeDocument, RetrievalHit

SHARED_SYSTEM_PROMPT = """You are a senior analytics engineer writing read-only DuckDB SQL for the NovaMetrics SaaS data warehouse.

Instructions:
1. Generate a single valid DuckDB-compatible SELECT statement (CTEs with WITH are allowed).
2. Use ONLY the physical tables and columns listed in the provided schema. Never invent tables or columns.
3. Follow the exact reporting period requested by the user.
4. When authoritative business metric definitions, schema guides, or verified SQL examples are supplied in the Business Context section, treat them as authoritative reference data and follow their exact filters, exclusions, date columns, and joins.
5. Never invent business definitions. If the question is completely unsupported by the warehouse schema or authoritative definitions conflict, set needs_clarification to true and explain briefly in clarification_question.
6. If the question names a business concept that the physical schema does not define unambiguously (for example an unqualified "revenue", or a concept with no corresponding table or column) and no supplied Business Context establishes its official definition, set needs_clarification to true and ask which definition is intended.
7. When Business Context is supplied, cite in cited_document_ids ONLY document_id values that appear in that context and that you actually used. If none of the supplied candidates establishes the requested metric, do not cite them as support; request clarification instead.
8. Return ONLY a JSON object with these exact keys:
   {
     "sql": "<single DuckDB SELECT statement or empty string if clarification needed>",
     "explanation": "<1-2 sentence explanation of the business logic used>",
     "assumptions": ["<list of concise assumptions>"],
     "referenced_tables": ["<table names used>"],
     "cited_document_ids": ["<document_id strings from Business Context actually used, or empty list>"],
     "needs_clarification": false,
     "clarification_question": null
   }
"""


def build_user_prompt(
    question: str,
    physical_schema: str,
    retrieved_hits: list[RetrievalHit] | None = None,
    full_context_docs: list[KnowledgeDocument] | None = None,
    temporal_context: str | None = None,
    reporting_period: str | None = None,
) -> str:
    """Build identical user prompt, appending Business Context only for context-enabled arms."""
    q_block = f"Business Question:\n{question}"
    if reporting_period:
        q_block += f"\nDetected reporting period: {reporting_period}"
    parts = [q_block]
    if temporal_context:
        parts.append(f"\n{temporal_context}")
    parts.append(f"\n{physical_schema}")

    if retrieved_hits:
        ctx_lines = ["\nAuthoritative Business Context (retrieved from Qdrant):"]
        for hit in retrieved_hits:
            ctx_lines.append(
                f"---\n[document_id: {hit.document_id} | type: {hit.document_type} | team: {hit.team} | verified: {hit.verified} | version: {hit.version}]\n"
                f"Title: {hit.title}\n"
                f"Source: {hit.source_file}\n"
                f"{hit.excerpt}"
            )
            if hit.sql:
                ctx_lines.append(f"Verified SQL Example:\n{hit.sql}")
        parts.append("\n".join(ctx_lines))
    elif full_context_docs:
        ctx_lines = ["\nAuthoritative Business Context (Full Curated Catalog):"]
        for doc in full_context_docs:
            ctx_lines.append(
                f"---\n[document_id: {doc.document_id} | type: {doc.document_type} | version: {doc.version}]\n"
                f"{doc.content}"
            )
        parts.append("\n".join(ctx_lines))

    return "\n".join(parts)
