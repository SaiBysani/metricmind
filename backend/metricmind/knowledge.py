"""Git-versioned business knowledge loader, validator, and stale-SQL detector."""

from __future__ import annotations

import hashlib
import re
import uuid
from pathlib import Path
from typing import Any
import yaml

from metricmind.config import get_settings
from metricmind.schemas import KnowledgeDocument

UUID_NAMESPACE = uuid.UUID("c1b5f90a-6f48-4b78-9d25-7a6e09f7d101")

ACTIVE_CUSTOMERS_V1_YAML = """metric_id: active_customers
name: Active Customers
owner: Finance
team: finance
domain: subscriptions
description: >
  Distinct external customers with an active paid subscription on the final day
  of the reporting month. Excludes free plan users, active free trials, past_due
  subscriptions, and internal NovaMetrics QA/employee accounts.
business_rules:
  - Query customer_snapshot at the month-end snapshot_date (e.g. DATE '2026-11-30' for November 2026).
  - Filter subscription_status = 'active'.
  - Filter is_paid_plan = TRUE to exclude Free tier and free trials.
  - Filter is_internal = FALSE to exclude internal QA/employee accounts.
  - Count COUNT(DISTINCT customer_id).
  - Do NOT use customers.status or customer_activity for Active Customers.
exclude_trials: true
exclude_internal_accounts: true
source_table: customer_snapshot
referenced_tables:
  - customer_snapshot
date_column: snapshot_date
grain: customer_month
verified: true
version: 1
status: active
updated_at: '2026-11-01'
aliases:
  - active paying customers
  - subscribed customers
  - current paid users
  - active paid accounts
  - active subscribers
"""

ACTIVE_CUSTOMERS_V2_YAML = """metric_id: active_customers
name: Active Customers
owner: Finance
team: finance
domain: subscriptions
description: >
  Distinct external customers with an active paid subscription on the final day
  of the reporting month who ALSO had at least one qualifying product activity
  event (dashboard_view, query_run, report_export, or api_call) in customer_activity
  during the 30-day period ending on the reporting snapshot date. Excludes free plans,
  free trials, passive login/billing_view events, and internal accounts.
business_rules:
  - Query customer_snapshot at the month-end snapshot_date (e.g. DATE '2026-11-30' for November 2026).
  - Filter cs.subscription_status = 'active', cs.is_paid_plan = TRUE, and cs.is_internal = FALSE.
  - Join customer_activity ca ON cs.customer_id = ca.customer_id.
  - Filter ca.event_date BETWEEN snapshot_date - INTERVAL 29 DAY AND snapshot_date (e.g. DATE '2026-11-01' AND DATE '2026-11-30').
  - Filter ca.event_type IN ('dashboard_view', 'query_run', 'report_export', 'api_call').
  - Count COUNT(DISTINCT cs.customer_id).
exclude_trials: true
exclude_internal_accounts: true
require_30d_product_activity: true
source_table: customer_snapshot
referenced_tables:
  - customer_snapshot
  - customer_activity
date_column: snapshot_date
grain: customer_month
verified: true
version: 2
status: active
updated_at: '2026-12-19'
aliases:
  - active paying customers
  - subscribed customers
  - current paid users
  - active engaged paying customers
"""


def deterministic_point_id(document_id: str) -> str:
    """Stable UUID5 derived from logical document_id to prevent duplicate points on reindex."""
    return str(uuid.uuid5(UUID_NAMESPACE, document_id))


def normalize_identifiers_for_sparse(text: str) -> str:
    """Preserve snake_case SQL identifiers AND append space-separated tokens for BM25 recall."""
    tokens = re.findall(r"[a-zA-Z][a-zA-Z0-9]*_[a-zA-Z0-9_]+", text)
    if not tokens:
        return text
    expanded = " ".join(sorted({t.replace("_", " ") for t in tokens}))
    return f"{text}\n{expanded}"


def compute_content_hash(payload_text: str) -> str:
    return hashlib.sha256(payload_text.encode("utf-8")).hexdigest()[:16]


