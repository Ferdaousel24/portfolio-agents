"""The fact sheet given to the writer: every number it may use, computed in Python."""

from __future__ import annotations

# Common rules of thumb, used only to compute a level. The writer sees the level, not these.
MAX_POSITION_PCT = 20.0
MAX_SECTOR_PCT = 30.0
MAX_TOP3_PCT = 60.0


def concentration_level(position_pct: float, sector_pct: float, top3_pct: float) -> str:
    """low: no benchmark exceeded; moderate: one; high: two or more, or one by half again."""
    ratios = (position_pct / MAX_POSITION_PCT, sector_pct / MAX_SECTOR_PCT, top3_pct / MAX_TOP3_PCT)
    exceeded = [r for r in ratios if r > 1]
    if len(exceeded) >= 2 or any(r >= 1.5 for r in exceeded):
        return "high"
    return "moderate" if exceeded else "low"


def build_facts(summary: dict, performance: dict | None) -> dict:
    perf = performance if performance and performance.get("available") else None
    by_symbol = {p["symbol"]: p for p in perf["positions"]} if perf else {}
    sector_perf = {s["name"]: s for s in perf["sectors"]} if perf else {}

    positions = []
    for p in summary["positions"]:
        row = {"symbol": p["symbol"], "sector": p["sector"], "quantity": p["quantity"],
               "invested": p["invested"], "weight_at_cost_pct": p["weight_pct"]}
        if p["symbol"] in by_symbol:
            q = by_symbol[p["symbol"]]
            row |= {"price": q["price"], "value": q["value"], "weight_at_value_pct": q["value_weight_pct"],
                    "gain": q["gain"], "gain_pct": q["gain_pct"], "annualized_pct": q["annualized_pct"]}
        positions.append(row)

    sectors = []
    for s in summary["sectors"]:
        row = {"name": s["name"], "invested": s["invested"], "weight_at_cost_pct": s["weight_pct"]}
        if s["name"] in sector_perf:
            q = sector_perf[s["name"]]
            row |= {"value": q["value"], "weight_at_value_pct": q["value_weight_pct"],
                    "gain": q["gain"], "gain_pct": q["gain_pct"], "annualized_pct": q["annualized_pct"]}
        sectors.append(row)

    facts = {
        "total_invested": summary["total_invested"],
        "security_count": summary["security_count"],
        "sector_count": summary["sector_count"],
        "purchase_count": summary["purchase_count"],
        "first_purchase": summary["first_purchase"],
        "last_purchase": summary["last_purchase"],
        "largest_position_at_cost": summary["top_position"],
        "top3_weight_at_cost_pct": summary["top3_weight_pct"],
        "largest_sector_at_cost": {"name": summary["top_sector"]["name"],
                                   "weight_pct": summary["top_sector"]["weight_pct"]},
        "positions": positions,
        "sectors": sectors,
    }
    if perf:
        top_value = max(perf["positions"], key=lambda r: r["value"])
        top_sector_value = max(perf["sectors"], key=lambda s: s["value"])
        top3_value = round(sum(sorted((r["value_weight_pct"] for r in perf["positions"]),
                                      reverse=True)[:3]), 2)
        facts |= {
            "as_of": perf["as_of"],
            "current_value": perf["value"],
            "total_gain": perf["gain"],
            "total_gain_pct": perf["gain_pct"],
            "annualized_return_pct": perf["annualized_pct"],
            "largest_position_at_value": {"symbol": top_value["symbol"],
                                          "weight_pct": top_value["value_weight_pct"]},
            "top3_weight_at_value_pct": top3_value,
            "largest_sector_at_value": {"name": top_sector_value["name"],
                                        "weight_pct": top_sector_value["value_weight_pct"]},
            "best_performer": perf["best"],
            "worst_performer": perf["worst"],
            "largest_dollar_gain": perf["largest_gain"],
            "smallest_dollar_gain": perf["smallest_gain"],
            "prices_unavailable": perf["unavailable"],
        }
        level = concentration_level(top_value["value_weight_pct"], top_sector_value["value_weight_pct"],
                                    top3_value)
    else:
        facts["prices_unavailable"] = [p["symbol"] for p in summary["positions"]]
        level = concentration_level(summary["top_position"]["weight_pct"],
                                    summary["top_sector"]["weight_pct"], summary["top3_weight_pct"])
    facts["concentration_level"] = level
    return facts
