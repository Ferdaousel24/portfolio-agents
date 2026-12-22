"""Web search through the Tavily API. Only results returned here can be cited in a report."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Callable
from urllib.parse import urlparse

import httpx

SearchFunction = Callable[[str], list[dict]]  # query -> [{title, url, content, date}]
TAVILY_URL = "https://api.tavily.com/search"
MAX_AGE_DAYS = 183  # news older than six months is discarded


class SearchError(RuntimeError):
    pass


def tavily_search(api_key: str, max_results: int = 4, timeout: float = 20.0) -> SearchFunction:
    def search(query: str) -> list[dict]:
        try:
            response = httpx.post(
                TAVILY_URL,
                headers={"Authorization": f"Bearer {api_key}"},
                json={"query": query, "topic": "news", "time_range": "month",
                      "search_depth": "basic", "max_results": max_results},
                timeout=timeout,
            )
        except httpx.HTTPError as error:
            raise SearchError(f"Tavily unreachable: {type(error).__name__}") from error
        if response.status_code in (401, 403):
            raise SearchError("Tavily rejected the API key. Check TAVILY_API_KEY in .env.")
        if response.status_code == 429 or response.status_code == 432:
            raise SearchError("Tavily quota reached.")
        if response.status_code >= 400:
            raise SearchError(f"Tavily error {response.status_code}.")
        results = []
        for item in response.json().get("results", []):
            published = (item.get("published_date") or "")[:32]
            results.append({
                "title": (item.get("title") or "Untitled").strip(),
                "url": item.get("url", ""),
                "content": (item.get("content") or "")[:1200],
                "date": _iso_date(published),
            })
        return results

    return search


def _iso_date(text: str) -> str | None:
    """Tavily gives RFC 2822 dates for news ("Mon, 01 Dec 2026 10:00:00 GMT") or ISO dates."""
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        pass
    from email.utils import parsedate_to_datetime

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
