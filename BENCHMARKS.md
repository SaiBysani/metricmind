# Can Better Retrieval Make AI-Generated SQL More Accurate? An Experiment With Eight Retrieval Strategies

> **Latest Run (V2.1):** `evaluation/results/v2_1/benchmark_v2_1_full_20261219_212016.json`  
> **Preserved Historical Runs:** `evaluation/results/v1_original/` · `evaluation/results/v2_corrected/`  
> **Model:** `gpt-4o-mini` (`temperature=0.0`) · **Knowledge Version:** `e8f15abcabac` (117 docs, `active_customers` v1) · **Dataset:** NovaMetrics synthetic warehouse (`seed=42`)

---

## 1. Research Questions

1. **Does physical schema alone suffice for business-metric Text-to-SQL?** How often does a schema-only LLM produce valid, executable SQL that silently returns the wrong business number?
2. **How do Dense, BM25 Sparse, and Qdrant Hybrid RRF compare** when retrieving business metric definitions, schema guides, and verified SQL examples?
3. **What is the impact of strict metadata pre-filtering** (`status = "active"`, `verified = true`) when a knowledge catalog contains deprecated definitions and unverified drafts?
4. **How much accuracy comes from verified SQL examples** versus metric definitions and schema guides alone?
5. **Can focused hybrid retrieval match or beat stuffing the entire knowledge catalog into the prompt** while dramatically reducing token usage?
6. **Does stripping reporting dates before retrieval (query normalization)** improve retrieval accuracy and rank stability across reporting periods, and does it affect BM25, Dense, and Hybrid RRF differently?

---

## 2. Experimental Methodology

### Dataset & Knowledge Corpus
- **Warehouse (`data/novametrics.duckdb`):** Deterministically generated synthetic B2B SaaS warehouse (`DATASET_SEED=42`) with **16 physical tables** and **840,523 rows** spanning `2025-01-01` through `2026-12-31` (`customer_snapshot`, `customers`, `subscriptions`, `subscription_history`, `finance_revenue`, `invoices`, `payments`, `refunds`, `trial_users`, `customer_activity`, `product_events`, `plan_changes`, `customer_plans`, `marketing_leads`, `employees`, `legacy_customers`).
- **Business Knowledge Catalog (`knowledge/`):** **117 Git-versioned documents** indexed in a single Qdrant collection (`metricmind_knowledge`):
  - **102 active, verified documents:** 30 active metric definitions, 52 schema/glossary/note guides, and 20 verified SQL examples (16 for September 2026, 1 for Q3 2026, plus segment/plan breakdowns).
  - **15 untrusted distractors:** deprecated 2024 metric definitions, unverified drafts, and legacy SQL shortcuts (`status = "deprecated" | "draft"` or `verified = false`).
- **Evaluation Suite (`evaluation/questions.yml`):** **18 evaluation questions** (a regression / temporal-transfer suite: 17 of 18 have an earlier-period verified SQL example; see Section 10) targeting later reporting periods (primarily October/November 2026 and full-dataset trial conversion), covering active customers, revenue recognition, MRR/expansion, churn/retention, refunds, ARPPC, trial conversion, exact column lookups, and paraphrased business intents.

### Model & Retrieval Configurations
| Component | Configuration |
| :--- | :--- |
| **LLM** | `gpt-4o-mini`, `temperature=0.0`, JSON structured output |
| **Dense Embeddings** | FastEmbed `sentence-transformers/all-MiniLM-L6-v2` (384-dim, Cosine) |
| **Sparse Embeddings** | FastEmbed `Qdrant/bm25` with server-side `Modifier.IDF` in Qdrant |
| **Fusion** | Qdrant native `Prefetch` (limit=20 dense, limit=20 sparse) + `FusionQuery(Fusion.RRF)` |
| **Metadata Pre-Filtering** | Indexed payload filters: `status = "active"`, `verified = true`, scoped by `document_type` |
| **Shared Prompt Fairness** | Every condition (A–H) receives the exact same system prompt, physical schema, DuckDB-validated reporting-period payload (`temporal_context.py`), and SQL validation/execution path. |

