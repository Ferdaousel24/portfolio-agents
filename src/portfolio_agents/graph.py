"""The LangGraph graph: a supervisor in the centre, every agent hands control back to it."""

from __future__ import annotations

import json
import operator
import re
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from .agents import read_portfolio_node, search_node
from .llm import LLMError
from .services import Services
from .writer import doc_writer_node

SUPERVISOR = "team_supervisor"
AGENTS = {
    "read_portfolio": "read_portfolio_agent",
    "search": "search_agent",
    "writer": "doc_writer_agent",
}
REPORT_WORDS = re.compile(r"\b(report|rapport|full analysis)\b", re.IGNORECASE)
JSON_PATH = re.compile(r"[\w./\\-]+\.json\b", re.IGNORECASE)
NO_PORTFOLIO = "No portfolio given: name a file from data/portfolios, e.g. balanced.json."


class AgentState(TypedDict, total=False):
    request: str
    wants_report: bool
    portfolio_path: str | None
    summary: dict | None
    performance: dict | None
    sources: list[dict]
    research_notes: str | None
    report: str | None
    steps: Annotated[list[str], operator.add]
    errors: Annotated[list[str], operator.add]
    next: str
    reason: str
    iterations: int


class RouteDecision(BaseModel):
    next: Literal["read_portfolio", "search", "writer", "FINISH"]
    reason: str = Field(description="One short sentence explaining the choice.")


SUPERVISOR_PROMPT = """You supervise a team that analyses investment portfolios. Today is {today}.
Choose the next step:
- read_portfolio: load the portfolio file and compute its allocation summary;
- search: market prices, portfolio performance and recent news from the web;
- writer: write the full report (needs the portfolio AND the search results first);
- FINISH: the request is satisfied, or cannot be satisfied.
A report needs read_portfolio, then search, then writer. A market question only needs
search, then FINISH. Never call the same agent twice. Answer in JSON."""


def _decision(next_step: str, reason: str) -> RouteDecision:
    return RouteDecision(next=next_step, reason=reason)


def rule_route(state: AgentState) -> RouteDecision:
    """Routing without the model: used when its answer is unusable."""
    steps = state.get("steps", [])
    if state.get("report"):
        return _decision("FINISH", "The report is written.")
    if state.get("wants_report") or state.get("portfolio_path"):
        if not state.get("portfolio_path"):
            return _decision("FINISH", NO_PORTFOLIO)
        if "read_portfolio" not in steps:
            return _decision("read_portfolio", "The portfolio must be read first.")
        if not state.get("summary"):
            return _decision("FINISH", "The portfolio could not be read, so no analysis.")
        if "search" not in steps:
            return _decision("search", "Prices and market context are needed.")
        if state.get("wants_report") and "writer" not in steps:
            return _decision("writer", "All the data is gathered.")
        return _decision("FINISH", "The request is handled.")
    if "search" not in steps:
        return _decision("search", "The question is about the market.")
    return _decision("FINISH", "The request is handled.")


def apply_guards(decision: RouteDecision, state: AgentState) -> RouteDecision:
    """The model proposes, the code verifies: impossible or premature choices are corrected."""
    steps = state.get("steps", [])
    choice = decision.next
    expected = rule_route(state)
    if choice == "FINISH":
        # A report request does not stop while a step is still possible.
        if state.get("wants_report") and expected.next != "FINISH":
            return expected
        return decision
    if choice in steps:
        return expected
    if choice in ("read_portfolio", "writer") and not state.get("portfolio_path"):
        return _decision("FINISH", NO_PORTFOLIO)
    if choice == "writer":
        if not state.get("summary") or "search" not in steps:
            return expected
    if choice == "search" and state.get("portfolio_path") and "read_portfolio" not in steps:
        return _decision("read_portfolio", "The portfolio must be read before the research.")
    return decision


def _status(state: AgentState) -> str:
    return json.dumps({
        "request": state["request"],
        "report_requested": state.get("wants_report", False),
        "portfolio_path": state.get("portfolio_path"),
        "portfolio_loaded": bool(state.get("summary")),
        "search_done": "search" in state.get("steps", []),
        "steps_done": state.get("steps", []),
        "report_written": bool(state.get("report")),
        "last_errors": [e[:150] for e in state.get("errors", [])[-3:]],
    })


def supervisor_node(services: Services):
    def node(state: AgentState) -> dict:
        iterations = state.get("iterations", 0) + 1
        errors: list[str] = []
        if state.get("report"):
            decision = _decision("FINISH", "The report is written.")
        elif iterations > services.max_iterations:
            decision = _decision("FINISH", f"Limit of {services.max_iterations} decisions reached.")
            errors.append(decision.reason)
        else:
            try:
                proposed = services.llm.structured(
                    SUPERVISOR_PROMPT.format(today=services.today.isoformat()),
                    f"STATE: {_status(state)}", RouteDecision, step=SUPERVISOR)
                decision = apply_guards(proposed, state)
                if decision.next != proposed.next:
                    services.event("guard", proposed=proposed.next, corrected=decision.next,
                                   reason=decision.reason)
            except LLMError as error:
                errors.append(f"Supervisor: unusable answer ({error}), rule-based routing used.")
                services.event("notice", level="warning", message=errors[-1])
                decision = rule_route(state)
        services.event("decision", next=decision.next, agent=AGENTS.get(decision.next),
                       reason=decision.reason, iteration=iterations)
        return {"next": decision.next, "reason": decision.reason,
                "iterations": iterations, "errors": errors}

    return node


def _tracked(name: str, node, services: Services):
    """Publishes agent_started / agent_finished around a node."""
    def run(state: AgentState) -> dict:
        services.event("agent_started", agent=name)
        update = node(state)
        ok = not update.get("failed", False)
        update.pop("failed", None)
        services.event("agent_finished", agent=name, ok=ok)
        return update

    return run


def build_graph(services: Services):
    graph = StateGraph(AgentState)
    graph.add_node(SUPERVISOR, supervisor_node(services))
    graph.add_node(AGENTS["read_portfolio"],
                   _tracked(AGENTS["read_portfolio"], read_portfolio_node(services), services))
    graph.add_node(AGENTS["search"], _tracked(AGENTS["search"], search_node(services), services))
    graph.add_node(AGENTS["writer"],
                   _tracked(AGENTS["writer"], doc_writer_node(services), services))
    graph.add_edge(START, SUPERVISOR)
    graph.add_conditional_edges(SUPERVISOR, lambda s: s["next"], {**AGENTS, "FINISH": END})
    for agent in AGENTS.values():
        graph.add_edge(agent, SUPERVISOR)
    return graph.compile().with_config(recursion_limit=2 * services.max_iterations + 5)


def initial_state(request: str, portfolio_path: str | None = None,
                  wants_report: bool | None = None) -> AgentState:
    if not portfolio_path:
        found = JSON_PATH.search(request)
        portfolio_path = found[0] if found else None
    if wants_report is None:
        wants_report = bool(REPORT_WORDS.search(request))
    return {"request": request, "wants_report": wants_report, "portfolio_path": portfolio_path,
            "sources": [], "steps": [], "errors": [], "iterations": 0}


def mermaid() -> str:
    """The graph drawn by LangGraph itself (used for docs/graph.mmd)."""
    from .mock import mock_services

    return build_graph(mock_services()).get_graph().draw_mermaid()
