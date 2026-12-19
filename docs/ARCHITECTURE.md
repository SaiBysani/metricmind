# MetricMind Architecture & Retrieval Design

## 1. End-to-End Pipeline
1. **Git Knowledge Layer (`knowledge/`)**: 117 YAML/SQL documents (38 metrics, 56 schemas/guides, 23 SQL examples, including 15 deprecated/draft distractors).
2. **Deterministic Ingestion (`knowledge.py`, `sync.py`)**:
   - Stable `uuid5` point IDs prevent duplicates across repeated syncs.
   - SHA-256 content hashes skip unchanged points during incremental reindexing.
   - Version dependency checks automatically flip verified SQL examples to `status="stale"` and `verified=False` when an upstream metric version increments.
3. **Dual Embeddings (`embeddings.py`)**:
   - **Dense**: `sentence-transformers/all-MiniLM-L6-v2` (384-dim, Cosine similarity) over semantic descriptions and aliases.
   - **Sparse**: `Qdrant/bm25` over snake_case-preserved + space-normalized identifiers. Qdrant applies corpus IDF server-side via `SparseVectorParams(modifier=models.Modifier.IDF)` so IDF is never double-applied.
4. **Qdrant Storage & Filtering (`qdrant_store.py`, `retrieval.py`)**:
   - Collection `metricmind_knowledge` with named vectors `dense` and `sparse`.
   - Payload indexes on `document_type`, `team`, `domain`, `verified`, `status`.
   - Native `query_points` with two `Prefetch` branches (dense limit=20, sparse limit=20) sharing identical metadata filters, fused via `FusionQuery(fusion=Fusion.RRF)`.
   - **Type-balanced analyst retrieval vs single fused ranking**: In Retrieval Explorer, a single fused RRF query ranks all document types together. In the AI Analyst, `retrieve_for_analyst` runs filtered hybrid RRF per `document_type` (`metric`, `schema`, `verified_sql`) under a fixed context budget so the LLM reliably receives definitions, table rules, and SQL examples without one type crowding out another.
5. **Fair Comparison & SQL Safety (`prompts.py`, `sql_validator.py`, `sql_executor.py`)**:
   - Both comparison arms share the exact same system prompt, model (`gpt-4o-mini`, `temperature=0.0`), physical schema, and DuckDB execution path.
   - Defense-in-depth SQL validation uses `sqlglot` (DuckDB dialect) to enforce a single read-only `SELECT` statement, allowlist only the 16 physical tables (recognizing CTE aliases), and block DDL/DML/COPY/ATTACH/INSTALL/LOAD/PRAGMA and external file/network functions.
   - DuckDB runs with `read_only=True`, `enable_external_access=false`, `memory_limit='512MB'`, and a 500-row cap.
   - *Security boundary note*: This is a developer prototype, not a multi-tenant production SQL sandbox; production deployments should enforce OS-level container isolation, warehouse RBAC, and query-cost governance.
