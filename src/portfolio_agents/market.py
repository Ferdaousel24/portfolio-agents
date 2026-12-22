"""Market prices (Yahoo Finance) and portfolio performance, computed in Python.

A price that cannot be fetched is reported as unavailable and never estimated.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Callable

from .config import OUTPUT_DIR

Quote = dict  # {"price": float, "date": "YYYY-MM-DD"}
PriceFetcher = Callable[[list[str]], dict[str, Quote | None]]
CACHE_FILE = OUTPUT_DIR / "cache" / "prices.json"


def yfinance_fetcher(symbols: list[str]) -> dict[str, Quote | None]:
    import yfinance as yf  # imported lazily: slow to import, unused in mock mode

    quotes: dict[str, Quote | None] = {}
    for symbol in symbols:
        try:
            history = yf.Ticker(symbol).history(period="10d", auto_adjust=False)
            closes = history["Close"].dropna()
            if closes.empty:
                quotes[symbol] = None
                continue
            quotes[symbol] = {"price": round(float(closes.iloc[-1]), 2),
                              "date": closes.index[-1].date().isoformat()}
        except Exception:
            quotes[symbol] = None
    return quotes


def cached(fetcher: PriceFetcher, cache_file: Path = CACHE_FILE,
           today: date | None = None) -> PriceFetcher:
    """Keeps today's quotes on disk so that a replay does not hit Yahoo again."""
    day = (today or date.today()).isoformat()

    def fetch(symbols: list[str]) -> dict[str, Quote | None]:
        try:
            store = json.loads(cache_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            store = {}
        todays = store.get(day, {})
        missing = [s for s in symbols if not todays.get(s)]
        if missing:
            todays.update(fetcher(missing))
            try:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps({day: todays}), encoding="utf-8")
            except OSError:
                pass
        return {s: todays.get(s) for s in symbols}

    return fetch


def _annualized(value: float, invested: float, days: float) -> float | None:
    if invested <= 0 or value <= 0 or days < 30:
        return None  # meaningless over a few days
    return round(100 * ((value / invested) ** (365.0 / days) - 1), 2)


def _avg_days(lots: list[dict], today: date) -> float:
    """Holding period weighted by the amount invested in each lot."""
    invested = sum(l["invested"] for l in lots)
    return sum(l["invested"] * (today - date.fromisoformat(l["date"])).days for l in lots) / invested


def compute_performance(summary: dict, quotes: dict[str, Quote | None], today: date) -> dict:
    rows, unavailable = [], []
    sector_acc: dict[str, dict] = defaultdict(lambda: {"invested": 0.0, "value": 0.0, "lots": []})
    for p in summary["positions"]:
        quote = quotes.get(p["symbol"])
        if not quote:
            unavailable.append(p["symbol"])
            continue
        value = p["quantity"] * quote["price"]
        gain = value - p["invested"]
        days = _avg_days(p["lots"], today)
        rows.append({
            "symbol": p["symbol"], "sector": p["sector"],
            "price": quote["price"], "price_date": quote["date"],
            "invested": p["invested"], "value": round(value, 2), "gain": round(gain, 2),
            "gain_pct": round(100 * gain / p["invested"], 2),
            "annualized_pct": _annualized(value, p["invested"], days),
        })
        acc = sector_acc[p["sector"]]
        acc["invested"] += p["invested"]
        acc["value"] += value
        acc["lots"] += p["lots"]

    if not rows:
        return {"as_of": today.isoformat(), "available": False, "unavailable": unavailable,
                "positions": [], "sectors": []}

    invested = sum(r["invested"] for r in rows)
    value = sum(r["value"] for r in rows)
    for r in rows:
        r["value_weight_pct"] = round(100 * r["value"] / value, 2)
    rows.sort(key=lambda r: r["value"], reverse=True)

    sectors = []
    for name, acc in sector_acc.items():
        gain = acc["value"] - acc["invested"]
        sectors.append({
            "name": name, "invested": round(acc["invested"], 2), "value": round(acc["value"], 2),
            "gain": round(gain, 2), "gain_pct": round(100 * gain / acc["invested"], 2),
            "value_weight_pct": round(100 * acc["value"] / value, 2),
            "annualized_pct": _annualized(acc["value"], acc["invested"], _avg_days(acc["lots"], today)),
        })
    sectors.sort(key=lambda s: s["value"], reverse=True)

    all_lots = [lot for acc in sector_acc.values() for lot in acc["lots"]]
    by_pct = sorted(rows, key=lambda r: r["gain_pct"])
    by_gain = sorted(rows, key=lambda r: r["gain"])
    return {
        "as_of": today.isoformat(),
        "available": True,
        "unavailable": unavailable,
        "invested": round(invested, 2),
        "value": round(value, 2),
        "gain": round(value - invested, 2),
        "gain_pct": round(100 * (value - invested) / invested, 2),
        "annualized_pct": _annualized(value, invested, _avg_days(all_lots, today)),
        "positions": rows,
        "sectors": sectors,
        "best": {"symbol": by_pct[-1]["symbol"], "gain_pct": by_pct[-1]["gain_pct"]},
        "worst": {"symbol": by_pct[0]["symbol"], "gain_pct": by_pct[0]["gain_pct"]},
        "largest_gain": {"symbol": by_gain[-1]["symbol"], "gain": by_gain[-1]["gain"]},
        "smallest_gain": {"symbol": by_gain[0]["symbol"], "gain": by_gain[0]["gain"]},
    }
