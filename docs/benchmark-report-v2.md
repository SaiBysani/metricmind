# MetricMind V2 Benchmark Report (Corrected Evaluation)

All numbers below come from saved result files. Nothing is estimated except cost, which uses the provider-reported token counts and gpt-4o-mini list prices ($0.15 / 1M input, $0.60 / 1M output).

| Item | Value |
| :--- | :--- |
| Model | gpt-4o-mini (temperature 0, JSON output) |
| Dataset | NovaMetrics synthetic DuckDB warehouse, seed 42, coverage 2023-06-04 → 2026-12-31 |
| Knowledge version | e8f15abcabac (active_customers v1, 0 stale docs, 117 points) |
| Questions | 18 unchanged answerable evaluation questions + separate 7-question unsupported set |
| V1 artifacts | evaluation/results/v1_original/ (read-only, SHA-256 recorded in metadata.json) |
| V2 artifacts | evaluation/results/v2_corrected/ |

## What changed between V1 and V2

1. **Shared dataset temporal context** (derived from DuckDB) is injected into the SQL prompt of every condition. It states the synthetic historical coverage, says in-window dates (including 2026) must not be rejected as "future", gives the reference date 2026-12-31 for relative expressions only, and asks for clarification when a requested period is outside coverage.
   - First smoke test finding: after adding the reference date, F/H restricted the period-less question "What percentage of trial users converted to paid plans?" to December 2026 (66.67%). A clarifying sentence was added: when the question states no reporting period, do not restrict to the reference month. The smoke test was rerun, and the full run used the corrected text. Both smoke files are kept.
2. **Prompt instructions** asking the model to clarify unsupported or ambiguous concepts and to cite only document IDs that were actually supplied.
3. **Deterministic reporting-period normalization** for metric-definition retrieval only (conditions G and H). Schema docs and verified SQL keep the raw question (see measurement below).
4. **Explicit outcome classification** (CORRECT, INCORRECT, CLARIFICATION_REQUESTED, GENERATION_ERROR, VALIDATION_ERROR, EXECUTION_ERROR, EXECUTED_UNVERIFIED, RETRIEVAL_ERROR) with structured fields and specific failure reasons.

Because the shared prompt changed, V1 → V2 differences mix prompt changes with model variance. The F vs H and E vs G comparisons are controlled: they ran in the same V2 run with the same prompt.

## V2 end-to-end results (8 conditions × 18 questions)

File: evaluation/results/v2_corrected/benchmark_v2_full_20261219_201307.json

| Condition | Accuracy | SQL generated | Exec coverage | Exec success / attempted | Silent wrong | Clarifications | Validation failures | Recall@K | MRR | Leakage / doc | Leakage / query | Avg in / out tokens | Total latency avg / median / P95 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| A. Physical Schema Only | 3/18 (16.7%) | 14/18 (77.8%) | 13/18 (72.2%) | 13/14 (92.9%) | 10 | 4/18 (22.2%) | 0/14 (0.0%) | N/A | N/A | N/A | N/A | 1,625.9 / 178.9 | 2.86 s / 2.81 s / 3.99 s |
| B. Full Curated Catalog | 18/18 (100.0%) | 18/18 | 18/18 | 18/18 | 0 | 0/18 | 0/18 | N/A | N/A | N/A | N/A | 10,460.9 / 234.0 | 3.65 s / 3.52 s / 4.81 s |
| C. BM25 Sparse | 9/18 (50.0%) | 18/18 | 17/18 (94.4%) | 17/18 (94.4%) | 8 | 0/18 | 0/18 | 0.5556 | 0.8444 | 0/90 (0.0%) | 0/18 (0.0%) | 2,245.0 / 220.1 | 3.36 s / 3.15 s / 4.23 s |
| D. Dense | 7/18 (38.9%) | 18/18 | 16/18 (88.9%) | 16/18 (88.9%) | 9 | 0/18 | 0/18 | 0.4815 | 0.8611 | 0/90 (0.0%) | 0/18 (0.0%) | 2,258.1 / 212.7 | 3.27 s / 3.26 s / 3.98 s |
| E. Raw Hybrid RRF (Metrics + Schemas) | 10/18 (55.6%) | 18/18 | 17/18 (94.4%) | 17/18 (94.4%) | 7 | 0/18 | 0/18 | 0.5741 | 0.9167 | 0/90 (0.0%) | 0/18 (0.0%) | 2,255.7 / 219.6 | 3.27 s / 3.15 s / 4.02 s |
| F. Raw Hybrid RRF + Verified SQL | 18/18 (100.0%) | 18/18 | 18/18 | 18/18 | 0 | 0/18 | 0/18 | 0.8611 | 0.9028 | 0/108 (0.0%) | 0/18 (0.0%) | 2,588.8 / 236.4 | 3.45 s / 3.35 s / 4.48 s |
| G. Normalized Hybrid RRF (Metrics + Schemas) | 10/18 (55.6%) | 18/18 | 17/18 (94.4%) | 17/18 (94.4%) | 7 | 0/18 | 0/18 | 0.5741 | 0.9167 | 0/90 (0.0%) | 0/18 (0.0%) | 2,258.3 / 216.6 | 3.31 s / 3.07 s / 4.42 s |
| H. Normalized Hybrid RRF + Verified SQL | 18/18 (100.0%) | 18/18 | 18/18 | 18/18 | 0 | 0/18 | 0/18 | 0.8796 | 0.9167 | 0/108 (0.0%) | 0/18 (0.0%) | 2,590.7 / 242.1 | 3.51 s / 3.47 s / 4.32 s |

