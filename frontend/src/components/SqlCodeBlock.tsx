import { useState } from "react";
import { Check, Copy, ChevronDown, ChevronRight, Code2 } from "lucide-react";

export function SqlCodeBlock({
  sql,
  defaultExpanded = false,
  title = "Generated SQL",
}: {
  sql: string;
  defaultExpanded?: boolean;
  title?: string;
}) {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const [copied, setCopied] = useState(false);

  if (!sql) return null;

  const handleCopy = async () => {
    await navigator.clipboard.writeText(sql);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  return (
    <div className="rounded-lg border border-border bg-canvas/90 overflow-hidden">
      <div className="flex items-center justify-between px-3 py-2 border-b border-border/70 bg-elevated/40">
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="flex items-center gap-1.5 text-xs font-medium text-slate-300 hover:text-white"
        >
          {expanded ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
          <Code2 className="h-3.5 w-3.5 text-slate-400" />
          <span>{title}</span>
        </button>
        <button
          type="button"
          onClick={handleCopy}
          className="flex items-center gap-1 rounded px-2 py-0.5 text-[11px] text-slate-400 hover:bg-border/50 hover:text-white transition"
        >
          {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
          {copied ? "Copied" : "Copy SQL"}
        </button>
      </div>
      {expanded && (
        <pre className="p-3 text-xs leading-relaxed text-slate-200 overflow-x-auto whitespace-pre-wrap">
          <code>{sql}</code>
        </pre>
      )}
    </div>
  );
}
