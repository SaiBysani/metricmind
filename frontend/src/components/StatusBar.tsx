import { CheckCircle2, AlertTriangle, XCircle, Database, Cpu, Sparkles, Layers } from "lucide-react";
import type { HealthStatus } from "../types/api";

export function StatusBar({ health }: { health: HealthStatus | null }) {
  if (!health) {
    return (
      <div className="border-b border-border bg-surface/60 px-6 py-2 text-xs text-slate-400">
        Checking backend services...
      </div>
    );
  }

  const badge = (ok: boolean, label: string, detail: string, icon: React.ReactNode, warn = false) => (
    <div className="flex items-center gap-1.5 rounded-md border border-border bg-canvas/80 px-2.5 py-1">
      <span className={ok ? "text-emerald-400" : warn ? "text-amber-400" : "text-rose-400"}>
        {icon}
      </span>
      <span className="font-medium text-slate-200">{label}</span>
      <span className="text-slate-400">{detail}</span>
      {ok ? (
        <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
      ) : warn ? (
        <AlertTriangle className="h-3.5 w-3.5 text-amber-400" />
      ) : (
        <XCircle className="h-3.5 w-3.5 text-rose-400" />
      )}
    </div>
  );

  return (
    <div className="border-b border-border bg-surface/50 px-6 py-2">
      <div className="mx-auto flex max-w-[1400px] flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          {badge(
            health.qdrant_connected,
            "Qdrant",
            health.qdrant_connected ? `${health.indexed_documents} pts` : "offline",
            <Layers className="h-3.5 w-3.5" />
          )}
          {badge(
            health.duckdb_ready,
            "DuckDB",
            health.duckdb_ready ? `${health.physical_tables} tables` : "missing",
            <Database className="h-3.5 w-3.5" />
          )}
          {badge(
            health.embedding_model_loaded,
            "FastEmbed",
            health.embedding_model_loaded ? "MiniLM + BM25" : "unloaded",
            <Cpu className="h-3.5 w-3.5" />
          )}
          {badge(
            health.llm_configured,
            "LLM",
            health.llm_configured ? health.llm_model : "Not configured",
            <Sparkles className="h-3.5 w-3.5" />,
            true
          )}
        </div>
        <div className="flex items-center gap-3 font-mono text-[11px] text-slate-400">
          <span>
            verified: <strong className="text-slate-200">{health.active_verified_docs}</strong>
          </span>
          {health.stale_docs > 0 && (
            <span className="text-amber-400">stale: {health.stale_docs}</span>
          )}
          <span>
            knowledge: <strong className="text-slate-200">{health.knowledge_version}</strong>
          </span>
        </div>
      </div>
    </div>
  );
}