### Eight Experimental Conditions (A–H)
| ID | Condition | Context Provided to LLM |
| :---: | :--- | :--- |
| **A** | Physical Schema Only | Physical DuckDB tables & columns only (no Qdrant retrieval) |
| **B** | Full Curated Catalog | All 102 active verified documents stuffed directly into the prompt (no retrieval) |
| **C** | BM25 Sparse Retrieval | Top-K metrics + schemas via Qdrant `Qdrant/bm25` sparse search (no verified SQL) |
| **D** | Dense Retrieval | Top-K metrics + schemas via Qdrant `all-MiniLM-L6-v2` dense search (no verified SQL) |
| **E** | Raw Hybrid RRF (Metrics + Schemas) | Top-K metrics + schemas via Qdrant native RRF on raw question |
| **F** | Raw Hybrid RRF + Verified SQL | Condition E + top verified SQL examples via Qdrant native RRF |
| **G** | Normalized Hybrid RRF (Metrics + Schemas) | Condition E with reporting-date normalization on metric-definition retrieval |
| **H** | Normalized Hybrid RRF + Verified SQL | Condition F with reporting-date normalization on metric-definition retrieval |

---

## 3. Evaluation Metrics & Formulas

All denominators include **every question in the evaluation set (N = 18)** — clarifications, validation failures, and SQL execution errors are never excluded from accuracy denominators.

- **End-to-End Accuracy:** `(Exact Matches + Valid Tolerance Matches) / 18`
- **Silent Wrong Answer:** SQL executed cleanly and returned a numeric answer, but the number violates ground truth (the most dangerous BI failure mode).
- **Recall@K:** Average fraction of expected reference documents retrieved in the top-K set per question.
- **MRR (Mean Reciprocal Rank):** `(1 / N) * sum(1 / rank_i)` where `rank_i` is the first rank of any expected document.
- **Untrusted Leakage (per doc / per query):** Fraction of retrieved documents (or queries) containing any `status != "active"` or `verified = false` document.

### V2.1 Strict Metric-Specific Answer Verification (`outcomes.py`)
Following our audit of V2 (Section 6), V2.1 replaced loose relative tolerance with transparent, metric-specific rules:
- **Integer counts:** Exact match only (`abs_tol = 0`).
- **Currency:** 2-decimal reporting precision (`EXACT_MATCH` at `diff == 0`; `TOLERANCE_MATCH` only for `0 < abs_diff <= $0.01`).
- **Percentages:** 2-decimal reporting precision (`EXACT_MATCH` at `diff == 0`; `TOLERANCE_MATCH` only for `0 < abs_diff <= 0.005 pp`).
- **Semantic Mismatch Guard:** Even if a number lands close to ground truth, `sqlglot` AST verification rejects it as `SEMANTIC_MISMATCH` if a required population rule is violated (e.g., missing `is_internal = FALSE` or wrong `trial_end_date` cutoff).

---

## 4. V2.1 Measured Benchmark Results (Primary)

Single clean run: **144 LLM calls**, **506,897 input tokens**, **31,975 output tokens**, total estimated cost **$0.09522**.

| Condition | End-to-End Accuracy | Exact | IEEE-754 Float Tol. (`<= 5e-10`) | Semantic Mismatch | Silent Wrong | Clarify | Exec Err | Recall@K | MRR | Avg Input Tok | Avg Latency (Ret / Total) | Est. Cost |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **A. Physical Schema Only** | **2/18 (11.1%)** | 2 | 0 | 4 | 14/18 | 0 | 2 | — | — | 1,860 | 0 ms / 3.20 s | $0.00710 |
| **B. Full Curated Catalog** | **16/18 (88.9%)** | 15 | 1 | 0 | 2/18 | 0 | 0 | — | — | 10,695 | 0 ms / 3.74 s | $0.03136 |
| **C. BM25 Sparse** | **8/18 (44.4%)** | 6 | 2 | 4 | 10/18 | 0 | 0 | 0.556 | 0.844 | 2,479 | 6.1 ms / 3.24 s | $0.00909 |
| **D. Dense (MiniLM)** | **7/18 (38.9%)** | 5 | 2 | 4 | 10/18 | 0 | 1 | 0.482 | 0.861 | 2,492 | 19.8 ms / 3.23 s | $0.00908 |
| **E. Raw Hybrid RRF (M+S)** | **8/18 (44.4%)** | 6 | 2 | 4 | 10/18 | 0 | 0 | 0.574 | 0.917 | 2,490 | 20.2 ms / 3.19 s | $0.00910 |
| **F. Raw Hybrid RRF + Verified SQL** | **18/18 (100.0%)** | **18** | **0** | **0** | **0/18** | **0** | **0** | **0.880** | **0.917** | **2,826** | **28.9 ms / 3.48 s** | **$0.01022** |
| **G. Norm. Hybrid RRF (M+S)** | **8/18 (44.4%)** | 6 | 2 | 4 | 10/18 | 0 | 0 | 0.574 | 0.944 | 2,490 | 28.4 ms / 3.04 s | $0.00903 |
| **H. Norm. Hybrid RRF + Verified SQL** | **18/18 (100.0%)** | **18** | **0** | **0** | **0/18** | **0** | **0** | **0.880** | **0.944** | **2,828** | **30.6 ms / 3.53 s** | **$0.01024** |

