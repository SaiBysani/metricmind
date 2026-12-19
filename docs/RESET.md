# Resetting the Local Demo & Known Limitations

## Resetting MetricMind to Clean Default State

Run a single command from the repository root:

```bash
make reset
```

This performs three deterministic steps:
1. Restores `knowledge/metrics/active_customers.yml` to **Version 1** (and resets any stale downstream verified SQL queries).
2. Deterministically regenerates `data/novametrics.duckdb` using `DATASET_SEED=42` (16 tables, 840,523 rows).
3. Recreates and reindexes the `metricmind_knowledge` Qdrant collection (**117 points**: 102 active verified documents + 15 deprecated/draft distractors).

Verify everything is healthy:

```bash
curl http://127.0.0.1:6333/readyz
curl http://127.0.0.1:8000/api/health
make test
```

## Honest Limitations

1. **Synthetic warehouse**: NovaMetrics (16 tables, 840,523 rows) is deterministically generated and cleaner than real enterprise warehouses with legacy naming debt and undocumented ETL quirks.
2. **Regression & temporal-transfer benchmark scope**: 17 of the 18 evaluation questions have a verified SQL example for the same metric in an earlier reporting period (September 2026 or Q3 2026). Scoring 18/18 on Conditions F and H demonstrates reliable temporal transfer in this run, not 100% accuracy on arbitrary unseen business metrics.
3. **Small-catalog context window**: At 117 documents (~10.7K tokens), Full Catalog prompting (Condition B) still fits in a modern context window (scoring 16/18 in V2.1 at 3.8x the token cost of retrieval). Qdrant's decisive necessity emerges as catalogs scale to thousands of metrics, tables, and team-scoped SQL examples.
4. **Embedding model trade-offs**: `sentence-transformers/all-MiniLM-L6-v2` (384-dim) runs locally in milliseconds with zero API cost, but benefits significantly from Qdrant's BM25 sparse fusion for exact snake_case columns and finance acronyms.
5. **Prototype SQL safety boundary**: `sqlglot` AST validation plus read-only DuckDB prevents accidental writes and external file reads, but production deployments should add container isolation, warehouse RBAC, and query-cost limits.
