"""Mock mode: a fake model, fake prices and fake news, so the whole graph runs offline.

The first draft of the writer deliberately contains an invented figure, so the
verification and the revision can be watched in the interface.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta

from langchain_core.tools import tool
from pydantic import BaseModel

from .llm import UsageCallback

INVENTED = "87.31%"


def _seed(text: str) -> int:
    return int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)


# Rough, invented levels so that mock reports look plausible. Not market data.
_LEVELS = {"AAPL": 255, "V": 330, "UNH": 410, "KO": 70, "CVX": 160, "HD": 390, "HON": 215,
           "DUK": 120, "META": 640, "LIN": 470, "NVDA": 175, "MSFT": 480, "AVGO": 330, "CRM": 260,
           "AMZN": 225, "PFE": 26, "GOOGL": 250, "JNJ": 185, "JPM": 300, "XOM": 115, "TSLA": 420}


def mock_prices(symbols: list[str]) -> dict:
    day = (date.today() - timedelta(days=1)).isoformat()
    quotes = {}
    for s in symbols:
        if s.startswith("ZZ"):  # lets you see an unavailable price
            quotes[s] = None
            continue
        level = _LEVELS.get(s, 40 + _seed(s) % 300)
        quotes[s] = {"price": round(level * (0.97 + (_seed(s + "d") % 60) / 1000), 2), "date": day}
    return quotes


@tool("tavily_tool")
def mock_tavily_tool(query: str) -> dict:
    """Mock of LangChain's Tavily tool: same answer shape, fictional news."""
    return {"query": query, "results": [
        {"title": r["title"], "url": r["url"], "content": r["content"], "published_date": r["date"]}
        for r in _fake_results(query)]}


def _fake_results(query: str) -> list[dict]:
    n = _seed(query) % 1000
    today = date.today()
    topic = re.sub(r"\s+\w+ \d{4}$", "", query)
    return [
        {"title": f"Mock news: {topic} (story {n})", "url": f"https://example.com/news/{n}",
         "content": f"Fictional article about {topic}. Analysts quoted in this mock story expect "
                    "volatility to stay elevated while rates remain high.",
         "date": (today - timedelta(days=n % 20)).isoformat()},
        {"title": f"Mock analysis: what {topic} means for investors", "url": f"https://example.org/a/{n}",
         "content": f"Fictional analysis of {topic}. Not a real source.",
         "date": (today - timedelta(days=3 + n % 9)).isoformat()},
    ]


class MockLLM:
    name = "mock model"

    def __init__(self, on_usage: UsageCallback | None = None):
        self.on_usage = on_usage

    def structured(self, system: str, user: str, schema: type[BaseModel], step: str):
        if self.on_usage:
            self.on_usage(step, (len(system) + len(user)) // 4 + 180)
        handler = getattr(self, f"_{schema.__name__}")
        return schema.model_validate(handler(user))

    # --- one fake answer per schema ---------------------------------------------------------

    def _RouteDecision(self, user: str) -> dict:
        from .graph import rule_route

        status = json.loads(user.removeprefix("STATE: "))
        state = {"request": status["request"], "wants_report": status["report_requested"],
                 "portfolio_path": status["portfolio_path"],
                 "summary": status["portfolio_loaded"] or None, "steps": status["steps_done"],
                 "report": status["report_written"] or None}
        decision = rule_route(state)
        return {"next": decision.next, "reason": decision.reason}

    def _SearchPlan(self, user: str) -> dict:
        if user.startswith("PORTFOLIO:"):
            data = json.loads(user.split("\n", 1)[0].removeprefix("PORTFOLIO: "))
            symbols = [p["symbol"] for p in data["positions"]]
            queries = [{"query": "stock market outlook", "reason": "Mock reason: set the market scene."},
                       {"query": "Federal Reserve interest rates inflation economy",
                        "reason": "Mock reason: rates weigh on valuations."}]
            queries += [{"query": f"{s} stock news", "reason": f"Mock reason: {s} is a large position."}
                        for s in symbols[:2]]
            return {"queries": queries}
        question = user.strip()[:80]
        return {"queries": [{"query": question, "reason": "Mock reason: the question itself."},
                            {"query": "stock market outlook", "reason": "Mock reason: general context."}]}

    def _ResearchAnswer(self, user: str) -> dict:
        return {"answer": "Mock answer: the fictional sources describe elevated volatility while rates "
                          "stay high [1]. Analysts in these mock stories remain cautious [2]."}

    def _ReportNarrative(self, user: str) -> dict:
        facts = json.loads(user.split("FACTS:\n", 1)[1].split("\n\nSOURCES:", 1)[0])
        revision = "PROBLEMS:" in user
        sector = facts["largest_sector_at_cost"]
        top = facts["largest_position_at_cost"]
        level = facts["concentration_level"]
        perf = facts.get("total_gain_pct")
        overview = (f"The portfolio spans {facts['sector_count']} sectors, led by {sector['name']} at "
                    f"{sector['weight_pct']}% at cost.")
        if not revision:
            overview += f" Mock commentary: the portfolio gained {INVENTED} this month."
        performance = "Prices are not available, so performance cannot be discussed."
        if perf is not None:
            b, w = facts["best_performer"], facts["worst_performer"]
            performance = (f"The portfolio shows a total gain of {perf}% since purchase. The best performer is "
                           f"{b['symbol']} at {b['gain_pct']}%, while the weakest is {w['symbol']} at "
                           f"{w['gain_pct']}%.")
        tone = {"high": "The allocation is concentrated, which raises single-stock and sector risk.",
                "moderate": "The allocation shows some concentration worth monitoring.",
                "low": "The allocation is spread out, with no position dominating."}[level]
        recs = [{"title": f"Review {top['symbol']} weight",
                 "detail": f"{top['symbol']} is {top['weight_pct']}% of the portfolio at cost."},
                {"title": f"Monitor {sector['name']}",
                 "detail": f"{sector['name']} is {sector['weight_pct']}% of the portfolio at cost."},
                {"title": "Rebalance the top three",
                 "detail": f"The top three positions weigh {facts['top3_weight_at_cost_pct']}% at cost."}]
        if perf is not None:
            w = facts["worst_performer"]
            recs.append({"title": f"Reassess {w['symbol']}",
                         "detail": f"{w['symbol']} returned {w['gain_pct']}%, the weakest result."})
        return {
            "introduction": "Mock introduction: markets remain volatile as rates stay high [1]. "
                            "Fictional analysts expect a cautious outlook [2].",
            "overview": overview,
            "strategy": f"{tone} The largest position is {top['symbol']} at {top['weight_pct']}% at cost.",
            "performance": performance,
            "recommendations": recs,
            "conclusion": f"Mock conclusion: the concentration level is {level}, so position sizing "
                          "deserves attention.",
        }


def mock_services():
    from .services import Services

    return Services(llm=MockLLM(), tavily_tool=mock_tavily_tool, prices=mock_prices, mock=True)
