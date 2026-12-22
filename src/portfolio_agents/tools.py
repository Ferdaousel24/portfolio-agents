"""The agents' LangChain tools.

- read_portfolio_agent: ``read_portfolio``, ``portfolio_summary``
- search_agent: ``get_market_prices``, ``portfolio_performance``, ``tavily_tool``

Every calculation is done here, in Python: the model never computes a number.
"""

from __future__ import annotations

from langchain_core.tools import BaseTool, tool

from .market import compute_performance
from .portfolio import PortfolioError, load_portfolio, summarize


def build_tools(services) -> dict[str, BaseTool]:
    @tool
    def read_portfolio(path: str) -> dict:
        """Reads and validates a portfolio JSON file under data/portfolios."""
        try:
            holdings = load_portfolio(path)
        except PortfolioError as error:
            return {"ok": False, "error": str(error), "problems": error.problems}
        return {"ok": True, "holdings": [h.model_dump(mode="json") for h in holdings]}

    @tool
    def portfolio_summary(path: str) -> dict:
        """Totals, positions and sector weights at cost for a portfolio file."""
        return summarize(load_portfolio(path))

    @tool
    def get_market_prices(symbols: list[str]) -> dict:
        """Latest closing price of each symbol (Yahoo Finance). None when unavailable."""
        return services.prices(symbols)

    @tool
    def portfolio_performance(path: str) -> dict:
        """Current value, gains and annualised returns per position and sector."""
        summary = summarize(load_portfolio(path))
        quotes = services.prices([p["symbol"] for p in summary["positions"]])
        return compute_performance(summary, quotes, services.today)

    return {t.name: t for t in (read_portfolio, portfolio_summary, get_market_prices,
                                portfolio_performance, services.tavily_tool)}
