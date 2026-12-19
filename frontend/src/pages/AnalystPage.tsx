import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  CheckCircle2,
  AlertTriangle,
  Clock,
  FileCode2,
  History,
  Layers,
  Loader2,
  ShieldAlert,
  Sparkles,
  BookOpen,
} from "lucide-react";
import { api } from "../services/api";
import type { AnalystArmResult, CompareResponse, ReplaySummary } from "../types/api";
import { SqlCodeBlock } from "../components/SqlCodeBlock";
import { WhyAnswersDiffer } from "../components/WhyAnswersDiffer";

const EXAMPLE_QUESTIONS = [
  "How many active customers did we have in November 2026?",
  "What was our net revenue in November 2026?",
  "How many customers churned in October 2026?",
  "What percentage of trial users converted to paid plans?",
  "What was our average revenue per paying customer in November 2026?",
];

const LOADING_STAGES = [
  "Retrieving business definitions & verified SQL from Qdrant...",
  "Generating SQL for Standard and MetricMind arms...",
  "Validating SQL AST with sqlglot...",
  "Executing read-only queries against DuckDB...",
];


const OUTCOME_LABEL: Record<string, string> = {
  CORRECT: "Matches ground truth",
  INCORRECT: "Differs from ground truth",
  CLARIFICATION_REQUESTED: "Clarification requested",
  GENERATION_ERROR: "Generation error",
  VALIDATION_ERROR: "Validation error",
  EXECUTION_ERROR: "Execution error",
  EXECUTED_UNVERIFIED: "Executed (no ground truth)",
  RETRIEVAL_ERROR: "Retrieval error",
  LLM_NOT_CONFIGURED: "LLM not configured",
};

export function formatLatency(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "N/A";
  if (ms >= 1000) return `${(ms / 1000).toFixed(2)} s`;
  return `${ms.toFixed(2)} ms`;
}

export function formatTokens(n: number | null | undefined): string {
  if (n === null || n === undefined) return "N/A";
  return Math.round(n).toLocaleString("en-US");
}

