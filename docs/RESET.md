# Reset Instructions & Honest Limitations

## Resetting MetricMind Before the Interview
Run a single command from `/workspace/metricmind`:
```bash
make reset
```
This restores `knowledge/metrics/active_customers.yml` to Version 1, deterministically regenerates `data/novametrics.duckdb` (`seed=42`), and recreates & reindexes the `metricmind_knowledge` Qdrant collection (117 points: 102 active verified, 15 deprecated/draft).

To verify everything is green before presenting:
```bash
curl http://127.0.0.1:6333/readyz
curl http://127.0.0.1:8000/api/health
make test
```

## Honest Limitations & Remaining Risks
1. **Synthetic dataset**: NovaMetrics (16 tables, 840,523 rows) is deterministically generated and cleaner than messy multi-decade enterprise warehouses.
2. **Small exploratory evaluation**: 18 held-out questions demonstrate retrieval trade-offs cleanly but do not support broad statistical claims across all domains.
3. **Small-catalog context window trade-off**: At 117 documents, full-context prompting (Condition B: 94.4%, 9,902 tokens) slightly edges out Hybrid RRF + Verified SQL (Condition F: 88.9%, 2,034 tokens). Qdrant's decisive advantage appears as catalogs scale past prompt limits and require strict metadata governance.
4. **LLM variability & temporal grounding**: Even with `temperature=0.0` and exact context, LLMs can drift on unspecified date cutoffs (observed in `eval_04_trial_conversion_all`).
5. **Prototype SQL safety boundaries**: `sqlglot` AST validation + read-only DuckDB prevents accidental writes and external file reads, but is not a hardened multi-tenant production sandbox or RBAC engine.
6. **Embedding model limitations**: `all-MiniLM-L6-v2` is fast and local (384-dim) but weaker on exact domain jargon than larger or domain-tuned models (which is why combining it with BM25 in Qdrant is essential).