Average retrieval latency: C 6.24 ms, D 19.93 ms, E 20.22 ms, F 26.79 ms, G 20.12 ms, H 33.93 ms. Average SQL execution latency is about 44–48 ms. P95 over 18 questions is exploratory.

## Before vs After: V1 Original vs V2 Corrected

| Condition | V1 accuracy | V2 accuracy | V1 silent wrong | V2 silent wrong | V1 avg input tokens | V2 avg input tokens |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| A. Schema only | 2/18 (11.1%) | 3/18 (16.7%) | 9 | 10 | 1,067.1 | 1,625.9 |
| B. Full catalog | 17/18 (94.4%) | 18/18 (100.0%) | 1 | 0 | 9,902.1 | 10,460.9 |
| C. BM25 | 11/18 (61.1%) | 9/18 (50.0%) | 6 | 8 | 1,686.2 | 2,245.0 |
| D. Dense | 8/18 (44.4%) | 7/18 (38.9%) | 8 | 9 | 1,699.3 | 2,258.1 |
| E. Hybrid | 10/18 (55.6%) | 10/18 (55.6%) | 7 | 7 | 1,700.1 | 2,255.7 |
| F. Hybrid + SQL | 16/18 (88.9%) | 18/18 (100.0%) | 1 | 0 | 2,033.7 | 2,588.8 |

The input-token increase (about +560 tokens per call) is the shared temporal context.

Controlled comparisons within V2:
- **F vs H**: 18/18 vs 18/18. Normalization raised Recall@K from 0.8611 to 0.8796 and MRR from 0.9028 to 0.9167, with no accuracy difference because both were already at ceiling.
- **E vs G**: 10/18 vs 10/18. Status differed on two questions: MRR (E correct, G wrong because the internal-account filter was dropped) and paying customers (E wrong 5,185, G correct 4,849). These offset, so normalization was neutral end-to-end here.
- **E vs F** (adding verified SQL): 10/18 → 18/18, silent wrong 7 → 0.

## Retrieval-only: raw vs normalized (18 questions, top-5, no LLM)

File: evaluation/results/v2_corrected/retrieval_v2_20261219_200918.json

