import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle, CheckCircle2, CircleDot, GitBranch, Info, PlayCircle, RotateCcw, Scissors,
  Search, ShieldAlert, ShieldCheck, Wrench, XCircle, BarChart3, Wallet,
} from "lucide-react";
import { money, pct, type RunEvent } from "../api";

const NAMES: Record<string, string> = {
  read_portfolio_agent: "Portfolio reader",
  search_agent: "Search agent",
  doc_writer_agent: "Report writer",
};
const HIDDEN = new Set(["llm_call", "search_done"]);
const KEY = new Set([
  "run_started", "decision", "guard", "portfolio_invalid", "verification", "revision", "cleanup",
  "done", "error", "cancelled",
]);

const clock = (s: number) => {
  const t = Math.floor(s);
  return `+${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
};

function Item({ e }: { e: RunEvent }) {
  const row = (icon: React.ReactNode, title: React.ReactNode, body?: React.ReactNode, tone = "") => (
    <li className={`tl-item ${tone} ${KEY.has(e.type) ? "tl-key" : "tl-minor"}`}>
      <span className="tl-time">{clock(e.elapsed)}</span>
      <span className="tl-icon">{icon}</span>
      <div className="tl-body">
        <div className="tl-title">{title}</div>
        {body && <div className="tl-text">{body}</div>}
      </div>
    </li>
  );
  switch (e.type) {
    case "run_started":
      return row(<PlayCircle size={16} />, "Analysis started", e.request);
    case "decision":
      return row(<GitBranch size={16} />,
        <>Supervisor → {e.agent ? NAMES[e.agent] ?? e.agent : "finish"}</>, e.reason, "tone-decision");
    case "guard":
      return row(<ShieldAlert size={16} />, `Guard: "${e.proposed}" corrected to "${e.corrected}"`,
        e.reason, "tone-warn");
    case "agent_started":
      return row(<CircleDot size={12} />, `${NAMES[e.agent] ?? e.agent} starts`);
    case "agent_finished":
      return row(e.ok ? <CheckCircle2 size={16} /> : <XCircle size={16} />,
        `${NAMES[e.agent] ?? e.agent} ${e.ok ? "finished" : "failed"}`, undefined, e.ok ? "" : "tone-error");
    case "tool":
      return row(<Wrench size={15} />, <>Tool <code>{e.name}</code></>,
        <code className="mono-small">
          {Object.entries(e.args ?? {}).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(", ") : v}`).join(" · ")}
        </code>);
    case "summary":
      return row(<Wallet size={15} />, "Portfolio summary",
        `${money(e.summary.total_invested)} invested · ${e.summary.security_count} securities · ` +
        `${e.summary.sector_count} sectors · largest ${e.summary.top_position.symbol} ${pct(e.summary.top_position.weight_pct)}`);
    case "performance":
      return row(<BarChart3 size={15} />, "Performance computed",
        `Value ${money(e.value)} · gain ${money(e.gain)} (${pct(e.gain_pct)})`);
    case "search":
      return row(<Search size={15} />, `Search ${e.index}/${e.total}`,
        <><code className="mono-query">{e.query}</code>
          <div className={e.added ? "added" : "reason"}>Reason: {e.reason}</div></>);
    case "portfolio_invalid":
      return row(<XCircle size={16} />, `Portfolio rejected: ${e.message}`,
        <ul>{e.problems.map((p: string) => <li key={p}>{p}</li>)}</ul>, "tone-error");
    case "verification": {
      const n = e.problems.length;
      return row(n ? <AlertTriangle size={16} /> : <ShieldCheck size={16} />,
        `Verification of the ${e.round === 1 ? "draft" : "revision"}: ${n ? `${n} problem${n > 1 ? "s" : ""}` : "no problem"}`,
        n ? <ul>{e.problems.map((p: any, i: number) => (
          <li key={i}><b>{p.field}</b>: {p.reason}{p.sentence && <> <q>{p.sentence}</q></>}</li>))}</ul> : undefined,
        n ? "tone-warn" : "tone-ok");
    }
    case "revision":
      return row(<RotateCcw size={16} />, "Revision requested from the writer",
        `${e.count} problem${e.count > 1 ? "s" : ""} to fix.`, "tone-warn");
    case "cleanup":
      return row(<Scissors size={16} />, "Final clean-up",
        <ul>
          {e.removed.map((r: string) => <li key={r}>Removed: {r}</li>)}
          {e.completed.map((c: string) => <li key={c}>Completed by Python: {c}</li>)}
        </ul>, "tone-warn");
    case "notice":
      return row(e.level === "info" ? <Info size={15} /> : <AlertTriangle size={15} />, e.message,
        undefined, e.level === "info" ? "" : "tone-warn");
    case "done":
      return row(<CheckCircle2 size={16} />, "Analysis finished", undefined, "tone-ok");
    case "cancelled":
      return row(<XCircle size={16} />, "Analysis cancelled", undefined, "tone-warn");
    case "error":
      return row(<XCircle size={16} />, "Analysis stopped", e.message, "tone-error");
    default:
      return null;
  }
}

export function Timeline({ events }: { events: RunEvent[] }) {
  const [filter, setFilter] = useState<"all" | "key">("all");
  const box = useRef<HTMLElement>(null);
  const shown = events.filter((e) => !HIDDEN.has(e.type) && (filter === "all" || KEY.has(e.type)));
  // Follows new events inside the card only, unless the user has scrolled up to read.
  useEffect(() => {
    const el = box.current;
    if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 160) el.scrollTop = el.scrollHeight;
  }, [shown.length]);
  return (
    <section className="card timeline" ref={box}>
      <header className="card-head">
        <h2>Timeline</h2>
        <div className="segmented small" role="group" aria-label="Filter">
          <button className={filter === "all" ? "on" : ""} onClick={() => setFilter("all")}>All</button>
          <button className={filter === "key" ? "on" : ""} onClick={() => setFilter("key")}>Decisions &amp; checks</button>
        </div>
      </header>
      {shown.length === 0 ? (
        <p className="empty">Start an analysis to watch the agents work.</p>
      ) : (
        <ol className="tl">{shown.map((e) => <Item key={e.seq} e={e} />)}</ol>
      )}
    </section>
  );
}
