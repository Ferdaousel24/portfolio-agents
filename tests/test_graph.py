from datetime import date

from portfolio_agents.agents import PlannedQuery, plan_searches
from portfolio_agents.graph import RouteDecision, apply_guards, build_graph, initial_state
from portfolio_agents.mock import mock_services
from portfolio_agents.portfolio import load_portfolio, summarize


def test_guards_correct_impossible_choices():
    state = initial_state("Write a report on data/portfolios/balanced.json")
    assert apply_guards(RouteDecision(next="writer", reason="x"), state).next == "read_portfolio"
    assert apply_guards(RouteDecision(next="FINISH", reason="x"), state).next == "read_portfolio"
    no_file = initial_state("Write a report")
    assert apply_guards(RouteDecision(next="read_portfolio", reason="x"), no_file).next == "FINISH"


def test_search_plan_is_completed_and_capped():
    s = summarize(load_portfolio("tech_heavy.json"))
    plan = plan_searches([PlannedQuery(query="MSFT earnings", reason="r")] * 3, s, None, date(2026, 12, 1), 6)
    queries = [p["query"] for p in plan]
    assert len(plan) <= 6 and len(set(queries)) == len(queries)
    assert all("2026" in q for q in queries)
    assert any("Technology" in q for q in queries)  # dominant sector above 40%
    assert any(p.get("added") for p in plan)


def run(request, **kw):
    events = []
    services = mock_services()
    services.emit = lambda type, **data: events.append(type)
    return build_graph(services).invoke(initial_state(request, **kw)), events


def test_full_report_in_mock_mode_is_verified_and_revised():
    state, events = run("Write a report on data/portfolios/balanced.json")
    assert state["steps"] == ["read_portfolio", "search", "writer"]
    assert events.count("verification") == 2 and "revision" in events
    report = state["report"]
    assert "87.31%" not in report
    for n in range(1, 8):
        assert f"## {n}." in report
    assert "not financial advice" in report


def test_market_question_skips_the_portfolio():
    state, _ = run("What is happening in the energy sector?")
    assert state["steps"] == ["search"]
    assert state["research_notes"] and not state.get("report")


def test_invalid_portfolio_stops_without_report():
    state, events = run("Write a report on data/portfolios/invalid.json")
    assert "portfolio_invalid" in events and not state.get("report")