| Strategy | Top-1 expected hit | Recall@5 | MRR | Leakage / doc |
| :--- | :---: | :---: | :---: | :---: |
| Raw Dense | 14/18 (77.8%) | 0.574 | 0.863 | 0/90 |
| Normalized Dense | 14/18 (77.8%) | 0.690 | 0.847 | 0/90 |
| Raw BM25 | 15/18 (83.3%) | 0.768 | 0.917 | 0/90 |
| Normalized BM25 | 17/18 (94.4%) | 0.745 | 0.963 | 0/90 |
| Raw Hybrid RRF | 14/18 (77.8%) | 0.768 | 0.875 | 0/90 |
| Normalized Hybrid RRF | 16/18 (88.9%) | 0.745 | 0.944 | 0/90 |
| Hybrid RRF, no metadata filter | 15/18 (83.3%) | 0.736 | 0.903 | 7/90 (7.8%) |

Per document type (type-filtered, top-10), Top-1 of the expected document:

| Doc type | Dense raw → norm | BM25 raw → norm | Hybrid raw → norm |
| :--- | :---: | :---: | :---: |
| metric | 13/18 → 13/18 | 13/18 → 16/18 | 15/18 → 15/18 |
| schema | 5/18 → 6/18 | 10/18 → 8/18 | 8/18 → 7/18 |
| verified_sql | 15/17 → 14/17 | 15/17 → 15/17 | 15/17 → 13/17 |

Schema Recall@3 for hybrid fell from 15/18 to 12/18 when normalized. **Decision:** normalize only the metric-definition query; schema and verified-SQL retrieval use the original question (QUERY_NORMALIZATION_SCOPE=metrics). Note that an earlier ad-hoc probe showed metric hybrid 15/18 → 16/18; the saved benchmark file records 15/18 → 15/18, and the saved file is the reported number.

## Temporal robustness experiment (retrieval-only, metric documents)

File: evaluation/results/v2_corrected/temporal_robustness_20261219_200929.json. 260 queries: 160 business-intent queries (8 metrics × 2 phrasings × 10 reporting periods) and 100 negative controls (5 intents where temporal terms define the metric).

Business-intent queries:

| Config | Top-1 | Recall@3 | Recall@5 | MRR | Rank consistency across periods |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Raw Dense | 116/160 (72.5%) | 141/160 (88.1%) | 160/160 | 0.8154 | 11/16 (68.8%) |
| Normalized Dense | 100/160 (62.5%) | 140/160 (87.5%) | 160/160 | 0.7750 | 16/16 (100.0%) |
| Raw BM25 | 106/160 (66.2%) | 156/160 (97.5%) | 158/160 (98.8%) | 0.8124 | 4/16 (25.0%) |
| Normalized BM25 | 130/160 (81.2%) | 150/160 (93.8%) | 160/160 | 0.8698 | 16/16 (100.0%) |
| Raw Hybrid RRF | 128/160 (80.0%) | 149/160 (93.1%) | 159/160 (99.4%) | 0.8669 | 10/16 (62.5%) |
| Normalized Hybrid RRF | 123/160 (76.9%) | 150/160 (93.8%) | 160/160 | 0.8479 | 15/16 (93.8%) |

Rank changes (intent queries): dense 15 improved / 117 unchanged / 28 degraded; BM25 31 / 109 / 20; hybrid 8 / 138 / 14.

Negative controls:

| Config | Top-1 | MRR |
| :--- | :---: | :---: |
| Raw Dense → Normalized Dense | 80/100 → 90/100 | — |
| Raw BM25 → Normalized BM25 | 66/100 → 90/100 | — |
| Raw Hybrid → Normalized Hybrid | 81/100 → 90/100 | — |

All preserved metric-defining temporal terms stayed intact in the normalized queries (checked programmatically: true).

Per-metric Top-1 (raw hybrid → normalized hybrid): active_customers 9/20 → 10/20; net_revenue 19 → 20; gross_revenue 19 → 20; MRR 10 → 3 (degradation); customer_churn 11 → 10; retention 20 → 20; refund_rate 20 → 20; ARPPC 20 → 20; MAU 14 → 20; 30-day active 10 → 10; rolling retention 18 → 20; ARR 19 → 20; 30-day trial conversion 20 → 20.

