"""Runs in progress and finished: one thread per run, one event log per run."""

from __future__ import annotations

import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field

from .config import Settings
from .graph import build_graph, initial_state
from .llm import LLMError
from .search import domain
from .services import Cancelled, build_services
from .writer import MOCK_BANNER

KEPT_RUNS = 20


class RunError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass
class Run:
    id: str
    mode: str
    request: str
    portfolio_path: str | None
    status: str = "running"  # running, done, cancelled, error
    events: list[dict] = field(default_factory=list)
    result: dict | None = None  # {"kind": "report" | "answer", "markdown": str}
    counters: dict = field(default_factory=lambda: {"llm_calls": 0, "tokens": 0, "search_credits": 0})
    cancel: threading.Event = field(default_factory=threading.Event)
    started: float = field(default_factory=time.monotonic)
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def finished(self) -> bool:
        return self.status != "running"

    def publish(self, type: str, /, **data) -> None:
        with self.lock:
            if type == "llm_call":
                self.counters["llm_calls"] += 1
                self.counters["tokens"] += data.get("tokens", 0)
            elif type == "search_done":
                self.counters["search_credits"] += data.get("credits", 0)
            self.events.append({"seq": len(self.events) + 1, "type": type,
                                "elapsed": round(time.monotonic() - self.started, 2),
                                "counters": dict(self.counters), **data})

    def events_after(self, seq: int) -> list[dict]:
        with self.lock:
            return self.events[max(seq, 0):]


def answer_markdown(state: dict, mock: bool) -> str:
    parts = ["# Research answer"]
    if mock:
        parts.append(MOCK_BANNER)
    parts.append(state.get("research_notes") or "No summary was written.")
    if state.get("sources"):
        parts.append("## Sources")
        parts.append("\n".join(
            f"{n}. [{s['title'].replace('[', '(').replace(']', ')')}](<{s['url']}>) — "
            f"{domain(s['url'])}, {s.get('date') or 'date unknown'}"
            for n, s in enumerate(state["sources"], start=1)))
    return "\n\n".join(parts) + "\n"


def execute(run: Run, settings: Settings, delay: float, save) -> None:
    status, final = "error", {}
    try:
        services = build_services(settings, emit=run.publish, delay=delay)
        services.cancel = run.cancel
        graph = build_graph(services)
        state = graph.invoke(initial_state(run.request, run.portfolio_path,
                                           wants_report={"report": True, "market": False}.get(run.mode)))
        if state.get("report"):
            run.result = {"kind": "report", "markdown": state["report"]}
            if save:
                try:
                    save(state["report"])
                except OSError:
                    run.publish("notice", level="warning", message="The report could not be saved to disk.")
        elif state.get("research_notes") or state.get("sources"):
            run.result = {"kind": "answer", "markdown": answer_markdown(state, services.mock)}
        if run.result:
            status, final = "done", {"kind": run.result["kind"]}
        else:
            final = {"message": state.get("reason") or "No result."}
    except Cancelled:
        status = "cancelled"
    except LLMError as error:
        final = {"message": str(error)}
    except Exception as error:  # last resort: shown in the interface instead of a silent thread
        final = {"message": f"{type(error).__name__}: {str(error)[:300]}"}
    # The final event goes out before the status changes, so the stream never closes early.
    run.publish(status, **final)
    run.status = status


class RunManager:
    def __init__(self, settings: Settings, max_active: int = 1, delay: float = 0.6, save=None):
        self.settings = settings
        self.max_active = max_active
        self.delay = delay if settings.mock else 0.0
        self.save = save
        self._runs: OrderedDict[str, Run] = OrderedDict()
        self._lock = threading.Lock()

    def start(self, mode: str, request: str, portfolio_path: str | None, meta: dict) -> Run:
        with self._lock:
            if sum(not r.finished for r in self._runs.values()) >= self.max_active:
                raise RunError(409, "An analysis is already running. Wait for it or cancel it.")
            run = Run(uuid.uuid4().hex, mode, request, portfolio_path)
            self._runs[run.id] = run
            while len(self._runs) > KEPT_RUNS and next(iter(self._runs.values())).finished:
                self._runs.popitem(last=False)
        run.publish("run_started", mode=mode, request=request, **meta)
        threading.Thread(target=execute, args=(run, self.settings, self.delay, self.save),
                         daemon=True).start()
        return run

    def get(self, run_id: str) -> Run:
        run = self._runs.get(run_id)
        if run is None:
            raise RunError(404, "Unknown run.")
        return run
