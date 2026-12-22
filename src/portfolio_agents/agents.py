"""The portfolio reader and the search agent."""

from __future__ import annotations

import json
import re
from datetime import date

from pydantic import BaseModel, Field

from .llm import LLMError
from .search import SearchError, is_recent, parse_results
from .services import Services

CITATION = re.compile(r"\[(\d+)\]")


# --- read_portfolio_agent ----------------------------------------------------------------

def read_portfolio_node(services: Services):
    def node(state: dict) -> dict:
        path = state["portfolio_path"]
        tools = services.tools
        services.event("tool", name="read_portfolio", args={"path": path})
        loaded = tools["read_portfolio"].invoke({"path": path})
        if not loaded["ok"]:
            services.event("portfolio_invalid", message=loaded["error"], problems=loaded["problems"])
            detail = "; ".join(loaded["problems"][:5])
            return {"steps": ["read_portfolio"], "summary": None, "failed": True,
                    "errors": [f"Portfolio rejected: {loaded['error']}{' ' + detail if detail else ''}"]}
        services.event("tool", name="portfolio_summary", args={"path": path})
        summary = tools["portfolio_summary"].invoke({"path": path})
        services.event("summary", summary={k: summary[k] for k in (
            "total_invested", "security_count", "sector_count", "top_position", "top_sector",
            "top3_weight_pct")}, positions=summary["positions"])
        return {"steps": ["read_portfolio"], "summary": summary}

    return node


# --- search_agent ------------------------------------------------------------------------

class PlannedQuery(BaseModel):
    query: str = Field(description="A web search query in English.")
    reason: str = Field(description="Why this search helps, in one short sentence.")


class SearchPlan(BaseModel):
    queries: list[PlannedQuery]


class ResearchAnswer(BaseModel):
    answer: str = Field(description="3 to 6 sentences, each market claim cited as [n].")


PLAN_PROMPT = """You are the research agent of a portfolio analysis team. Today is {today}.
Propose up to {max} English web searches about recent news that matter for this portfolio:
the overall market, interest rates and the economy, its largest positions, its weakest stock,
and its dominant sector. Each query names the company or topic plainly. Answer in JSON."""

QUESTION_PROMPT = """You are a market research agent. Today is {today}. Propose 1 to 3 English
web searches that answer the user's question with recent news. Answer in JSON."""

ANSWER_PROMPT = """Answer the user's question using ONLY the numbered sources below.
Cite each claim with its source number in brackets, like [2]. Do not invent figures.
If the sources do not answer the question, say so. Answer in English, in JSON."""


def _month(today: date) -> str:
    return today.strftime("%B %Y")


def _dated(query: str, today: date) -> str:
    query = " ".join(query.split())[:150]
    return query if re.search(r"\b20\d\d\b", query) else f"{query} {_month(today)}"


def plan_searches(proposed: list[PlannedQuery], summary: dict, performance: dict | None,
                  today: date, limit: int) -> list[dict]:
    """Keeps the model's queries but makes sure the essentials are covered, within the limit."""
    positions = [p["symbol"] for p in summary["positions"]]
    required: list[tuple[str, re.Pattern, str]] = [
        ("market", re.compile(r"\b(stock market|market outlook|S&P|equit|wall street)", re.I),
         "stock market outlook"),
        ("macro", re.compile(r"\b(interest rate|federal reserve|fed\b|inflation|econom)", re.I),
         "Federal Reserve interest rates inflation outlook"),
    ]
    for symbol in positions[:2]:
        required.append((symbol, re.compile(rf"\b{re.escape(symbol)}\b", re.I),
                         f"{symbol} stock news"))
    if performance and performance.get("available"):
        weakest = performance["worst"]["symbol"]
        required.append((weakest, re.compile(rf"\b{re.escape(weakest)}\b", re.I),
                         f"{weakest} stock news"))
    if len(positions) > 2:
        symbol = positions[2]
        required.append((symbol, re.compile(rf"\b{re.escape(symbol)}\b", re.I),
                         f"{symbol} stock news"))
    top_sector = summary["top_sector"]
    if top_sector["weight_pct"] > 40:
        name = top_sector["name"]
        required.append((name, re.compile(re.escape(name), re.I), f"{name} sector outlook"))

    seen: set[str] = set()
    plan: list[dict] = []
    pool = [{"query": _dated(q.query, today), "reason": q.reason.strip()[:200] or "Model choice."}
            for q in proposed if q.query.strip()]

    def add(item: dict) -> None:
        key = item["query"].lower()
        if key not in seen and len(plan) < limit:
            seen.add(key)
            plan.append(item)

    for topic, pattern, fallback in required:
        if any(pattern.search(p["query"]) for p in plan):
            continue
        match = next((p for p in pool if pattern.search(p["query"]) and p["query"].lower() not in seen), None)
        add(match or {"query": _dated(fallback, today),
                      "reason": f"Added by the code: coverage of {topic}.", "added": True})
    for item in pool:
        add(item)
    return plan


