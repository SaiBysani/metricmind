import { useState } from "react";
import { CheckCircle2, ChevronDown, ChevronRight, CircleHelp, HelpCircle, MinusCircle, ShieldCheck, XCircle } from "lucide-react";
import type { CompareResponse, RuleStatus, WhyAnswersDifferData } from "../types/api";
import { SqlCodeBlock } from "./SqlCodeBlock";

const STATUS_META: Record<RuleStatus, { label: string; cls: string }> = {
  satisfied: { label: "Satisfied", cls: "text-emerald-300 border-emerald-500/30 bg-emerald-500/10" },
  missing: { label: "Missing", cls: "text-amber-300 border-amber-500/30 bg-amber-500/10" },
  conflicting: { label: "Conflicting", cls: "text-rose-300 border-rose-500/30 bg-rose-500/10" },
  unknown: { label: "Could not verify", cls: "text-slate-300 border-border bg-elevated/60" },
  not_applicable: { label: "N/A", cls: "text-slate-500 border-border bg-canvas/40" },
};

function RuleBadge({ status, evidence }: { status: RuleStatus; evidence?: string | null }) {
  const meta = STATUS_META[status] || STATUS_META.unknown;
  const Icon =
    status === "satisfied" ? CheckCircle2 : status === "missing" ? MinusCircle : status === "conflicting" ? XCircle : status === "unknown" ? CircleHelp : MinusCircle;
  return (
    <div className="flex flex-col gap-1">
      <span className={`inline-flex w-fit items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] font-medium ${meta.cls}`}>
        <Icon className="h-3 w-3" /> {meta.label}
      </span>
      {evidence && <span className="font-mono text-[10px] leading-snug text-slate-400 break-words">{evidence}</span>}
    </div>
  );
}

const CASE_TONE: Record<string, string> = {
  A: "border-qdrant/40 bg-qdrant/10",
  B: "border-emerald-500/30 bg-emerald-500/10",
  C: "border-amber-500/30 bg-amber-500/10",
  D: "border-sky-500/30 bg-sky-500/10",
  E: "border-sky-500/30 bg-sky-500/10",
  F: "border-sky-500/30 bg-sky-500/10",
  G: "border-border bg-elevated/40",
  H: "border-rose-500/30 bg-rose-500/10",
  I: "border-amber-500/40 bg-amber-500/10",
};

