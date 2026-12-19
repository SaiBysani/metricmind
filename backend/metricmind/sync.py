"""Idempotent Git-to-Qdrant knowledge synchronization CLI and service."""

from __future__ import annotations

import argparse
from pathlib import Path

from metricmind.config import get_settings
from metricmind.knowledge import (
    ACTIVE_CUSTOMERS_V1_YAML,
    compute_knowledge_version,
    load_all_knowledge,
)
from metricmind.qdrant_store import ensure_collection, get_qdrant_client, upsert_documents
from metricmind.schemas import SyncReport


def sync_knowledge(
    recreate: bool = False,
    knowledge_dir: Path | None = None,
) -> SyncReport:
    """Synchronize Git-versioned YAML/SQL knowledge files into Qdrant."""
    steps: list[str] = []
    docs, invalidated_queries = load_all_knowledge(knowledge_dir)
    steps.append(f"Knowledge validated ({len(docs)} logical documents loaded from Git files)")

    qc = get_qdrant_client()
    ensure_collection(client=qc, recreate=recreate)

    upserted, deleted = upsert_documents(docs, client=qc)
    if upserted > 0:
        steps.append(f"Embedding regenerated (dense MiniLM + sparse BM25 for {upserted} changed points)")
        steps.append(f"Qdrant point updated ({upserted} upserted, {deleted} removed)")
    else:
        steps.append(f"Qdrant index already up to date ({deleted} removed)")

    if invalidated_queries:
        steps.append(
            f"Dependent SQL verification invalidated ({len(invalidated_queries)} stale queries excluded: {', '.join(invalidated_queries)})"
        )
    else:
        steps.append("All active verified SQL dependencies match current metric versions")

    steps.append("Ready to query")

    active_verified = sum(1 for d in docs if d.verified and d.status == "active")
    stale_count = sum(1 for d in docs if d.status == "stale")
    other_count = len(docs) - active_verified - stale_count

    return SyncReport(
        steps=steps,
        total_loaded=len(docs),
        active_verified=active_verified,
        stale_invalidated=stale_count,
        deprecated_or_draft=other_count,
        upserted_points=upserted,
        deleted_points=deleted,
        knowledge_version=compute_knowledge_version(docs),
        invalidated_queries=invalidated_queries,
    )


def restore_active_customers_v1() -> Path:
    settings = get_settings()
    target = settings.knowledge_dir / "metrics" / "active_customers.yml"
    target.write_text(ACTIVE_CUSTOMERS_V1_YAML.strip() + "\n")
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description="Synchronize MetricMind knowledge into Qdrant.")
    parser.add_argument("--recreate", action="store_true", help="Drop and recreate the Qdrant collection.")
    parser.add_argument("--restore-demo", action="store_true", help="Restore active_customers.yml to Version 1.")
    args = parser.parse_args()

    if args.restore_demo:
        path = restore_active_customers_v1()
        print(f"Restored {path} to Version 1.")

    report = sync_knowledge(recreate=args.recreate)
    for s in report.steps:
        print(f"  [ok] {s}")
    print(
        f"Summary: total={report.total_loaded}, active_verified={report.active_verified}, "
        f"stale={report.stale_invalidated}, deprecated/draft={report.deprecated_or_draft}, "
        f"version={report.knowledge_version}"
    )


if __name__ == "__main__":
    main()
