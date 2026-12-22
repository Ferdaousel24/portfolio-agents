import { useCallback, useEffect, useRef, useState } from "react";
import { FlaskConical, Moon, RotateCw, Sun, X } from "lucide-react";
import { api, ApiError, type Health, type Mode, type Result, type RunEvent, type Summary } from "./api";
import { AgentGraph } from "./components/AgentGraph";
import { Timeline } from "./components/Timeline";
import { ReportView } from "./components/ReportView";
import { RequestPanel, UPLOAD } from "./components/RequestPanel";

type Banner = { message: string; problems: string[] } | null;
type StartBody = Parameters<typeof api.start>[0];

const fmtDuration = (s: number) =>
  `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

export default function App() {
  const [theme, setTheme] = useState<"light" | "dark">(
    () => (localStorage.getItem("theme") as "light" | "dark") ??
      (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  const [health, setHealth] = useState<Health | null>(null);
  const [portfolios, setPortfolios] = useState<string[]>([]);
  const [mode, setMode] = useState<Mode>("report");
  const [portfolio, setPortfolio] = useState("balanced.json");
  const [upload, setUpload] = useState<{ name: string; holdings: unknown[] } | null>(null);
  const [question, setQuestion] = useState("");
  const [instruction, setInstruction] = useState("");
  const [summary, setSummary] = useState<Summary | null>(null);
  const [banner, setBanner] = useState<Banner>(null);

  const [runId, setRunId] = useState<string | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [tab, setTab] = useState<"live" | "report">("live");
  const [now, setNow] = useState(0);
  const lastBody = useRef<StartBody | null>(null);
  const source = useRef<EventSource | null>(null);
  const startedAt = useRef(0);
  const mainRef = useRef<HTMLElement>(null);

  useEffect(() => {
    mainRef.current?.scrollTo({ top: 0 });
  }, [tab]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("theme", theme);
  }, [theme]);

  useEffect(() => {
    api.health().then(setHealth).catch((e: ApiError) => setBanner({ message: e.message, problems: [] }));
    api.portfolios().then((list) => setPortfolios(list.map((p) => p.name))).catch(() => {});
  }, []);

  // Summary of the selected portfolio, shown in the side panel.
  useEffect(() => {
    if (mode === "market" || !portfolio) return setSummary(null);
    if (portfolio === UPLOAD) {
      if (!upload) return setSummary(null);
      api.validate(upload.holdings).then(setSummary).catch((e: ApiError) => {
        setSummary(null);
        setBanner({ message: `Upload rejected: ${e.message}`, problems: e.problems });
      });
      return;
    }
    api.portfolio(portfolio).then(setSummary).catch(() => setSummary(null));
  }, [portfolio, upload, mode]);

  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setNow((performance.now() - startedAt.current) / 1000), 250);
    return () => clearInterval(timer);
  }, [running]);

  useEffect(() => () => source.current?.close(), []);

  const onUpload = async (file: File) => {
    setBanner(null);
    try {
      const holdings = JSON.parse(await file.text());
      if (!Array.isArray(holdings)) throw new Error("The file must contain a JSON list of holdings.");
      setUpload({ name: file.name, holdings });
      setPortfolio(UPLOAD);
    } catch (e) {
      setUpload(null);
      setBanner({ message: `Cannot read ${file.name}: ${(e as Error).message}`, problems: [] });
    }
  };

  const launch = useCallback(async (body: StartBody) => {
    setBanner(null);
    setEvents([]);
    setResult(null);
    setTab("live");
    setNow(0);
    try {
      const { id } = await api.start(body);
      lastBody.current = body;
      setRunId(id);
      setRunning(true);
      startedAt.current = performance.now();
      const es = api.events(id);
      source.current = es;
      es.onmessage = (msg) => {
        const event: RunEvent = JSON.parse(msg.data);
        setEvents((prev) => (prev.some((e) => e.seq === event.seq) ? prev : [...prev, event]));
        if (["done", "error", "cancelled"].includes(event.type)) setNow(event.elapsed);
      };
      es.addEventListener("end", async () => {
        es.close();
        setRunning(false);
        try {
          setResult(await api.result(id));
          setTab("report");
        } catch {
          /* no result: the timeline says why */
        }
      });
      es.onerror = () => {
        if (es.readyState === EventSource.CLOSED) setRunning(false);
      };
    } catch (e) {
      const err = e as ApiError;
      setBanner({ message: err.message, problems: err.problems });
    }
  }, []);

  const buildBody = (): StartBody => {
    const body: StartBody = { mode };
    if (mode !== "market") {
      if (portfolio === UPLOAD && upload) body.holdings = upload.holdings;
      else if (portfolio && portfolio !== UPLOAD) body.portfolio = portfolio;
    }
    if (mode === "report") body.instruction = instruction;
    else body.question = question;
    return body;
  };

  const canStart =
    !!health &&
    (mode === "report"
      ? (portfolio === UPLOAD ? !!upload : !!portfolio)
      : question.trim().length > 0 && (portfolio !== UPLOAD || !!upload));

  const counters = events.at(-1)?.counters ?? { llm_calls: 0, tokens: 0, search_credits: 0 };

  return (
    <div className="app">
      <header className="topbar">
        <h1>Portfolio Agents</h1>
        <div className="topbar-right">
          {health?.mock && <span className="mock-badge"><FlaskConical size={14} /> Mock mode</span>}
          {health && !health.mock && <span className="model-badge">{health.model}</span>}
          <button className="icon-btn" aria-label="Toggle theme"
            onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>
            {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
          </button>
        </div>
      </header>

      <div className="layout">
        <RequestPanel mode={mode} setMode={setMode} portfolios={portfolios} portfolio={portfolio}
          setPortfolio={setPortfolio} uploadName={upload?.name ?? null} onUpload={onUpload}
          question={question} setQuestion={setQuestion} instruction={instruction}
          setInstruction={setInstruction} running={running} canStart={canStart}
          onStart={() => launch(buildBody())} onCancel={() => runId && api.cancel(runId)} summary={summary} />

        <main className="main" ref={mainRef}>
          <div className="tabs-row">
            <nav className="tabs" role="tablist">
              <button role="tab" aria-selected={tab === "live"} className={tab === "live" ? "on" : ""}
                onClick={() => setTab("live")}>Live run</button>
              <button role="tab" aria-selected={tab === "report"} className={tab === "report" ? "on" : ""}
                disabled={!result} onClick={() => setTab("report")}>{result?.kind === "answer" ? "Answer" : "Report"}</button>
            </nav>
            <button className="btn ghost" disabled={running || !lastBody.current}
              onClick={() => lastBody.current && launch(lastBody.current)}><RotateCw size={15} /> Replay</button>
          </div>

          {banner && (
            <div className="banner" role="alert">
              <div>
                <strong>{banner.message}</strong>
                {banner.problems.length > 0 && <ul>{banner.problems.map((p) => <li key={p}>{p}</li>)}</ul>}
              </div>
              <button className="icon-btn" aria-label="Dismiss" onClick={() => setBanner(null)}><X size={16} /></button>
            </div>
          )}

          {tab === "live" ? (
            <>
              <div className="counters">
                <div><span>LLM calls</span><strong>{counters.llm_calls}</strong></div>
                <div><span>Tokens</span><strong>{counters.tokens.toLocaleString("en-US")}</strong></div>
                <div><span>Tavily credits</span><strong>{counters.search_credits}</strong></div>
                <div><span>Duration</span><strong>{fmtDuration(now)}</strong></div>
              </div>
              <div className="live-grid">
                <section className="card">
                  <header className="card-head"><h2>Agents</h2></header>
                  <AgentGraph events={events} />
                </section>
                <Timeline events={events} />
              </div>
            </>
          ) : (
            <ReportView result={result} downloadUrl={runId && result ? api.downloadUrl(runId) : null} />
          )}
        </main>
      </div>
    </div>
  );
}