export function WhyAnswersDiffer({ result }: { result: CompareResponse }) {
  const [showEvidence, setShowEvidence] = useState(false);
  const w: WhyAnswersDifferData | null | undefined = result.why_answers_differ;
  if (!w) return null;
  const mm = result.metricmind;
  const cited = new Set(w.cited_document_ids || []);
  const verifiedRules = (mm.business_rules?.rules || []).filter((r) => r.status === "satisfied");
  const checkedRules = mm.business_rules?.rules || [];

  return (
    <div className="rounded-xl border border-border bg-surface p-4 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-sm font-semibold text-white flex items-center gap-2">
          <HelpCircle className="h-4 w-4 text-qdrant-light" /> Why the Answers Differ
        </h4>
        <span className="text-[11px] text-slate-500">Deterministic post-generation analysis (sqlglot), never sent to the LLM</span>
      </div>

      <div className={`rounded-lg border px-3 py-2 text-sm text-slate-100 ${CASE_TONE[w.case] || CASE_TONE.G}`}>
        {w.headline}
        {w.summary && w.summary !== w.headline && <p className="mt-1 text-xs text-slate-300 break-words">{w.summary}</p>}
      </div>

      {/* Answers and difference */}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <div className="rounded-lg border border-border bg-canvas/60 p-3">
          <div className="text-[11px] uppercase tracking-wider text-slate-500">Standard</div>
          <div className="mt-1 font-mono text-lg font-semibold text-white">{w.standard_answer ?? "N/A"}</div>
          <div className="text-[11px] text-slate-400 break-words">{result.standard.outcome?.status ?? "N/A"}</div>
          {result.standard.outcome?.match_type === "TOLERANCE_MATCH" && result.standard.outcome?.match_evaluation && (
            <div className="mt-0.5 font-mono text-[10px] text-amber-300 break-words">
              Within tolerance (diff {String(result.standard.outcome.match_evaluation.absolute_diff)}, {result.standard.outcome.match_evaluation.tolerance_rule})
            </div>
          )}
          {result.standard.outcome?.match_type === "SEMANTIC_MISMATCH" && (
            <div className="mt-0.5 font-mono text-[10px] text-rose-300 break-words">Semantic / population mismatch</div>
          )}
        </div>
        <div className="rounded-lg border border-qdrant/30 bg-canvas/60 p-3">
          <div className="text-[11px] uppercase tracking-wider text-slate-500">MetricMind</div>
          <div className="mt-1 font-mono text-lg font-semibold text-white">{w.metricmind_answer ?? "N/A"}</div>
          <div className="text-[11px] text-slate-400 break-words">{result.metricmind.outcome?.status ?? "N/A"}</div>
          {result.metricmind.outcome?.match_type === "TOLERANCE_MATCH" && result.metricmind.outcome?.match_evaluation && (
            <div className="mt-0.5 font-mono text-[10px] text-amber-300 break-words">
              Within tolerance (diff {String(result.metricmind.outcome.match_evaluation.absolute_diff)}, {result.metricmind.outcome.match_evaluation.tolerance_rule})
            </div>
          )}
          {result.metricmind.outcome?.match_type === "SEMANTIC_MISMATCH" && (
            <div className="mt-0.5 font-mono text-[10px] text-rose-300 break-words">Semantic / population mismatch</div>
          )}
        </div>
        <div className="rounded-lg border border-border bg-canvas/60 p-3">
          <div className="text-[11px] uppercase tracking-wider text-slate-500">Absolute difference</div>
          <div className="mt-1 font-mono text-lg font-semibold text-white">{w.difference ? w.difference.absolute_formatted : "N/A"}</div>
          <div className="text-[11px] text-slate-400">
            {w.difference
              ? w.unit === "percent"
                ? "Rates differ in percentage points"
                : `Relative: ${w.difference.relative_formatted} (${w.difference.reference})`
              : "Requires two executed answers"}
          </div>
        </div>
        <div className="rounded-lg border border-border bg-canvas/60 p-3">
          <div className="text-[11px] uppercase tracking-wider text-slate-500">Official ground truth</div>
          <div className="mt-1 font-mono text-lg font-semibold text-emerald-400">
            {result.ground_truth_available ? w.ground_truth_formatted ?? "N/A" : "N/A"}
          </div>
          <div className="text-[11px] text-slate-400">{result.ground_truth_available ? "Computed from DuckDB" : "Not available for this question"}</div>
        </div>
      </div>

      {/* Business rule checklist */}
      {w.checklist.length > 0 ? (
        <div className="overflow-x-auto rounded-lg border border-border">
          <table className="w-full text-left text-xs">
            <thead className="bg-elevated text-slate-400">
              <tr>
                <th className="px-3 py-2 font-medium">Official business rule</th>
                <th className="px-3 py-2 font-medium">Standard (schema-only)</th>
                <th className="px-3 py-2 font-medium">MetricMind</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60">
              {w.checklist.map((c) => (
                <tr key={c.rule_id} className="align-top">
                  <td className="px-3 py-2 text-slate-200">
                    {c.label}
                    <div className="font-mono text-[10px] text-slate-500">{c.source_file} · v{c.metric_version}</div>
                  </td>
                  <td className="px-3 py-2"><RuleBadge status={c.standard.status} evidence={c.standard.evidence} /></td>
                  <td className="px-3 py-2"><RuleBadge status={c.metricmind.status} evidence={c.metricmind.evidence} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-xs text-slate-400">{w.checklist_note || "No deterministic rule checklist is available for this question."}</p>
      )}

      {w.official_definition && (
        <div className="rounded-lg border border-border bg-canvas/60 p-3 text-xs text-slate-300">
          <span className="font-semibold text-slate-200">Official definition{w.metric ? ` (${w.metric.metric_id} v${w.metric.version})` : ""}: </span>
          {w.official_definition}
          {w.definition_source && <span className="ml-1 font-mono text-[10px] text-slate-500">Source: {w.definition_source}</span>}
          {result.ground_truth_explanation && <p className="mt-1 text-slate-400">{result.ground_truth_explanation}</p>}
        </div>
      )}

      {/* Retrieved candidates vs cited vs verified */}
      {mm.retrieved_documents.length > 0 && (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          <div className="rounded-lg border border-border bg-canvas/60 p-3">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">Retrieved candidates ({mm.retrieved_documents.length})</div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {mm.retrieved_documents.map((d) => (
                <span key={d.document_id} className="rounded border border-border bg-elevated/60 px-2 py-0.5 font-mono text-[11px] text-slate-300" title={d.source_file}>
                  {d.document_id}
                </span>
              ))}
            </div>
            <p className="mt-2 text-[10px] text-slate-500">Returned by Qdrant hybrid retrieval; being retrieved does not mean it was used.</p>
          </div>
          <div className="rounded-lg border border-border bg-canvas/60 p-3">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">Cited by LLM ({cited.size})</div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {cited.size === 0 && <span className="text-[11px] text-slate-500">None cited</span>}
              {[...cited].map((id) => (
                <span key={id} className="rounded border border-emerald-500/40 bg-emerald-500/10 px-2 py-0.5 font-mono text-[11px] text-emerald-300">{id}</span>
              ))}
              {(w.invalid_cited_document_ids || []).map((id) => (
                <span key={id} className="rounded border border-rose-500/40 bg-rose-500/10 px-2 py-0.5 font-mono text-[11px] text-rose-300" title="Cited but not among retrieved documents">
                  {id} (not retrieved)
                </span>
              ))}
            </div>
            <p className="mt-2 text-[10px] text-slate-500">Validated against the retrieved document IDs.</p>
          </div>
          <div className="rounded-lg border border-border bg-canvas/60 p-3">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 flex items-center gap-1">
              <ShieldCheck className="h-3 w-3" /> Verified in SQL ({verifiedRules.length}/{checkedRules.length})
            </div>
            <ul className="mt-2 space-y-1 text-[11px] text-slate-300">
              {checkedRules.length === 0 && <li className="text-slate-500">{mm.business_rules?.note || "No rules checked."}</li>}
              {checkedRules.map((r) => (
                <li key={r.rule_id} className="flex items-start gap-1.5">
                  <span className={r.status === "satisfied" ? "text-emerald-400" : r.status === "conflicting" ? "text-rose-400" : "text-amber-300"}>●</span>
                  <span>{r.label}</span>
                </li>
              ))}
            </ul>
            <p className="mt-2 text-[10px] text-slate-500">Checked in the generated SQL by sqlglot AST inspection.</p>
          </div>
        </div>
      )}
      {w.support_note && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-200">{w.support_note}</div>
      )}

      <button
        type="button"
        onClick={() => setShowEvidence((v) => !v)}
        className="inline-flex items-center gap-1 text-xs font-medium text-qdrant-light hover:underline"
      >
        {showEvidence ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
        {showEvidence ? "Hide" : "Show"} SQL and evidence details
      </button>
      {showEvidence && (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
          <div>
            <div className="mb-1 text-[11px] uppercase tracking-wider text-slate-500">Standard SQL</div>
            <SqlCodeBlock sql={result.standard.sql} defaultExpanded />
          </div>
          <div>
            <div className="mb-1 text-[11px] uppercase tracking-wider text-slate-500">MetricMind SQL</div>
            <SqlCodeBlock sql={result.metricmind.sql} defaultExpanded />
          </div>
          {result.query_understanding && (
            <div className="lg:col-span-2 rounded-lg border border-border bg-canvas/60 p-3 text-[11px] text-slate-300">
              <div><span className="text-slate-500">Original question:</span> {result.query_understanding.original_question}</div>
              <div><span className="text-slate-500">Metric retrieval query:</span> {result.retrieval_queries?.metric_query ?? result.query_understanding.normalized_query}</div>
              <div>
                <span className="text-slate-500">Reporting period:</span> {result.query_understanding.reporting_period ?? "none detected"}
                {result.query_understanding.month_end && <span> · month-end {result.query_understanding.month_end}</span>}
              </div>
              {result.temporal_coverage && (
                <div><span className="text-slate-500">Dataset coverage:</span> {result.temporal_coverage.start_date} → {result.temporal_coverage.end_date}</div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
