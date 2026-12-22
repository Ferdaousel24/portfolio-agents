"""Web search with ``tavily_tool``, LangChain's pre-built Tavily tool (langchain-tavily).

Only results returned by this tool can be cited in a report.
"""

from __future__ import annotations

from datetime import date, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

from langchain_core.tools import BaseTool

MAX_AGE_DAYS = 183  # news older than six months is discarded


class SearchError(RuntimeError):
    pass


def make_tavily_tool(api_key: str, max_results: int = 4) -> BaseTool:
    from langchain_tavily import TavilySearch

    return TavilySearch(name="tavily_tool", tavily_api_key=api_key, max_results=max_results,
                        topic="news", time_range="month", search_depth="basic")


def parse_results(raw: object) -> list[dict]:
    """Turns the tool's answer into ``[{title, url, content, date}]``.

    The tool returns a dict with ``results``, a dict with ``error``, or (for a
    handled tool error such as "no results") a plain message string.
    """
    if isinstance(raw, str):
        if "no search results" in raw.lower() or "no results" in raw.lower():
            return []
        raise SearchError(raw[:200])
    if not isinstance(raw, dict):
        raise SearchError(f"Unexpected answer from tavily_tool: {type(raw).__name__}")
    if raw.get("error"):
        message = str(raw["error"])
        lowered = message.lower()
        if "401" in message or "unauthorized" in lowered or "api key" in lowered:
            raise SearchError("Tavily rejected the API key. Check TAVILY_API_KEY in .env.")
        if "432" in message or "429" in message or "quota" in lowered or "limit" in lowered:
            raise SearchError("Tavily quota reached.")
        raise SearchError(message[:200])
    results = []
    for item in raw.get("results", []):
        results.append({
            "title": (item.get("title") or "Untitled").strip(),
            "url": item.get("url", ""),
            "content": (item.get("content") or "")[:1200],
            "date": _iso_date((item.get("published_date") or "")[:40]),
        })
    return results


def _iso_date(text: str) -> str | None:
    """Tavily gives RFC 2822 dates for news ("Mon, 01 Dec 2026 10:00:00 GMT") or ISO dates."""
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(text).date().isoformat()
    except (TypeError, ValueError):
        return None


def is_recent(result: dict, today: date) -> bool:
    if not result.get("date"):
        return True  # unknown date: kept, and shown as "date unknown"
    return date.fromisoformat(result["date"]) >= today - timedelta(days=MAX_AGE_DAYS)


def domain(url: str) -> str:
    return urlparse(url).netloc.removeprefix("www.")
