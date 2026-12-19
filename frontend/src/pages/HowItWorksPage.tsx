import { useEffect, useState } from "react";
import { Check, Copy, Code2, ArrowRight } from "lucide-react";
import { api } from "../services/api";

const CONCEPTS = [
  {
    title: "1. Why Valid SQL Can Still Be Wrong",
    body: "LLMs know SQL syntax, but enterprise warehouses contain overlapping tables, legacy columns, and team-specific KPI rules. Both queries execute cleanly — only one matches Finance's approved business definition.",
  },
  {
    title: "2. Dense Embeddings (Semantic Meaning)",
    body: "FastEmbed's all-MiniLM-L6-v2 maps business descriptions and questions into 384-dimensional vectors. Cosine similarity captures paraphrases like 'customers who stopped paying' -> 'Customer Churn (Logo Churn)'.",
  },
  {
    title: "3. BM25 Sparse Retrieval (Exact Identifiers)",
    body: "FastEmbed's Qdrant/bm25 with server-side IDF in Qdrant excels when a user types exact warehouse tokens such as subscription_status, recognized_amount, or customer_snapshot.",
  },
  {
    title: "4. Native Hybrid Search + Reciprocal Rank Fusion",
    body: "Qdrant's Query API runs dense and sparse prefetch branches in one request and merges them with FusionQuery(Fusion.RRF) — combining semantic recall and exact lexical precision without brittle score normalization.",
  },
  {
    title: "5. Metadata Filtering Excludes Untrusted Knowledge",
    body: "Payload indexes on verified, status, team, and document_type filter out deprecated, draft, and stale records inside both prefetch branches before ranking.",
  },
  {
    title: "6. Git as Source of Truth, Qdrant as Retrieval Index",
    body: "Metrics, schema guides, and verified SQL live as reviewable YAML/SQL files in Git. Deterministic UUID5 point IDs and content hashes make reindexing idempotent and invalidate stale SQL automatically.",
  },
  {
    title: "7. Honest Boundaries & Limitations",
    body: "When a catalog has only 5 metrics, putting everything in the prompt can work. Qdrant shines as catalogs scale to hundreds or thousands of definitions, teams, and verified queries — and even perfect retrieval cannot guarantee zero LLM SQL mistakes.",
  },
];

export function HowItWorksPage() {
  const [code, setCode] = useState("");
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    api.getRetrievalCode().then((r) => setCode(r.code)).catch(() => {});
  }, []);

  const handleCopy = async () => {
    await navigator.clipboard.writeText(code);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-white">How MetricMind Works</h1>
        <p className="mt-1 text-sm text-slate-400">
          Direct official Qdrant Python client — no black-box orchestration frameworks, so every retrieval decision is visible and reusable.
        </p>
      </div>

      {/* Compact Architecture Flow */}
      <div className="rounded-xl border border-border bg-surface p-4">
        <div className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-3">
          End-to-End Architecture
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs font-mono">
          {[
            "Git YAML/SQL",
            "FastEmbed (MiniLM + BM25)",
            "Qdrant (metricmind_knowledge)",
            "Hybrid RRF + Metadata Filter",
            "Structured LLM Prompt",
            "sqlglot AST Safety",
            "Read-Only DuckDB",
          ].map((step, i, arr) => (
            <div key={step} className="flex items-center gap-2">
              <span className="rounded-md border border-border bg-canvas px-2.5 py-1.5 text-slate-200">
                {step}
              </span>
              {i < arr.length - 1 && <ArrowRight className="h-3.5 w-3.5 text-qdrant-light" />}
            </div>
          ))}
        </div>
      </div>

      {/* Actual Qdrant Python Query Code */}
      <div className="rounded-xl border border-qdrant/30 bg-surface overflow-hidden">
        <div className="flex items-center justify-between px-4 py-2.5 border-b border-border bg-elevated/40">
          <div className="flex items-center gap-2 text-xs font-semibold text-white">
            <Code2 className="h-4 w-4 text-qdrant-light" />
            Actual Qdrant Hybrid Retrieval Code Used by MetricMind
          </div>
          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex items-center gap-1 rounded border border-border bg-canvas px-2.5 py-1 text-xs text-slate-300 hover:text-white"
          >
            {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
            {copied ? "Copied" : "Copy Python"}
          </button>
        </div>
        <pre className="p-4 text-xs leading-relaxed text-slate-200 overflow-x-auto">
          <code>{code}</code>
        </pre>
      </div>

      {/* Developer Education Cards */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {CONCEPTS.map((c) => (
          <div key={c.title} className="rounded-xl border border-border bg-surface p-4">
            <h3 className="text-sm font-semibold text-white">{c.title}</h3>
            <p className="mt-1.5 text-xs leading-relaxed text-slate-400">{c.body}</p>
          </div>
        ))}
      </div>
    </div>
  );
}
