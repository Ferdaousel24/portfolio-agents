import { useState } from "react";
import { ChevronDown, ChevronRight, Play, Square, Upload } from "lucide-react";
import { money, pct, type Mode, type Summary } from "../api";

export const UPLOAD = "__upload__";

type Props = {
  mode: Mode;
  setMode: (m: Mode) => void;
  portfolios: string[];
  portfolio: string;
  setPortfolio: (p: string) => void;
  uploadName: string | null;
  onUpload: (file: File) => void;
  question: string;
  setQuestion: (q: string) => void;
  instruction: string;
  setInstruction: (q: string) => void;
  running: boolean;
  canStart: boolean;
  onStart: () => void;
  onCancel: () => void;
  summary: Summary | null;
};

const MODES: { id: Mode; label: string }[] = [
  { id: "report", label: "Full report" },
  { id: "market", label: "Market question" },
  { id: "free", label: "Free question" },
];

export function RequestPanel(p: Props) {
  const [open, setOpen] = useState(false);
  const examples = p.portfolios.filter((n) => !n.startsWith("invalid"));
  const errorExamples = p.portfolios.filter((n) => n.startsWith("invalid"));
  const radio = (value: string, label: React.ReactNode) => (
    <label className="radio" key={value}>
      <input type="radio" name="portfolio" checked={p.portfolio === value} disabled={p.running}
        onChange={() => p.setPortfolio(value)} />
      {label}
    </label>
  );
  return (
    <aside className="panel">
      <h3>Request type</h3>
      <div className="segmented" role="group" aria-label="Request type">
        {MODES.map((m) => (
          <button key={m.id} className={p.mode === m.id ? "on" : ""} disabled={p.running}
            onClick={() => p.setMode(m.id)}>{m.label}</button>
        ))}
      </div>

      {p.mode !== "market" && (
        <>
          <h3>Portfolio{p.mode === "free" && <span className="muted"> (optional)</span>}</h3>
          <div className="radios">
            {p.mode === "free" && radio("", <span>None</span>)}
            {examples.map((n) => radio(n, <code>{n}</code>))}
            <label className="radio">
              <input type="radio" name="portfolio" checked={p.portfolio === UPLOAD} disabled={p.running}
                onChange={() => p.setPortfolio(UPLOAD)} />
              <span className="upload">
                <Upload size={14} /> {p.uploadName ? <code>{p.uploadName}</code> : "Upload a JSON file"}
                <input type="file" accept=".json,application/json" disabled={p.running}
                  onChange={(e) => e.target.files?.[0] && p.onUpload(e.target.files[0])} />
              </span>
            </label>
          </div>
          {errorExamples.length > 0 && (
            <>
              <div className="sub-label">Error example</div>
              <div className="radios">{errorExamples.map((n) => radio(n, <code>{n}</code>))}</div>
            </>
          )}
        </>
      )}

      {p.mode === "report" ? (
        <>
          <h3>Extra instruction <span className="muted">(optional)</span></h3>
          <textarea value={p.instruction} maxLength={400} disabled={p.running}
            placeholder="e.g. Focus on interest-rate risk" onChange={(e) => p.setInstruction(e.target.value)} />
        </>
      ) : (
        <>
          <h3>Question</h3>
          <textarea value={p.question} maxLength={800} disabled={p.running}
            placeholder={p.mode === "market" ? "e.g. What is happening in the energy sector?" : "Ask anything about the market or the portfolio"}
            onChange={(e) => p.setQuestion(e.target.value)} />
        </>
      )}

      {p.running ? (
        <button className="btn secondary wide" onClick={p.onCancel}><Square size={15} /> Cancel</button>
      ) : (
        <button className="btn primary wide" disabled={!p.canStart} onClick={p.onStart}>
          <Play size={15} /> Start the analysis
        </button>
      )}

      {p.summary && (
        <div className="summary">
          <div className="stat"><span>Total invested</span><strong className="big">{money(p.summary.total_invested)}</strong></div>
          <div className="stat-row">
            <div className="stat"><span>Securities</span><strong>{p.summary.security_count}</strong></div>
            <div className="stat"><span>Sectors</span><strong>{p.summary.sector_count}</strong></div>
          </div>
          <div className="stat"><span>Largest position, at cost</span>
            <strong>{p.summary.top_position.symbol} {pct(p.summary.top_position.weight_pct)}</strong></div>
          <button className="link" onClick={() => setOpen(!open)}>
            {open ? <ChevronDown size={15} /> : <ChevronRight size={15} />} Positions
          </button>
          {open && (
            <table className="mini">
              <thead><tr><th>Symbol</th><th>Sector</th><th>Weight</th></tr></thead>
              <tbody>{p.summary.positions.map((x) => (
                <tr key={x.symbol}><td>{x.symbol}</td><td>{x.sector}</td><td>{pct(x.weight_pct)}</td></tr>
              ))}</tbody>
            </table>
          )}
        </div>
      )}
    </aside>
  );
}
