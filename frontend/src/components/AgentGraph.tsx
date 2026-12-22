import type { RunEvent } from "../api";

export type AgentStatus = "waiting" | "running" | "done" | "failed";

const AGENTS = [
  { id: "read_portfolio_agent", label: "Portfolio reader", tools: "read · summary", x: 100 },
  { id: "search_agent", label: "Search agent", tools: "prices · Tavily", x: 300 },
  { id: "doc_writer_agent", label: "Report writer", tools: "draft · verify", x: 500 },
];
const SUP = { x: 300, y: 70, w: 200, h: 64 };
const NODE = { y: 300, w: 170, h: 92 };

export function deriveGraph(events: RunEvent[]) {
  const status: Record<string, AgentStatus> = {};
  const order: Record<string, number[]> = {};
  let decisions = 0;
  let active: string | null = null;
  let finished = false;
  for (const e of events) {
    if (e.type === "decision") {
      decisions = e.iteration;
      if (e.agent) {
        (order[e.agent] ??= []).push(e.iteration);
        active = e.agent;
      } else {
        active = null;
      }
    } else if (e.type === "agent_started") {
      status[e.agent] = "running";
    } else if (e.type === "agent_finished") {
      status[e.agent] = e.ok ? "done" : "failed";
      active = null;
    } else if (["done", "error", "cancelled"].includes(e.type)) {
      finished = true;
      active = null;
    }
  }
  return { status, order, decisions, active, finished };
}

const STATUS_LABEL: Record<AgentStatus, string> = {
  waiting: "Waiting",
  running: "Running…",
  done: "✓ Done",
  failed: "✕ Failed",
};

export function AgentGraph({ events }: { events: RunEvent[] }) {
  const { status, order, decisions, active, finished } = deriveGraph(events);
  return (
    <svg className="graph" viewBox="0 0 600 420" role="img"
      aria-label="Agent graph: the supervisor routes to three agents, each returns to it">
      <defs>
        <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
          <path d="M0,0 L10,5 L0,10 z" className="arrowhead" />
        </marker>
      </defs>
      {AGENTS.map((a) => {
        const x1 = SUP.x + (a.x - SUP.x) * 0.22;
        const y1 = SUP.y + SUP.h / 2;
        const y2 = NODE.y - NODE.h / 2 - 4;
        const isActive = active === a.id;
        const numbers = order[a.id] ?? [];
        const mx = (x1 + a.x) / 2;
        const my = (y1 + y2) / 2;
        return (
          <g key={a.id}>
            <line x1={x1} y1={y1} x2={a.x} y2={y2} markerEnd="url(#arrow)"
              className={`edge ${isActive ? "edge-active" : numbers.length ? "edge-used" : ""}`} />
            {numbers.map((n, i) => (
              <g key={n} transform={`translate(${mx + i * 26 - (numbers.length - 1) * 13},${my})`}>
                <rect x={-11} y={-11} width={22} height={22} rx={4}
                  className={`badge ${isActive && i === numbers.length - 1 ? "badge-active" : ""}`} />
                <text className="badge-text" textAnchor="middle" dy="4.5">{n}</text>
              </g>
            ))}
          </g>
        );
      })}
      <g transform={`translate(${SUP.x - SUP.w / 2},${SUP.y - SUP.h / 2})`}>
        <rect width={SUP.w} height={SUP.h} rx={8}
          className={`node ${finished ? "node-done" : decisions ? "node-running" : ""}`} />
        <text x={SUP.w / 2} y={22} textAnchor="middle" className="node-title">Supervisor</text>
        <text x={SUP.w / 2} y={39} textAnchor="middle" className="node-mono">team_supervisor</text>
        <text x={SUP.w / 2} y={55} textAnchor="middle" className="node-sub">
          {decisions ? `Decision ${decisions}` : "Idle"}
        </text>
      </g>
      {AGENTS.map((a) => {
        const s: AgentStatus = status[a.id] ?? "waiting";
        return (
          <g key={a.id} transform={`translate(${a.x - NODE.w / 2},${NODE.y - NODE.h / 2})`}>
            <rect width={NODE.w} height={NODE.h} rx={8} className={`node node-${s}`} />
            <text x={NODE.w / 2} y={22} textAnchor="middle" className="node-title">{a.label}</text>
            <text x={NODE.w / 2} y={40} textAnchor="middle" className="node-mono">{a.id}</text>
            <text x={NODE.w / 2} y={58} textAnchor="middle" className="node-sub">{a.tools}</text>
            <text x={NODE.w / 2} y={80} textAnchor="middle" className={`node-status status-${s}`}>
              {STATUS_LABEL[s]}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
