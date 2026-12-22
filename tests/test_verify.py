from portfolio_agents.facts import build_facts, concentration_level
from portfolio_agents.market import compute_performance
from portfolio_agents.portfolio import load_portfolio, summarize
from portfolio_agents.mock import mock_prices
from portfolio_agents.verify import Checker, remove_faulty
from datetime import date


def facts():
    s = summarize(load_portfolio("tech_heavy.json"))
    quotes = mock_prices([p["symbol"] for p in s["positions"]])
    return build_facts(s, compute_performance(s, quotes, date.today()))


SOURCES = [{"title": "t", "url": "https://x", "content": "Inflation was 3.1% in November.", "date": None}]


def problems(sentence, field="overview"):
    return [p.reason for p in Checker(facts(), SOURCES).sentence_problems(field, sentence)]


def test_concentration_levels():
    assert concentration_level(10, 20, 40) == "low"
    assert concentration_level(25, 20, 40) == "moderate"
    assert concentration_level(25, 50, 70) == "high"


def test_known_figures_pass_and_invented_ones_fail():
    f = facts()
    assert problems(f"Technology is {f['largest_sector_at_cost']['weight_pct']}% of the portfolio at cost.") == []
    assert any("figure not in the data" in p for p in problems("The portfolio gained 87.31% this month."))


def test_cited_source_figures_are_allowed():
    assert problems("Inflation was 3.1% last month [1].", "introduction") == []
    assert any("citation" in p for p in problems("Rates rose [4].", "introduction"))


def test_wrong_best_performer_and_counts_and_rules():
    f = facts()
    wrong = next(p["symbol"] for p in f["positions"] if p["symbol"] != f["best_performer"]["symbol"])
    assert any("best performer" in p for p in problems(f"The best performer is {wrong}."))
    assert any("wrong count" in p for p in problems("The portfolio spans 5 sectors."))
    assert any("threshold" in p for p in problems("Technology exceeds the internal threshold."))
    assert any("concentration" in p for p in problems("The portfolio is well diversified."))


def test_faulty_sentences_are_removed():
    narrative = {"introduction": "A [1].", "overview": "Good sentence. The portfolio gained 87.31%.",
                 "strategy": "", "performance": "", "conclusion": "", "recommendations": []}
    found = Checker(facts(), SOURCES).check(narrative)
    cleaned, removed = remove_faulty(narrative, found)
    assert cleaned["overview"] == "Good sentence."
    assert len(removed) == 1
