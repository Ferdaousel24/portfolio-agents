"""Portfolio files: loading, validation and the allocation summary (pure Python, no model)."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from .config import PORTFOLIO_DIR

COST_TOLERANCE = 0.01  # total_invested may differ from quantity * price by 1%


class PortfolioError(ValueError):
    """The portfolio file is missing, unreadable or invalid. ``problems`` lists each issue."""

    def __init__(self, message: str, problems: list[str] | None = None):
        super().__init__(message)
        self.problems = problems or []


class Holding(BaseModel):
    symbol: str = Field(min_length=1, max_length=12)
    sector: str = Field(min_length=1, max_length=60)
    quantity: float = Field(gt=0)
    purchase_price: float = Field(gt=0)
    total_invested: float = Field(gt=0)
    purchase_date: date

    @field_validator("symbol")
    @classmethod
    def _upper(cls, value: str) -> str:
        value = value.strip().upper()
        if not all(c.isalnum() or c in ".-" for c in value):
            raise ValueError("symbol may only contain letters, digits, '.' and '-'")
        return value

    @field_validator("sector")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()

    @field_validator("purchase_date")
    @classmethod
    def _not_future(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("purchase date is in the future")
        return value

    @model_validator(mode="after")
    def _consistent_cost(self) -> "Holding":
        expected = self.quantity * self.purchase_price
        if abs(expected - self.total_invested) > COST_TOLERANCE * expected:
            raise ValueError(
                f"total_invested {self.total_invested:.2f} does not match "
                f"quantity x purchase_price = {expected:.2f}"
            )
        return self


def parse_holdings(raw: object) -> list[Holding]:
    """Validates every line and reports all problems at once."""
    if not isinstance(raw, list) or not raw:
        raise PortfolioError("The portfolio must be a non-empty JSON list of holdings.")
    holdings, problems = [], []
    for index, item in enumerate(raw, start=1):
        try:
            holdings.append(Holding.model_validate(item))
        except ValidationError as error:
            label = item.get("symbol", "?") if isinstance(item, dict) else "?"
            for issue in error.errors():
                where = ".".join(str(p) for p in issue["loc"]) or "line"
                message = issue["msg"].removeprefix("Value error, ")
                problems.append(f"Line {index} ({label}) {where}: {message}")
    if problems:
        raise PortfolioError(f"{len(problems)} problem(s) in the portfolio.", problems)
    return holdings


def resolve_path(path: str, base: Path = PORTFOLIO_DIR) -> Path:
    """Only files under ``data/portfolios`` can be read."""
    candidate = Path(path)
    if not candidate.is_absolute():
        parts = candidate.parts
        if len(parts) >= 2 and parts[0] == "data" and parts[1] == "portfolios":
            candidate = Path(*parts[2:]) if len(parts) > 2 else Path(".")
        candidate = base / candidate
    resolved = candidate.resolve()
    if base.resolve() not in resolved.parents:
        raise PortfolioError(f"Access refused: {path} is outside data/portfolios.")
    if resolved.suffix.lower() != ".json":
        raise PortfolioError("Only .json portfolio files are accepted.")
    return resolved


def load_portfolio(path: str, base: Path = PORTFOLIO_DIR) -> list[Holding]:
    file = resolve_path(path, base)
    if not file.is_file():
        raise PortfolioError(f"File not found: {path}")
    try:
        raw = json.loads(file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise PortfolioError(f"Invalid JSON: {error.msg} (line {error.lineno}).") from error
    return parse_holdings(raw)


def summarize(holdings: list[Holding]) -> dict:
    """Totals and weights at cost. Repeated purchases of one symbol are merged into a position."""
    total = sum(h.total_invested for h in holdings)
    positions: dict[str, dict] = {}
    sectors: dict[str, float] = defaultdict(float)
    for h in holdings:
        p = positions.setdefault(
            h.symbol,
            {"symbol": h.symbol, "sector": h.sector, "quantity": 0.0, "invested": 0.0,
             "first_purchase": h.purchase_date.isoformat(), "lots": []},
        )
        p["quantity"] += h.quantity
        p["invested"] += h.total_invested
        p["first_purchase"] = min(p["first_purchase"], h.purchase_date.isoformat())
        p["lots"].append({"quantity": h.quantity, "invested": h.total_invested,
                          "date": h.purchase_date.isoformat()})
        sectors[h.sector] += h.total_invested

    rows = sorted(positions.values(), key=lambda p: p["invested"], reverse=True)
    for p in rows:
        p["invested"] = round(p["invested"], 2)
        p["weight_pct"] = round(100 * p["invested"] / total, 2)
        p["avg_price"] = round(p["invested"] / p["quantity"], 2)
    sector_rows = sorted(
        ({"name": name, "invested": round(v, 2), "weight_pct": round(100 * v / total, 2)}
         for name, v in sectors.items()),
        key=lambda s: s["invested"], reverse=True,
    )
    dates = sorted(h.purchase_date.isoformat() for h in holdings)
    return {
        "total_invested": round(total, 2),
        "purchase_count": len(holdings),
        "security_count": len(rows),
        "sector_count": len(sector_rows),
        "first_purchase": dates[0],
        "last_purchase": dates[-1],
        "positions": rows,
        "sectors": sector_rows,
        "top_position": {"symbol": rows[0]["symbol"], "weight_pct": rows[0]["weight_pct"]},
        "top3_weight_pct": round(sum(p["weight_pct"] for p in rows[:3]), 2),
        "top_sector": sector_rows[0],
    }


def list_portfolios(base: Path = PORTFOLIO_DIR) -> list[str]:
    return sorted(p.name for p in base.glob("*.json"))