def load_all_knowledge(knowledge_dir: Path | None = None) -> tuple[list[KnowledgeDocument], list[str]]:
    """Load and validate all YAML/SQL knowledge records from disk.

    Also performs version-dependency checking: if a verified SQL example depends
    on a metric whose current active version differs from metric_versions, the
    SQL example is automatically marked stale and verified=False.
    """
    settings = get_settings()
    kdir = Path(knowledge_dir) if knowledge_dir else settings.knowledge_dir
    repo_root = settings.repo_root

    docs: list[KnowledgeDocument] = []
    active_metric_versions: dict[str, int] = {}
    invalidated_queries: list[str] = []

    # 1. Load Metrics
    metrics_dir = kdir / "metrics"
    for yml_path in sorted(metrics_dir.glob("*.yml")):
        raw = yaml.safe_load(yml_path.read_text()) or {}
        mid = str(raw["metric_id"])
        doc_id = f"metric_{mid}"
        name = str(raw.get("name", mid))
        desc = str(raw.get("description", "")).strip()
        rules = [str(r) for r in raw.get("business_rules", [])]
        aliases = [str(a) for a in raw.get("aliases", [])]
        ref_tables = [str(t) for t in raw.get("referenced_tables", [])]
        src_table = str(raw.get("source_table", ""))
        if src_table and src_table not in ref_tables:
            ref_tables.insert(0, src_table)

        verified = bool(raw.get("verified", False))
        status = str(raw.get("status", "draft"))
        version = int(raw.get("version", 1))
        if verified and status == "active":
            active_metric_versions[mid] = version

        rules_block = "\n".join(f"- {r}" for r in rules) if rules else ""
        alias_str = ", ".join(aliases)
        content = (
            f"Metric: {name} (id: {mid}, version: {version})\n"
            f"Owner: {raw.get('owner', raw.get('team', ''))} | Source table: {src_table} | Date column: {raw.get('date_column', '')}\n"
            f"Description: {desc}\n"
            + (f"Aliases: {alias_str}\n" if alias_str else "")
            + (f"Business Rules:\n{rules_block}" if rules_block else "")
        ).strip()

        dense_text = f"{name}. {desc} Aliases: {alias_str}. {rules_block}".strip()
        sparse_text = normalize_identifiers_for_sparse(
            f"{mid} {name} {alias_str} {src_table} {raw.get('date_column', '')} {' '.join(ref_tables)} {desc} {rules_block}"
        )
        rel_path = str(yml_path.relative_to(repo_root)) if yml_path.is_relative_to(repo_root) else str(yml_path)

        docs.append(
            KnowledgeDocument(
                document_id=doc_id,
                point_id=deterministic_point_id(doc_id),
                document_type="metric",
                title=name,
                content=content,
                dense_text=dense_text,
                sparse_text=sparse_text,
                team=str(raw.get("team", "finance")).lower(),
                domain=str(raw.get("domain", "general")).lower(),
                owner=str(raw.get("owner", raw.get("team", ""))),
                verified=verified,
                status=status,
                version=version,
                source_file=rel_path,
                content_hash=compute_content_hash(content + f"|v{version}|{status}|{verified}"),
                referenced_tables=ref_tables,
                aliases=aliases,
                updated_at=str(raw.get("updated_at", "")),
            )
        )

    # 2. Load Schemas & Glossary Guides
    schemas_dir = kdir / "schemas"
    for yml_path in sorted(schemas_dir.glob("*.yml")):
        raw = yaml.safe_load(yml_path.read_text()) or {}
        sid = str(raw["schema_id"])
        doc_id = sid if sid.startswith("schema_") or sid.startswith("glossary_") or sid.startswith("note_") else f"schema_{sid}"
        title = str(raw.get("title", sid))
        desc = str(raw.get("description", "")).strip()
        cols = [str(c) for c in raw.get("columns", [])]
        ref_tables = [str(t) for t in raw.get("referenced_tables", [])]
        cols_block = "\n".join(f"- {c}" for c in cols) if cols else ""

        content = (
            f"{title}\n"
            f"Tables: {', '.join(ref_tables)}\n"
            f"Description: {desc}"
            + (f"\nColumns:\n{cols_block}" if cols_block else "")
        ).strip()

        dense_text = f"{title}. {desc} Columns: {'; '.join(cols)}".strip()
        sparse_text = normalize_identifiers_for_sparse(f"{sid} {title} {' '.join(ref_tables)} {desc} {' '.join(cols)}")
        rel_path = str(yml_path.relative_to(repo_root)) if yml_path.is_relative_to(repo_root) else str(yml_path)

        docs.append(
            KnowledgeDocument(
                document_id=doc_id,
                point_id=deterministic_point_id(doc_id),
                document_type="schema",
                title=title,
                content=content,
                dense_text=dense_text,
                sparse_text=sparse_text,
                team=str(raw.get("team", "data")).lower(),
                domain=str(raw.get("domain", "schema")).lower(),
                owner=str(raw.get("team", "data")).title(),
                verified=bool(raw.get("verified", False)),
                status=str(raw.get("status", "draft")),
                version=int(raw.get("version", 1)),
                source_file=rel_path,
                content_hash=compute_content_hash(content),
                referenced_tables=ref_tables,
                updated_at=str(raw.get("updated_at", "")),
            )
        )

    # 3. Load Verified SQL Examples + Invalidate Stale Examples
    vq_meta_path = kdir / "metadata" / "verified_queries.yml"
    if vq_meta_path.exists():
        meta = yaml.safe_load(vq_meta_path.read_text()) or {}
        for entry in meta.get("verified_queries", []):
            qid = str(entry["query_id"])
            sql_file_rel = str(entry["sql_file"])
            sql_path = repo_root / sql_file_rel
            sql_text = sql_path.read_text().strip() if sql_path.exists() else ""

            verified = bool(entry.get("verified", False))
            status = str(entry.get("status", "draft"))
            metric_versions = {str(k): int(v) for k, v in (entry.get("metric_versions") or {}).items()}
            stale_reason: str | None = None

            if verified and status == "active":
                for dep_metric, dep_ver in metric_versions.items():
                    current_ver = active_metric_versions.get(dep_metric)
                    if current_ver is not None and current_ver != dep_ver:
                        verified = False
                        status = "stale"
                        stale_reason = (
                            f"Invalidated: depends on {dep_metric} v{dep_ver}, "
                            f"but active definition is now v{current_ver}."
                        )
                        invalidated_queries.append(qid)
                        break

            title = str(entry.get("title", qid))
            question = str(entry.get("question", ""))
            desc = str(entry.get("description", ""))
            ref_tables = [str(t) for t in entry.get("referenced_tables", [])]
            ref_metrics = [str(m) for m in entry.get("referenced_metrics", [])]

            content = (
                f"Verified SQL Example: {title}\n"
                f"Question: {question}\n"
                f"Description: {desc}\n"
                f"Referenced Metrics: {', '.join(ref_metrics)} | Tables: {', '.join(ref_tables)}\n"
                f"SQL:\n{sql_text}"
            ).strip()

            dense_text = f"{title}. {question} {desc} Metrics: {', '.join(ref_metrics)}.".strip()
            sparse_text = normalize_identifiers_for_sparse(
                f"{qid} {title} {question} {desc} {' '.join(ref_metrics)} {' '.join(ref_tables)} {sql_text}"
            )

            docs.append(
                KnowledgeDocument(
                    document_id=qid,
                    point_id=deterministic_point_id(qid),
                    document_type="verified_sql",
                    title=title,
                    content=content,
                    dense_text=dense_text,
                    sparse_text=sparse_text,
                    team=str(entry.get("team", "finance")).lower(),
                    domain=str(entry.get("domain", "general")).lower(),
                    owner=str(entry.get("owner", "")),
                    verified=verified,
                    status=status,
                    version=1,
                    source_file=sql_file_rel,
                    content_hash=compute_content_hash(content + f"|{status}|{verified}"),
                    referenced_tables=ref_tables,
                    referenced_metrics=ref_metrics,
                    metric_versions=metric_versions,
                    sql=sql_text,
                    updated_at=str(entry.get("verified_at", "")),
                    stale_reason=stale_reason,
                )
            )

    return docs, invalidated_queries


def compute_knowledge_version(docs: list[KnowledgeDocument]) -> str:
    """Short deterministic fingerprint of the entire knowledge corpus."""
    h = hashlib.sha256()
    for d in sorted(docs, key=lambda x: x.document_id):
        h.update(f"{d.document_id}:{d.content_hash}|".encode("utf-8"))
    return h.hexdigest()[:12]


def validate_metric_yaml(yaml_content: str) -> dict[str, Any]:
    parsed = yaml.safe_load(yaml_content)
    if not isinstance(parsed, dict):
        raise ValueError("Metric YAML must parse to a key-value mapping.")
    required = ["metric_id", "name", "description", "source_table", "version", "status", "verified"]
    missing = [k for k in required if k not in parsed]
    if missing:
        raise ValueError(f"Missing required metric fields: {', '.join(missing)}")
    if not isinstance(parsed["version"], int) or parsed["version"] < 1:
        raise ValueError("Metric version must be a positive integer.")
    return parsed