def _compact(summary: dict, performance: dict | None) -> str:
    data = {"positions": [{"symbol": p["symbol"], "sector": p["sector"], "weight_pct": p["weight_pct"]}
                          for p in summary["positions"]],
            "sectors": summary["sectors"]}
    if performance and performance.get("available"):
        data["performance"] = {k: performance[k] for k in ("gain_pct", "best", "worst")}
    return json.dumps(data)


def _run_searches(services: Services, plan: list[dict]) -> tuple[list[dict], list[str]]:
    sources: list[dict] = []
    errors: list[str] = []
    urls: set[str] = set()
    dropped = 0
    for index, item in enumerate(plan, start=1):
        services.event("search", index=index, total=len(plan), query=item["query"],
                       reason=item["reason"], added=item.get("added", False))
        services.event("tool", name="tavily_tool", args={"query": item["query"]})
        try:
            results = parse_results(services.tools["tavily_tool"].invoke({"query": item["query"]}))
        except SearchError as error:
            errors.append(f"Search failed: {error}")
            services.event("notice", level="warning", message=errors[-1])
            if "key" in str(error) or "quota" in str(error):
                break
            continue
        services.emit("search_done", credits=1, results=len(results))
        for result in results:
            if not result["url"] or result["url"] in urls:
                continue
            if not is_recent(result, services.today):
                dropped += 1
                continue
            urls.add(result["url"])
            sources.append({**result, "query": item["query"]})
    if dropped:
        services.event("notice", level="info",
                       message=f"{dropped} result(s) older than six months were discarded.")
    return sources, errors


def _numbered(sources: list[dict]) -> str:
    return "\n\n".join(f"[{n}] {s['title']} ({s.get('date') or 'date unknown'})\n{s['content'][:700]}"
                       for n, s in enumerate(sources, start=1))


def search_node(services: Services):
    def node(state: dict) -> dict:
        summary = state.get("summary")
        update: dict = {"steps": ["search"], "errors": []}
        performance = None
        if summary:
            symbols = [p["symbol"] for p in summary["positions"]]
            services.event("tool", name="get_market_prices", args={"symbols": symbols})
            services.tools["get_market_prices"].invoke({"symbols": symbols})
            services.event("tool", name="portfolio_performance", args={"path": state["portfolio_path"]})
            performance = services.tools["portfolio_performance"].invoke({"path": state["portfolio_path"]})
            update["performance"] = performance
            if performance["unavailable"]:
                message = f"Price unavailable (not estimated): {', '.join(performance['unavailable'])}."
                update["errors"].append(message)
                services.event("notice", level="warning", message=message)
            if performance.get("available"):
                services.event("performance", value=performance["value"], gain=performance["gain"],
                               gain_pct=performance["gain_pct"])

        today = services.today
        if summary:
            prompt = PLAN_PROMPT.format(today=today.isoformat(), max=services.max_searches)
            user = f"PORTFOLIO: {_compact(summary, performance)}\nREQUEST: {state['request']}"
        else:
            prompt, user = QUESTION_PROMPT.format(today=today.isoformat()), state["request"]
        try:
            proposed = services.llm.structured(prompt, user, SearchPlan, step="search_agent").queries
        except LLMError as error:
            update["errors"].append(f"Search plan: {error}. Fixed plan used.")
            services.event("notice", level="warning", message=update["errors"][-1])
            proposed = [] if summary else [PlannedQuery(query=state["request"], reason="The question itself.")]

        if summary:
            plan = plan_searches(proposed, summary, performance, today, services.max_searches)
        else:
            plan = []
            for q in proposed[:3]:
                item = {"query": _dated(q.query, today), "reason": q.reason[:200]}
                if item["query"].lower() not in {p["query"].lower() for p in plan}:
                    plan.append(item)
            plan = plan or [{"query": _dated(state["request"], today), "reason": "The question itself."}]

        sources, errors = _run_searches(services, plan)
        update["sources"] = sources
        update["errors"] += errors

        if not summary or not state.get("wants_report"):
            update["research_notes"] = _answer(services, state["request"], sources, update["errors"])
        return update

    return node


def _answer(services: Services, request: str, sources: list[dict], errors: list[str]) -> str:
    if not sources:
        return "No recent source was found, so no answer can be given."
    try:
        text = services.llm.structured(ANSWER_PROMPT, f"QUESTION: {request}\n\nSOURCES:\n{_numbered(sources)}",
                                       ResearchAnswer, step="search_agent").answer
    except LLMError as error:
        errors.append(f"Answer: {error}")
        return "The model could not write the summary. The sources found are listed below."
    # A bracket that is not a real source is removed.
    return CITATION.sub(lambda m: m[0] if 1 <= int(m[1]) <= len(sources) else "", text).strip()
