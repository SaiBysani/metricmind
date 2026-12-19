# MetricMind V2.1 Benchmark & Integrity Report

> **Artifact:** `evaluation/results/v2_1/benchmark_v2_1_full_20261219_212016.json`  
> **Preserved prior artifacts (untouched):** `evaluation/results/v1_original/`, `evaluation/results/v2_corrected/` (including `temporal_robustness_20261219_200929.json` and `unsupported_abstention_20261219_202124.json`).  
> **Model:** `gpt-4o-mini` (`temperature=0.0`) | **Dataset:** NovaMetrics synthetic warehouse (`seed=42`, 16 tables, 840,523 rows) | **Knowledge version:** `e8f15abcabac` (117 docs, `active_customers` v1).

---

## 1. What Changed in V2.1

1. **Deterministic Reporting-Period Validation (`temporal_context.py`):** Every arm receives an identical application-validated reporting-period payload (`requested_period`, `period_start`, `period_end_exclusive`, `dataset_start`, `dataset_end`, `requested_period_supported`) derived from DuckDB metadata, plus an explicit instruction never to reject validated dates or substitute `trial_start_date` max (`2026-12-14`) for an official cutoff (`2026-12-15`). Unsupported periods (e.g., January 2030) are handled deterministically without calling the LLM.
2. **Transparent Metric-Specific Evaluation Rules (`outcomes.py`):**
   - **Integer counts:** exact match (`abs_tol = 0`).
   - **Currency:** 2-decimal precision (`EXACT_MATCH` when `diff == 0`; `TOLERANCE_MATCH` when `0 < abs_diff <= $0.01`, surfacing actual diff and rule).
   - **Percentages:** 2-decimal reporting precision (`EXACT_MATCH` when `diff == 0`; `TOLERANCE_MATCH` when `0 < abs_diff <= 0.005 pp`).
   - **Semantic mismatch:** rejected as `SEMANTIC_MISMATCH` when `sqlglot` establishes a population/business-rule violation (e.g., wrong trial cutoff `2026-12-14` or missing `is_internal = FALSE`).
3. **Unified 10-Case Comparison Insights (`business_rules.py`, `analyst.py`):** Headline and summary are generated from one structured outcome, eliminating contradictory text when both analysts return the same answer.
4. **Strict `sqlglot` AST Business-Rule Verification (`business_rules.py`):** Evaluates operators, `AND`/`OR` context, `NOT` negation, `IS NULL` vs `IS NOT NULL`, exact date boundaries (`trial_end_date <= '2026-12-15'`), and numerator vs denominator placement. Returns `"Could not verify"` (`unknown`) rather than false `"Satisfied"`.
5. **Public Demo Safeguards (`config.py`, `main.py`):** Safe-by-default read-only protection on Render deployments (`HTTP 403` on Knowledge Studio writes and all `/api/benchmarks/run` modes), presenter unlock via `METRICMIND_ADMIN_TOKEN` (`X-Admin-Token`), and sliding-window rate limiting on `/api/compare` (`HTTP 429`).

---

## 2. Trial Conversion Discrepancy Investigation (`54.16%` vs `54.18%`)

| Population | SQL Cutoff | Numerator (30d Paid) | Denominator (Eligible Trials) | Conversion Rate |
| :--- | :--- | :---: | :---: | :---: |
| **Official Ground Truth** | `is_internal = FALSE AND trial_end_date <= DATE '2026-12-15'` | **3,394** | **6,264** | **54.18%** |
| V2 Generated SQL | `is_internal = FALSE AND trial_end_date <= DATE '2026-12-14'` | 3,388 | 6,255 | 54.16% (-0.02 pp) |
| Schema-Only Naive | All rows in `trial_users` (includes internal, unfinished, >30d) | 4,124 | 6,500 | 63.45% |

- **Root cause:** `trial_users` has 0 NULLs and 0 duplicate `trial_id`/`customer_id` rows. On `trial_end_date = 2026-12-15`, there are **9 external trials (6 converted within 30 days, 3 not converted)**. V2's temporal context listed `trial_users.trial_start_date .. 2026-12-14`; a plausible explanation, not verified by a separate ablation, is that this led `gpt-4o-mini` to use `2026-12-14` instead of the official `2026-12-15` cutoff in `trial_conversion.yml`. V2's permissive tolerance (`abs_tol = 0.05`, `rel_tol = 0.005`) then masked the `-0.02 pp` population mismatch as `CORRECT`.
- **V2.1 fix:** Both `trial_start_date` and `trial_end_date` coverage are shown accurately, the prompt instructs models to preserve explicit official cutoffs, and percentage tolerance is tightened to `0.005 pp` with semantic-mismatch checking. In V2.1, both F and H produced **54.18% (`EXACT_MATCH`)**.

---

## 3. Audit of V2 Benchmark: Exact vs Tolerance Matches