export function AnalystPage({ initialQuestion }: { initialQuestion?: string }) {
  const [question, setQuestion] = useState(
    initialQuestion || EXAMPLE_QUESTIONS[0]
  );
  const [loading, setLoading] = useState(false);
  const [stageIdx, setStageIdx] = useState(0);
  const [saveReplay, setSaveReplay] = useState(false);
  const [result, setResult] = useState<CompareResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showRetrieval, setShowRetrieval] = useState(false);
  const [replays, setReplays] = useState<ReplaySummary[]>([]);
  const requestSeq = useRef(0);

  useEffect(() => {
    if (initialQuestion) {
      setQuestion(initialQuestion);
    }
  }, [initialQuestion]);

  useEffect(() => {
    api.listReplays().then((r) => setReplays(r.replays)).catch(() => {});
  }, [result]);

  useEffect(() => {
    if (!loading) return;
    setStageIdx(0);
    const interval = setInterval(() => {
      setStageIdx((prev) => (prev + 1 < LOADING_STAGES.length ? prev + 1 : prev));
    }, 900);
    return () => clearInterval(interval);
  }, [loading]);

  const handleRun = async (qOverride?: string) => {
    const q = (qOverride ?? question).trim();
    if (!q) return;
    const seq = ++requestSeq.current;
    setQuestion(q);
    setLoading(true);
    setError(null);
    try {
      const res = await api.compareAnalysts(q, 6, saveReplay);
      if (seq !== requestSeq.current) return; // stale response: a newer question was submitted
      setResult(res);
    } catch (e: any) {
      if (seq !== requestSeq.current) return;
      setError(e?.message || "Failed to run comparison.");
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  };

  const handleLoadReplay = async (filename: string) => {
    if (!filename) return;
    const seq = ++requestSeq.current;
    setLoading(true);
    setError(null);
    try {
      const res = await api.getReplay(filename);
      if (seq !== requestSeq.current) return;
      setQuestion(res.question);
      setResult(res);
    } catch (e: any) {
      if (seq !== requestSeq.current) return;
      setError(e?.message || "Failed to load replay.");
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  };

  const renderArm = (arm: AnalystArmResult, isMetricMind: boolean) => {
    const status = arm.outcome?.status;
    const answerText = !arm.llm_available
      ? "LLM Not Configured"
      : status === "CLARIFICATION_REQUESTED" || arm.needs_clarification
      ? "Clarification Requested"
      : arm.execution?.success
      ? arm.formatted_answer ?? arm.execution.formatted_answer
      : status === "VALIDATION_ERROR" || arm.safety_error
      ? "Blocked by SQL Safety"
      : status === "GENERATION_ERROR"
      ? "Generation Error"
      : status === "RETRIEVAL_ERROR"
      ? "Retrieval Error"
      : "Execution Error";

    const outcomeBadge = status ? (
      <span
        className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium ${(
          status === "CORRECT"
            ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-400"
            : status === "INCORRECT"
            ? "border-amber-500/30 bg-amber-500/10 text-amber-300"
            : status === "CLARIFICATION_REQUESTED" || status === "EXECUTED_UNVERIFIED"
            ? "border-sky-500/30 bg-sky-500/10 text-sky-300"
            : "border-rose-500/30 bg-rose-500/10 text-rose-300"
        )}`}
        title={arm.outcome?.failure_reason || arm.outcome?.reason || status}
      >
        {status === "CORRECT" ? <CheckCircle2 className="h-3.5 w-3.5" /> : <AlertTriangle className="h-3.5 w-3.5" />}
        {OUTCOME_LABEL[status] || status}
      </span>
    ) : null;

    const verifiedBadge = outcomeBadge ?? (
      arm.ground_truth_match === true ? (
        <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-xs font-medium text-emerald-400">
          <CheckCircle2 className="h-3.5 w-3.5" /> Matches Ground Truth
        </span>
      ) : arm.ground_truth_match === false ? (
        <span className="inline-flex items-center gap-1 rounded-full border border-amber-500/30 bg-amber-500/10 px-2.5 py-0.5 text-xs font-medium text-amber-300">
          <AlertTriangle className="h-3.5 w-3.5" /> Diverges from Official Metric
        </span>
      ) : null
    );

    return (
      <div
        className={`flex flex-col rounded-xl border p-5 ${
          isMetricMind
            ? "border-qdrant/40 bg-surface shadow-[0_0_40px_-15px_rgba(220,36,76,0.2)]"
            : "border-border bg-surface"
        }`}
      >
        <div className="flex items-start justify-between gap-2 pb-3 border-b border-border/80">
          <div>
            <div className="flex items-center gap-2">
              {isMetricMind ? (
                <Layers className="h-4 w-4 text-qdrant-light" />
              ) : (
                <Sparkles className="h-4 w-4 text-slate-400" />
              )}
              <h3 className="text-sm font-semibold text-white">
                {isMetricMind ? "MetricMind" : "Standard AI Analyst"}
              </h3>
            </div>
            <p className="mt-0.5 text-xs text-slate-400">
              {isMetricMind
                ? "Physical schema + Qdrant Hybrid RRF business context"
                : "Physical schema only (no retrieved business definitions)"}
            </p>
          </div>
          {verifiedBadge}
        </div>

        {/* Big Answer Display */}
        <div className="my-4">
          <div className="text-3xl font-bold tracking-tight text-white font-mono">
            {answerText}
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-slate-400">
            {arm.execution && (
              <span className="inline-flex items-center gap-1">
                <Clock className="h-3.5 w-3.5" /> SQL: {formatLatency(arm.execution.execution_time_ms)}
              </span>
            )}
            {arm.generation_latency_ms > 0 && (
              <span>LLM: {formatLatency(arm.generation_latency_ms)}</span>
            )}
            {isMetricMind && (
              <span className="text-qdrant-light">
                Qdrant: {formatLatency(arm.retrieval_latency_ms)}
              </span>
            )}
            {arm.input_tokens != null && (
              <span className="font-mono text-[11px] text-slate-500">
                {formatTokens(arm.input_tokens)} in / {formatTokens(arm.output_tokens)} out tok
              </span>
            )}
          </div>
        </div>

        {/* Error or Clarification */}
        {arm.outcome && arm.outcome.status !== "CORRECT" && arm.outcome.status !== "CLARIFICATION_REQUESTED" && arm.outcome.failure_reason && !arm.error && !arm.safety_error && (
          <div className={`mb-3 rounded-lg border p-3 text-xs ${(arm.outcome.status === "INCORRECT" ? "border-amber-500/30 bg-amber-500/10 text-amber-200" : "border-rose-500/30 bg-rose-500/10 text-rose-300")}`}>
            <span className="font-mono">{arm.outcome.status}</span>: {arm.outcome.failure_reason}
          </div>
        )}
        {arm.outcome?.status === "EXECUTED_UNVERIFIED" && (
          <div className="mb-3 rounded-lg border border-sky-500/30 bg-sky-500/10 p-3 text-xs text-sky-200">
            Executed successfully. No independent ground truth exists for this question, so the answer is not labeled correct or incorrect.
          </div>
        )}
        {arm.error && (
          <div className="mb-3 rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">
            {arm.error}
          </div>
        )}
        {arm.safety_error && (
          <div className="mb-3 flex items-start gap-2 rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">
            <ShieldAlert className="h-4 w-4 shrink-0 mt-0.5" />
            <span>{arm.safety_error}</span>
          </div>
        )}
        {arm.needs_clarification && arm.clarification_question && (
          <div className="mb-3 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
            {arm.clarification_question}
          </div>
        )}

        {/* Business Logic Summary */}
        {arm.explanation && (
          <p className="mb-3 text-xs leading-relaxed text-slate-300">
            {arm.explanation}
          </p>
        )}

        {/* MetricMind Provenance Strip */}
        {isMetricMind && arm.retrieved_documents.length > 0 && (
          <div className="mb-3 rounded-lg border border-border bg-canvas/60 p-3">
            <div className="flex items-center justify-between text-xs">
              <div className="flex items-center gap-2 text-slate-200 font-medium">
                <BookOpen className="h-3.5 w-3.5 text-qdrant-light" />
                <span>
                  Retrieved candidates: {arm.retrieved_documents.length} ({arm.verified_sql_count} verified SQL) · Cited by LLM: {arm.validated_citations.length}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setShowRetrieval((v) => !v)}
                className="text-xs font-medium text-qdrant-light hover:underline"
              >
                {showRetrieval ? "Hide retrieval" : "Show retrieval"}
              </button>
            </div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {arm.retrieved_documents.map((doc) => (
                <span
                  key={doc.document_id}
                  className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] font-mono ${
                    arm.validated_citations.includes(doc.document_id)
                      ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                      : "border-border bg-elevated/60 text-slate-300"
                  }`}
                  title={`${doc.source_file} (RRF: ${doc.score})`}
                >
                  {doc.document_id}
                </span>
              ))}
            </div>
          </div>
        )}

        {/* Expandable SQL */}
        <SqlCodeBlock sql={arm.sql} defaultExpanded={false} />

        {/* Multi-row table preview if applicable */}
        {arm.execution?.success && arm.execution.row_count > 1 && (
          <div className="mt-3 overflow-x-auto rounded-lg border border-border">
            <table className="w-full text-left text-xs">
              <thead className="bg-elevated text-slate-400">
                <tr>
                  {arm.execution.columns.map((c) => (
                    <th key={c} className="px-2.5 py-1.5 font-mono font-medium">
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-border/60 font-mono">
                {arm.execution.rows.slice(0, 8).map((row, idx) => (
                  <tr key={idx}>
                    {row.map((cell, ci) => (
                      <td key={ci} className="px-2.5 py-1.5 text-slate-200">
                        {String(cell ?? "NULL")}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="space-y-5">
      {/* Hero Header */}
      <div className="flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white sm:text-3xl">
            Your AI analyst knows SQL.{" "}
            <span className="text-qdrant-light">Does it know your business?</span>
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            Side-by-side comparison using the identical LLM, physical DuckDB schema, and SQL rules — differing only by Qdrant hybrid business context.
          </p>
        </div>

        {replays.length > 0 && (
          <div className="flex items-center gap-2">
            <History className="h-4 w-4 text-slate-400" />
            <select
              onChange={(e) => handleLoadReplay(e.target.value)}
              defaultValue=""
              className="rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-slate-300 focus:border-qdrant focus:outline-none"
            >
              <option value="">Replay Previous Run...</option>
              {replays.map((r) => (
                <option key={r.filename} value={r.filename}>
                  [Recorded] {r.question.slice(0, 48)} ({r.model})
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {/* Query Input Bar */}
      <div className="rounded-xl border border-border bg-surface p-4">
        <div className="flex flex-col gap-3 sm:flex-row">
          <input
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleRun()}
            placeholder="Ask a NovaMetrics business question (e.g., How many active customers did we have in November 2026?)"
            className="flex-1 rounded-lg border border-border bg-canvas px-4 py-2.5 text-sm text-white placeholder-slate-500 focus:border-qdrant focus:outline-none"
          />
          <button
            type="button"
            disabled={loading}
            onClick={() => handleRun()}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-qdrant px-5 py-2.5 text-sm font-semibold text-white hover:bg-qdrant-light disabled:opacity-60 transition"
          >
            {loading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" /> Running...
              </>
            ) : (
              <>
                Compare Answers <ArrowRight className="h-4 w-4" />
              </>
            )}
          </button>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            {EXAMPLE_QUESTIONS.map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => handleRun(q)}
                className="rounded-md border border-border bg-canvas/70 px-2.5 py-1 text-xs text-slate-300 hover:border-qdrant/50 hover:text-white transition"
              >
                {q}
              </button>
            ))}
          </div>
          <label className="flex items-center gap-1.5 text-xs text-slate-400 cursor-pointer">
            <input
              type="checkbox"
              checked={saveReplay}
              onChange={(e) => setSaveReplay(e.target.checked)}
              className="rounded border-border bg-canvas accent-[#dc244c]"
            />
            Save run for Replay
          </label>
        </div>
      </div>

      {/* Loading Stage Indicator */}
      {loading && (
        <div className="flex items-center gap-3 rounded-xl border border-qdrant/30 bg-surface px-4 py-3 text-sm text-slate-200">
          <Loader2 className="h-4 w-4 animate-spin text-qdrant-light" />
          <span>{LOADING_STAGES[stageIdx]}</span>
        </div>
      )}

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-4 text-sm text-rose-300">
          {error}
        </div>
      )}

      {/* Mode banner: live vs recorded replay */}
      {result && !loading && (
        result.is_replay ? (
          <div className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-4 py-2.5 text-xs ${(result.replay_warning ? "border-rose-500/40 bg-rose-500/10 text-rose-200" : "border-amber-500/40 bg-amber-500/10 text-amber-200")}`}>
            <span className="flex items-center gap-2">
              <History className="h-3.5 w-3.5" />
              <strong className="rounded bg-canvas/50 px-1.5 py-0.5 uppercase tracking-wider">Recorded Replay</strong>
              Recorded {new Date(result.replay_recorded_at || result.timestamp).toLocaleString()} · {result.model} · knowledge version {result.knowledge_version}.
              No LLM call was made for this view.
            </span>
            {result.replay_warning && (
              <span className="font-semibold">Stale replay: {result.replay_warning}</span>
            )}
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-200">
            <span className="inline-block h-2 w-2 rounded-full bg-emerald-400" />
            <strong className="rounded bg-canvas/50 px-1.5 py-0.5 uppercase tracking-wider">Live Run</strong>
            Executed {new Date(result.timestamp).toLocaleString()} · {result.model} · knowledge version {result.knowledge_version}
            {result.retrieval_queries && (
              <span className="text-emerald-100/80">
                · metric retrieval query: {result.retrieval_queries.applied ? "normalized (reporting period separated)" : "raw"}
              </span>
            )}
          </div>
        )
      )}

      {/* Side-by-Side Comparison Panels */}
      {result && (
        <>
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            {renderArm(result.standard, false)}
            {renderArm(result.metricmind, true)}
          </div>

          {/* Why the Answers Differ (V2) */}
          <WhyAnswersDiffer result={result} />

          {/* Expandable Retrieved Context Inspector */}
          {showRetrieval && result.metricmind.retrieved_documents.length > 0 && (
            <div className="rounded-xl border border-qdrant/30 bg-surface p-4">
              <div className="flex items-center justify-between pb-3 border-b border-border">
                <h4 className="text-sm font-semibold text-white flex items-center gap-2">
                  <FileCode2 className="h-4 w-4 text-qdrant-light" />
                  Retrieved Qdrant Context ({result.metricmind.retrieval_method} — {result.metricmind.retrieval_latency_ms}ms)
                </h4>
                <span className="text-xs text-slate-400">
                  RRF scores are ranking scores, not SQL correctness probabilities.
                </span>
              </div>
              <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
                {result.metricmind.retrieved_documents.map((doc) => (
                  <div
                    key={doc.document_id}
                    className="rounded-lg border border-border bg-canvas/80 p-3 text-xs"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-white">{doc.title}</span>
                      <span className="rounded bg-elevated px-1.5 py-0.5 font-mono text-[10px] text-qdrant-light">
                        {doc.score_type}: {doc.score.toFixed(4)}
                      </span>
                    </div>
                    <div className="mt-1 flex flex-wrap gap-2 font-mono text-[11px] text-slate-400">
                      <span>{doc.document_type}</span>
                      <span>•</span>
                      <span>{doc.team}</span>
                      <span>•</span>
                      <span>v{doc.version}</span>
                      <span>•</span>
                      <span>{doc.source_file}</span>
                    </div>
                    <p className="mt-2 text-slate-300 leading-relaxed whitespace-pre-line">
                      {doc.excerpt}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