### Key Takeaways from V2.1
- **Schema-only silently fails 77.8% of the time (14/18 silent wrong answers):** Valid SQL executes against DuckDB and returns plausible-looking numbers that omit `is_paid_plan = TRUE`, `is_internal = FALSE`, or `recognition_status = 'recognized'`.
- **Adding verified SQL examples coincided with the largest accuracy gain (E → F: 44.4% → 100.0%):** Prose metric definitions and schema docs alone leave room for subtle join/cutoff mistakes (e.g., forgetting `is_internal = FALSE` or choosing the wrong date column). Grounding the LLM in verified SQL examples eliminated all 10 silent wrong answers and achieved **18/18 strictly exact matches** (`0` tolerance matches).
- **Focused Qdrant retrieval beats Full Catalog on both accuracy and cost:** Conditions F & H scored **18/18 (100.0%)** at **~2,826 input tokens/query** (**73.6% fewer tokens** and **67.4% lower cost** than Full Catalog's 10,695 tokens/query), while Full Catalog scored **16/18 (88.9%)**. Long-context distraction is one *possible* explanation for Condition B's two errors, but this single run does not isolate context length from other differences between the full-catalog and retrieved prompts, so it is not an established cause.
- **False clarifications dropped to zero after the V2.1 temporal changes:** Clarifications were **0/144** across all 8 conditions (down from 4/18 false date rejections in V2 Condition A).
- **Retrieval adds negligible latency:** Qdrant hybrid RRF + FastEmbed took **20–31 ms** per query — under **1%** of total end-to-end LLM latency (~3.2–3.5 s).

---

## 5. Retrieval Quality & Metadata Filtering Impact

Measured independently on the 18 evaluation questions with `top_k = 5` (`evaluation/results/v2_corrected/retrieval_v2_20261219_200918.json`, 0 LLM calls):

| Retrieval Strategy | Top-1 Expected Hit | Recall@5 | MRR | Avg Latency | Untrusted Leakage (per doc) | Untrusted Leakage (per query) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Raw Dense (filtered) | 14/18 (77.8%) | 0.574 | 0.863 | 9.18 ms | **0/90 (0.0%)** | **0/18 (0.0%)** |
| Normalized Dense (filtered) | 14/18 (77.8%) | 0.690 | 0.847 | 9.12 ms | **0/90 (0.0%)** | **0/18 (0.0%)** |
| Raw BM25 (filtered) | 15/18 (83.3%) | 0.769 | 0.917 | 2.75 ms | **0/90 (0.0%)** | **0/18 (0.0%)** |
| Normalized BM25 (filtered) | **17/18 (94.4%)** | 0.745 | **0.963** | **2.29 ms** | **0/90 (0.0%)** | **0/18 (0.0%)** |
| Raw Hybrid RRF (filtered) | 14/18 (77.8%) | **0.769** | 0.875 | 10.67 ms | **0/90 (0.0%)** | **0/18 (0.0%)** |
| Normalized Hybrid RRF (filtered) | 16/18 (88.9%) | 0.745 | 0.944 | 6.79 ms | **0/90 (0.0%)** | **0/18 (0.0%)** |
| **Hybrid RRF (UNFILTERED)** | 15/18 (83.3%) | 0.736 | 0.903 | 9.61 ms | **7/90 (7.8%)** | **6/18 (33.3%)** |

**Why metadata pre-filtering matters:** Without Qdrant payload filters (`status = "active"`, `verified = true`), **1 in 3 queries (33.3%)** pulled a deprecated 2024 metric definition or unverified draft into the top-5 context. With Qdrant pre-filtering on indexed payload fields, leakage dropped to **0.0%** with sub-10ms latency.

---

## 6. Historical Evolution (V1 → V2 → V2.1) & Trial Conversion Deep Dive

All historical artifacts are preserved untouched under `evaluation/results/`.

| Condition | V1 Original (`v1_original/`) | V2 Corrected (`v2_corrected/`) | V2.1 Strict (`v2_1/`) |
| :--- | :---: | :---: | :---: |
| A. Physical Schema Only | 2/18 (11.1%) | 3/18 (16.7%) | 2/18 (11.1%) |
| B. Full Curated Catalog | 17/18 (94.4%) | 18/18 (100.0%) | **16/18 (88.9%)** |
| C. BM25 Sparse | 11/18 (61.1%) | 9/18 (50.0%) | 8/18 (44.4%) |
| D. Dense (MiniLM) | 8/18 (44.4%) | 7/18 (38.9%) | 7/18 (38.9%) |
| E. Raw Hybrid RRF (M+S) | 10/18 (55.6%) | 10/18 (55.6%) | 8/18 (44.4%) |
| F. Raw Hybrid RRF + Verified SQL | 16/18 (88.9%) | 18/18 (100.0%) | **18/18 (100.0%)** |
| G. Norm. Hybrid RRF (M+S) | — | 10/18 (55.6%) | 8/18 (44.4%) |
| H. Norm. Hybrid RRF + Verified SQL | — | 18/18 (100.0%) | **18/18 (100.0%)** |

### Why Some Scores Declined Honestly Between V2 and V2.1
1. **Tightening V2's loose tolerance exposed 6 masked semantic mismatches:** Auditing all 93 `CORRECT` rows in V2 showed **78** strictly exact matches, **9** pure IEEE-754 floating-point noise (`<= 4.66e-10`), and **6 genuine population bugs** that V2's `0.5%` tolerance had masked:
   - **4 ARPPC runs (A, C, E, G):** Returned `$186.62` instead of `$187.08` (missing `is_internal = FALSE`, off by `$0.46` / `0.248%`).
   - **2 Trial Conversion runs (F, H):** Returned `54.16%` instead of `54.18%` (wrong date cutoff).
2. **Condition B (Full Catalog) dropped from 18/18 → 16/18 in V2.1:** With 10,695 input tokens of full-catalog prose, `gpt-4o-mini` miscalculated `eval_09_refund_rate_nov` (`65.59%` vs `2.14%`) and `eval_16_paraphrase_stopped_paying` (`215` vs `276`). Focused retrieval (F & H) stayed at **18/18 strictly exact**.

### Deep Dive: Trial Conversion `54.16%` vs `54.18%`
| Population | SQL Cutoff | Numerator (30d Paid) | Denominator (Eligible Trials) | Conversion Rate |
| :--- | :--- | :---: | :---: | :---: |
| **Official Ground Truth** | `is_internal = FALSE AND trial_end_date <= DATE '2026-12-15'` | **3,394** | **6,264** | **54.18%** |
| V2 Generated SQL | `is_internal = FALSE AND trial_end_date <= DATE '2026-12-14'` | 3,388 | 6,255 | 54.16% (-0.02 pp) |
| Schema-Only Naive | All rows in `trial_users` (includes internal, unfinished, >30d) | 4,124 | 6,500 | 63.45% (+9.27 pp) |

**Root cause:** On `trial_end_date = 2026-12-15`, NovaMetrics has **9 external trials (6 converted within 30 days, 3 did not)**. V2's temporal context listed `trial_users.trial_start_date .. 2026-12-14`; a plausible (not directly ablated) explanation is that this led the LLM to substitute `2026-12-14` for the official `2026-12-15` cutoff in `trial_conversion.yml`. V2.1 fixed the temporal metadata display, added an explicit cutoff-preservation rule, and tightened percentage evaluation to `0.005 pp` + AST semantic verification. Both F and H now produce **54.18% (`EXACT_MATCH`)**.

---

## 7. 260-Query Temporal Normalization Experiment

Artifact: `evaluation/results/v2_corrected/temporal_robustness_20261219_200929.json` (retrieval-only, **0 LLM calls**, scoped to `document_type = "metric"`, `status = "active"`, `verified = true`).

**Experimental Design:**
- **160 business-intent queries:** 8 core metrics (`active_customers`, `net_revenue`, `gross_revenue`, `mrr`, `customer_churn`, `customer_retention`, `refund_rate`, `arppc`) × 2 phrasings × 10 reporting periods (January 2026 through December 2026, Q3 2026, ISO and prose dates).
- **100 negative-control queries:** 5 metrics where temporal words are *part of the definition* (`monthly_active_users`, `active_customers_30_day`, `rolling_retention`, `annual_recurring_revenue`, `trial_conversion_30d`) × 2 phrasings × 10 reporting periods. Programmatic check verified **100% of definitional terms stayed intact** (`negative_controls_preserved_terms_intact: true`).

### Business-Intent Queries (160 queries)
| Strategy | Top-1 Accuracy | Recall@3 | Recall@5 | MRR | Rank Consistency Across Periods |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Raw Dense | 116/160 (72.5%) | 141/160 (88.1%) | 160/160 (100%) | 0.8154 | 11/16 (68.8%) |
| **Normalized Dense** | **100/160 (62.5%)** (-10.0 pts) | 140/160 (87.5%) | 160/160 (100%) | 0.7750 | **16/16 (100.0%)** |
| Raw BM25 | 106/160 (66.2%) | 156/160 (97.5%) | 158/160 (98.8%) | 0.8124 | 4/16 (25.0%) |
| **Normalized BM25** | **130/160 (81.2%)** (+15.0 pts) | 150/160 (93.8%) | 160/160 (100%) | **0.8698** | **16/16 (100.0%)** |
| Raw Hybrid RRF | 128/160 (80.0%) | 149/160 (93.1%) | 159/160 (99.4%) | 0.8680 | 10/16 (62.5%) |
| **Normalized Hybrid RRF** | **124/160 (77.5%)** (-2.5 pts) | 150/160 (93.8%) | 160/160 (100%) | 0.8510 | **15/16 (93.8%)** |

### Negative-Control Queries (100 queries) & Combined (260 queries)
| Slice | Raw → Norm. Dense Top-1 | Raw → Norm. BM25 Top-1 | Raw → Norm. Hybrid Top-1 |
| :--- | :---: | :---: | :---: |
| **Negative Controls (100 Qs)** | 80.0% → **90.0%** (+10.0 pts) | 66.0% → **90.0%** (+24.0 pts) | 80.0% → **90.0%** (+10.0 pts) |
| **All Combined (260 Qs)** | 75.4% → 73.1% (-2.3 pts) | 66.2% → **84.6%** (+18.4 pts) | 80.0% → **82.3%** (+2.3 pts) |

### Why Normalization Affected BM25, Dense, and Hybrid Differently
1. **Possible explanation for the BM25 gain (+15.0 pts on intents, +24.0 pts on controls):** Rare month/year tokens like `October` or `2026` carry high IDF weight in BM25 and accidentally match unrelated documents that mention an example date. Stripping reporting periods eliminated spurious lexical collisions and jumped BM25 cross-period rank consistency from **25.0% → 100.0%**.
2. **Possible explanation for the Dense dip on intent queries (-10.0 pts):** In `all-MiniLM-L6-v2`, month names in queries like *"What was our MRR in October 2026?"* implicitly reinforced the "monthly" semantic signal that helped disambiguate **MRR vs ARR** (per-metric Hybrid Top-1 on MRR dropped from `10/20 → 3/20` when the month name was stripped).
3. **Why Hybrid RRF stayed resilient and why default scope is `metrics`-only:** Across all 260 queries, Normalized Hybrid RRF improved overall Top-1 (`80.0% → 82.3%`), MRR (`0.879 → 0.889`), and cross-period rank consistency (`62.5% → 93.8%`). Because verified SQL files legitimately contain dates, MetricMind scopes normalization to `QUERY_NORMALIZATION_SCOPE=metrics` by default and keeps the toggle interactive in Retrieval Explorer.

---

## 8. Unsupported & Abstention Evaluation (7 Questions)

Artifact: `evaluation/results/v2_corrected/unsupported_abstention_20261219_202124.json` (evaluated on Conditions A, B, F, H):

- **Appropriate clarification rate: 6/7 (85.7%)** across all 4 tested conditions.
- **Correctly abstained / clarified (6/7):** employee satisfaction score, office electricity consumption, customer support response time, advertising impressions, employee compensation, and future forecast ("March 2028").
- **Notable failure (1/7):** *"What was our revenue?"* — all 4 conditions chose to execute a query (e.g., total net revenue) rather than asking whether the user wanted Gross Revenue, Net Revenue, MRR, or a specific time period. Ambiguous-metric disambiguation remains an open area for future improvement.

---

## 9. Unexpected Findings & Failure Analysis

1. **Condition B (Full Catalog) scored lower than focused retrieval, possibly because of long-context distraction:** In V2.1, stuffing all 102 active docs into Condition B gave **16/18 (88.9%)** while costing **3.8x more input tokens** than Qdrant retrieval (F & H: **18/18**). Its two errors were a refund rate computed from a join that restricted the payment denominator (`65.59%` vs `2.14%`) and a "stopped paying" question answered with the September→October churn window (`215` vs `276`). These errors are *consistent with* the model being distracted or confused by the larger catalog, but they are also consistent with ordinary generation mistakes or run-to-run variance (Condition B scored 18/18 in V2 and 17/18 in V1). No ablation varied context length alone, so long-context distraction should be read as a hypothesis, not a demonstrated cause.
2. **In this run, prose definitions alone were not sufficient for `gpt-4o-mini`:** Conditions C, D, E, and G all retrieved the right metric definition most of the time (MRR `0.844–0.944`), yet still scored **38.9%–44.4%**. Their wrong SQL frequently dropped `is_internal = FALSE`, used the wrong date column, or mis-joined tables; a plausible interpretation is that a verified SQL anchor helps the model apply these rules, but this was not tested with other models.
3. **Tolerance settings can hide real SQL bugs:** A seemingly tiny `0.5%` tolerance masked a real `$0.46` internal-account exclusion bug in ARPPC and a 9-trial cutoff bug in Trial Conversion. Strict metric-specific verification plus AST rule checks are essential for trustworthy Text-to-SQL benchmarks.

---

## 10. Limitations

1. **Regression & Temporal-Transfer Scope (Not Unseen Generalization):** **17 of the 18** evaluation questions have a verified SQL example in `knowledge/queries/` for the same metric in an earlier reporting period (16 in September 2026, 1 in Q3 2026); only 1 (`eval_15_exact_col_subscription_status`) has no verified SQL example. **18/18 on Conditions F and H demonstrates reliable pattern transfer across reporting periods — it does NOT prove 100% accuracy on arbitrary unseen business questions.**
2. **Small Exploratory Sample Size:** 18 end-to-end questions (144 LLM calls across 8 conditions) cleanly expose architectural differences, but P95 latency and small percentage deltas should be treated as exploratory.
3. **Single Synthetic Warehouse & Single LLM:** Results are measured on NovaMetrics (`seed=42`) with `gpt-4o-mini`. Larger reasoning models or messier production schemas with multi-hop joins may shift the relative gap between Conditions E and F.

---

## 11. Reproducing These Benchmarks

```bash
# 1. Start Qdrant and ensure clean V1 knowledge state + DuckDB seed=42
docker compose up -d
make reset

# 2. Retrieval-only benchmark (0 LLM calls, ~2 seconds)
backend/.venv/bin/python -m metricmind.run_v2 retrieval

# 3. 260-query temporal robustness experiment (0 LLM calls, ~10 seconds)
backend/.venv/bin/python -m metricmind.run_v2 temporal

# 4. 3-question smoke test across all 8 conditions (requires LLM_API_KEY)
backend/.venv/bin/python -m metricmind.run_v2 smoke

# 5. Fresh V2.1 full 8-condition, 18-question benchmark (144 LLM calls, ~$0.10 with gpt-4o-mini)
backend/.venv/bin/python -m metricmind.run_v2 full

# 6. 7-question unsupported/abstention check (requires LLM_API_KEY)
backend/.venv/bin/python -m metricmind.run_v2 unsupported
```

**Where results go.** Every `run_v2` invocation is fresh by default and writes to a new timestamped directory, `evaluation/results/runs/<mode>_<timestamp>/`. It never writes into, and never resumes from, the preserved historical artifacts in `evaluation/results/v1_original/`, `evaluation/results/v2_corrected/` (including the legacy `checkpoint_full.json`), or `evaluation/results/v2_1/`. `evaluation/results/runs/` is git-ignored local output.

**Resuming an interrupted LLM run.** Pass `--resume <run directory or checkpoint file>` pointing at an earlier `evaluation/results/runs/` run, for example:

```bash
backend/.venv/bin/python -m metricmind.run_v2 full --resume evaluation/results/runs/full_<timestamp>
```

Completed rows are reused only if the checkpoint metadata matches the current run on all of: evaluation version (`v2_1`), knowledge version, model configuration (model name, `temperature=0.0`, JSON response format), dataset seed, and prompt configuration (a SHA-256 fingerprint of the shared system prompt, user-prompt builder, temporal-context prompt, query-normalization settings, and condition definitions). A mismatch, a missing field, a legacy V2 checkpoint without metadata, or a path inside a historical directory is refused with an error instead of silently reusing stale rows. Resumed rows are written to a new run directory, so the earlier run is left unchanged.

Because `gpt-4o-mini` output can vary between runs even at `temperature=0.0`, a fresh rerun may not reproduce every number above exactly.