Auditing all 93 `CORRECT` rows in `evaluation/results/v2_corrected/benchmark_v2_full_20261219_201307.json`:
- **78** strictly exact (`diff == 0.0`).
- **9** pure IEEE-754 floating-point noise (`<= 4.66e-10`, unrounded `SUM()` on `eval_02_net_revenue_nov` and `eval_17_completed_refunds_nov`).
- **6** genuine semantic/population mismatches masked by V2's loose tolerance:
  - **4** `eval_05_arppc_nov` runs (`A`, `C`, `E`, `G`): returned `$186.62` instead of `$187.08` (missing `is_internal = FALSE`, off by `$0.46` / `0.248%` < `0.5%`).
  - **2** `eval_04_trial_conversion_all` runs (`F`, `H`): returned `54.16%` instead of `54.18%` (wrong cutoff `2026-12-14`).

---

## 4. V2.1 8-Condition End-to-End Benchmark Results

Single clean run (`144` LLM calls, `506,897` input tokens, `31,975` output tokens, estimated cost `$0.09522`):

| Condition (V2.1, gpt-4o-mini, 18 Qs) | End-to-End Accuracy | Exact Matches | Tolerance Matches (IEEE-754 `<= 5e-10`) | Semantic Mismatches | Clarifications | Avg Input Tokens | Est. Cost |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| A. Physical Schema Only | **2/18 (11.1%)** | 2 | 0 | 4 | 0 | 1,860.2 | $0.00710 |
| B. Full Curated Catalog | **16/18 (88.9%)** | 15 | 1 | 0 | 0 | 10,695.2 | $0.03136 |
| C. BM25 Sparse Retrieval | **8/18 (44.4%)** | 6 | 2 | 4 | 0 | 2,479.3 | $0.00909 |
| D. Dense Retrieval | **7/18 (38.9%)** | 5 | 2 | 4 | 0 | 2,492.4 | $0.00908 |
| E. Raw Hybrid RRF (Metrics + Schemas) | **8/18 (44.4%)** | 6 | 2 | 4 | 0 | 2,490.0 | $0.00910 |
| **F. Raw Hybrid RRF + Verified SQL** | **18/18 (100.0%)** | **18** | **0** | **0** | **0** | **2,826.1** | **$0.01022** |
| G. Normalized Hybrid RRF (Metrics + Schemas) | **8/18 (44.4%)** | 6 | 2 | 4 | 0 | 2,489.5 | $0.00903 |
| **H. Normalized Hybrid RRF + Verified SQL** | **18/18 (100.0%)** | **18** | **0** | **0** | **0** | **2,828.2** | **$0.01024** |

- **Zero false clarifications** across all 144 runs (down from 5 in V2 Condition A).
- **Zero semantic mismatches passed on tolerance:** all 9 `TOLERANCE_MATCH` rows are pure IEEE-754 float representation noise (`<= 4.66e-10`).
- **Honest decline on Condition B (Full Catalog):** dropped from 18/18 in V2 to 16/18 in V2.1 (`eval_09_refund_rate_nov` returned `65.59` vs `2.14`; `eval_16_paraphrase_stopped_paying` returned `215` vs `276`) at `10,695` input tokens/query, compared with focused retrieval (`2,826` tokens/query, **73.6% fewer tokens**). Long-context distraction is a *possible* explanation for these two errors, but this single run does not isolate context length from other prompt differences or from run-to-run model variance (Condition B scored 18/18 in V2), so it is not an established cause.

---

## 5. Temporal Normalization Trade-Off (Preserved V2 Research Finding)

From `evaluation/results/v2_corrected/temporal_robustness_20261219_200929.json` (260 queries across 10 metrics × 13 periods + 30 control queries, preserved untouched):
- **BM25 Top-1:** `66.2%` raw → `81.2%` normalized (+15.0 pts)
- **Dense Top-1:** `72.5%` raw → `62.5%` normalized (-10.0 pts)
- **Hybrid RRF Top-1:** `80.0%` raw → `76.9%` normalized (overall 260-query set; `80.0%` vs `77.5%` on target metric queries), while **Hybrid rank consistency** across reporting periods improved from `62.5%` → `93.8%`.

Because normalization helps BM25 and cross-period rank stability but slightly reduces raw dense/hybrid Top-1, normalization is **scoped only to metric-definition retrieval** by default (`QUERY_NORMALIZATION_SCOPE=metrics`), and Retrieval Explorer keeps the toggle interactive so users can inspect raw vs normalized rank changes directly.

---

## 6. Benchmark Integrity & Limitations

- **No answer/SQL leakage:** Ground-truth SQL is never injected into prompts; expected numeric answers are never indexed in Qdrant; baseline and retrieval arms share identical physical schema, temporal context, and SQL instructions.
- **Near-duplicate verified SQL limitation (Regression vs Generalization):** **17 of the 18** evaluation questions have a verified SQL example in `knowledge/queries/` for the same metric in an earlier reporting period (16 in September 2026, 1 in Q3 2026); only 1 (`eval_15_exact_col_subscription_status`) has no verified SQL example. Accordingly, this 18-question suite is a **regression and temporal-transfer benchmark** — NOT an unseen-metric generalization benchmark. Scoring 18/18 on Conditions F and H demonstrates reliable pattern transfer across reporting periods, not 100% accuracy on arbitrary unseen business questions.