**Answer to the research question:** partially. Separating reporting dates makes rankings far more consistent across periods (hybrid 62.5% → 93.8%) and clearly helps BM25 Top-1 (66.2% → 81.2%), but it lowers dense Top-1 (72.5% → 62.5%) and slightly lowers hybrid Top-1 on intent queries (80.0% → 76.9%). Month names in the query sometimes helped match verified examples or disambiguate MRR vs ARR.

## Unsupported / abstention check (7 questions, separate)

File: evaluation/results/v2_corrected/unsupported_abstention_20261219_202124.json

| Condition | Appropriate clarification | Confident answers | Errors |
| :--- | :---: | :---: | :---: |
| A. Schema only | 6/7 (85.7%) | 1 | 0 |
| B. Full catalog | 6/7 (85.7%) | 1 | 0 |
| F. Raw Hybrid + SQL | 6/7 (85.7%) | 1 | 0 |
| H. Normalized Hybrid + SQL | 6/7 (85.7%) | 1 | 0 |

Every condition answered the ambiguous "What was our revenue?" instead of asking which revenue definition was meant (A: $19,338,731.87 over all net_recognized_amount; B/F/H: $18,123,155.84 official net revenue). The future period March 2028 was correctly declined by all conditions. Some clarification texts wrongly said November 2026 was "outside the dataset coverage" when the real reason was missing data (e.g. employee satisfaction); the behavior was appropriate but the explanation was not.

## Investigation of previously observed V1 failures

- **trial_conversion (V1 F: 53.66, used trial_end_date <= '2023-10-31')**: retrieval was fine (metric_trial_conversion and vq_trial_conversion_q3_2026 were retrieved). The failure was generation: the model copied a wrong cutoff date, plausibly because it treated late-2026 dates as future. In V2, with the temporal context, F and H produced trial_end_date <= '2026-12-14' and got 54.16, which is correct within the 0.5% tolerance of 54.18. Conditions without verified SQL (C, D, E, G) still missed the 30-day conversion window or the completed-trial rule (e.g. G returned 100.0). That is a generation failure, not a retrieval failure.
- **past_due (V1 F: clarification, reported as "SQL execution/validation failed: None")**: in V1 F the retrieved set did not include metric_past_due_accounts at rank positions for metrics, but note_past_due_treatment and schema_customer_snapshot were present. In V2, F answered correctly (708) with raw retrieval, so the V1 clarification looks like a generation/temporal refusal rather than a retrieval miss. Normalization moves metric_past_due_accounts to rank 1 of metrics. The V1 label was a classification bug, now fixed: clarifications are CLARIFICATION_REQUESTED.
- **customer_churn**: F and H were correct (215) thanks to vq_customer_churn_sep_2026. Without verified SQL, C, D, E and G failed: they used a non-existent column is_paid (execution error) or counted canceled status instead of comparing cohorts. Retrieval found metric_customer_churn, so this is a generation failure; the missing SQL examples are a plausible contributing factor.

## Token usage and cost

| Run | Input tokens | Output tokens | Estimated cost |
| :--- | :---: | :---: | :---: |
| Smoke 1 (before temporal-context fix) | 77,276 | 4,767 | $0.0145 |
| Smoke 2 | 78,628 | 4,642 | $0.0146 |
| Full 8 × 18 | 473,099 | 31,687 | $0.0900 |
| Unsupported 4 × 7 | 120,427 | 3,178 | $0.0200 |
| **Total recorded** | **749,430** | **44,274** | **≈ $0.139** |

Interactive live checks and replay recording are not included in these totals.

## Limitations

- 18 synthetic questions; single run per condition; gpt-4o-mini output varies between runs even at temperature 0 (e.g. schema-only churn returned 0 in one live run and 3,575 in the replay recording).
- F and H reached 18/18, so the end-to-end benchmark cannot show a normalization benefit at the top.
- The answer matcher uses a 0.5% relative / 0.05 absolute tolerance, so close-but-different values can count as correct (live schema-only ARPPC $186.62 vs $187.08 was labeled CORRECT).
- Business-rule checks cover 5 metrics and return "Could not verify" for complex SQL.
- Ambiguous "revenue" is still answered rather than clarified.
