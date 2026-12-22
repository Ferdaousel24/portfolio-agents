"""Everything the graph needs from outside, so tests and mock mode can swap it."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

from langchain_core.tools import BaseTool

from .config import Settings
from .llm import LLM, GroqLLM
from .market import PriceFetcher, cached, yfinance_fetcher
from .search import make_tavily_tool

Emit = Callable[..., None]  # emit(event_type, **data)


class Cancelled(Exception):
    """The user stopped the run."""


@dataclass
class Services:
    llm: LLM
    tavily_tool: BaseTool  # LangChain's pre-built Tavily tool (or its mock)
    prices: PriceFetcher
    mock: bool = False
    today: date = field(default_factory=date.today)
    max_iterations: int = 6
    max_searches: int = 6
    emit: Emit = lambda *args, **kwargs: None
    cancel: threading.Event = field(default_factory=threading.Event)
    delay: float = 0.0  # pause between events in mock mode, so the live view can be followed

    _tools: dict | None = None

    @property
    def tools(self) -> dict[str, BaseTool]:
        if self._tools is None:
            from .tools import build_tools

            self._tools = build_tools(self)
        return self._tools

    def event(self, type: str, /, **data) -> None:
        self.check_cancel()
        self.emit(type, **data)
        if self.delay:
            self.cancel.wait(self.delay)
        self.check_cancel()

    def check_cancel(self) -> None:
        if self.cancel.is_set():
            raise Cancelled()


def build_services(settings: Settings, emit: Emit | None = None, delay: float = 0.6) -> Services:
    """Real services (Groq, Tavily, Yahoo Finance) or fakes when ``LLM_PROVIDER=mock``."""
    holder: dict = {}

    def on_usage(step: str, tokens: int) -> None:
        if "services" in holder:
            holder["services"].emit("llm_call", step=step, tokens=tokens)

    if settings.mock:
        from .mock import MockLLM, mock_prices, mock_tavily_tool

        services = Services(llm=MockLLM(on_usage), tavily_tool=mock_tavily_tool, prices=mock_prices,
                            mock=True, delay=delay)
    else:
        services = Services(
            llm=GroqLLM(settings.groq_api_key, settings.groq_model, on_usage),
            tavily_tool=make_tavily_tool(settings.tavily_api_key),
            prices=cached(yfinance_fetcher),
        )
    services.max_iterations = settings.max_iterations
    services.max_searches = settings.max_searches
    if emit:
        services.emit = emit
    holder["services"] = services
    return services
