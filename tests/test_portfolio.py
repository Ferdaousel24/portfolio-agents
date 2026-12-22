from datetime import date

import pytest

from portfolio_agents.market import compute_performance
from portfolio_agents.portfolio import PortfolioError, load_portfolio, parse_holdings, resolve_path, summarize


def line(**kw):
    base = {"symbol": "aapl", "sector": "Technology", "quantity": 10, "purchase_price": 100.0,
            "total_invested": 1000.0, "purchase_date": "2023-01-02"}
    return base | kw


def test_valid_portfolio_is_summarised_and_merged():
    holdings = parse_holdings([line(), line(quantity=5, total_invested=500.0, purchase_date="2024-01-02"),
                               line(symbol="XOM", sector="Energy", total_invested=1000.0)])
    s = summarize(holdings)
    assert s["security_count"] == 2 and s["purchase_count"] == 3
    assert s["positions"][0] == s["positions"][0] | {"symbol": "AAPL", "quantity": 15, "invested": 1500.0, "weight_pct": 60.0}
    assert s["top_sector"]["name"] == "Technology"


def test_all_problems_are_reported_at_once():
    with pytest.raises(PortfolioError) as info:
        parse_holdings([line(quantity=-1), line(total_invested=5000), line(purchase_date="2099-01-01")])
    assert len(info.value.problems) == 3


def test_paths_outside_the_portfolio_folder_are_refused():
    with pytest.raises(PortfolioError):
        resolve_path("../../pyproject.toml")
    with pytest.raises(PortfolioError):
        resolve_path("data/portfolios/../../.env.json")


def test_sample_files():
    assert summarize(load_portfolio("data/portfolios/balanced.json"))["security_count"] == 10
    with pytest.raises(PortfolioError):
        load_portfolio("invalid.json")


def test_performance_and_unavailable_prices():
    s = summarize(parse_holdings([line(), line(symbol="ZZZ", sector="Energy")]))
    perf = compute_performance(s, {"AAPL": {"price": 150.0, "date": "2025-01-02"}, "ZZZ": None}, date(2025, 1, 2))
    assert perf["unavailable"] == ["ZZZ"]
    assert perf["gain"] == 500.0 and perf["gain_pct"] == 50.0
    assert perf["best"]["symbol"] == "AAPL"
    assert perf["annualized_pct"] == pytest.approx(22.48, abs=0.1)
