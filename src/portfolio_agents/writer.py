"""doc_writer_agent: drafts the commentary, has it verified, revises once, then the report
is assembled with tables computed in Python."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

from .facts import build_facts
from .llm import LLMError
from .search import domain
from .services import Services
from .verify import CITATION, PROSE_FIELDS, Checker, remove_faulty, split_sentences

DISCLAIMER = ("*This report was produced by an automated multi-agent system for information only. "
              "It is not financial advice.*")
MOCK_BANNER = "> **Mock mode:** fake model, fake prices and fake news. These figures are not real."


class Recommendation(BaseModel):
    title: str = Field(description="A short action, e.g. 'Trim AAPL exposure'.")
    detail: str = Field(description="One or two sentences justified by a figure from the facts.")


class ReportNarrative(BaseModel):
    introduction: str = Field(description="Market and interest-rate context, 2-4 sentences, cited [n].")
    overview: str = Field(description="Commentary on the allocation, 2-3 sentences.")
    strategy: str = Field(description="Investment style and main risks, 2-3 sentences.")
    performance: str = Field(description="Drivers of performance, best and worst, 2-4 sentences.")
    recommendations: list[Recommendation] = Field(description="3 to 5 concrete actions.")
    conclusion: str = Field(description="Main takeaway, 1-2 sentences.")


WRITER_PROMPT = """You are the report writer of a portfolio analysis team. Today is {today}.
Write the commentary of the report in English from the FACTS and numbered SOURCES only.
Rules:
- Never compute a number: copy figures exactly as they appear in FACTS (you may round to 1 decimal).
- Every market or news claim cites its source like [2]. Portfolio figures need no citation.
- Do not invent thresholds, targets, limits, benchmarks or a "portfolio average".
- The concentration level is "{level}": your tone about diversification must match it.
- Say "at cost" or "at market value" when you give a weight.
- 3 to 5 recommendations, each justified by a figure from FACTS.
{extra}Answer in JSON."""

REVISION_PROMPT = """Your draft has problems found by the verification step. Fix ONLY them and keep
everything else. A sentence you cannot fix should be removed.
PROBLEMS:
{problems}

YOUR DRAFT:
{draft}"""


def _numbered(sources: list[dict]) -> str:
    return "\n\n".join(f"[{n}] {s['title']} — {domain(s['url'])}, {s.get('date') or 'date unknown'}\n"
                       f"{s['content'][:600]}" for n, s in enumerate(sources, start=1))


def _money(value: float, sign: bool = False) -> str:
    prefix = ("+" if value >= 0 else "−") if sign else ("−" if value < 0 else "")
    return f"{prefix}${abs(value):,.2f}"


def _pct(value: float | None, sign: bool = False) -> str:
    if value is None:
        return "n/a"
    prefix = ("+" if value >= 0 else "−") if sign else ""
    return f"{prefix}{abs(value):.2f}%"


# --- Python fallbacks ----------------------------------------------------------------------

def fallback_recommendations(facts: dict) -> list[dict]:
    recs = []
    pos = facts.get("largest_position_at_value") or facts["largest_position_at_cost"]
    basis = "market value" if "largest_position_at_value" in facts else "cost"
    if pos["weight_pct"] > 15:
        recs.append({"title": f"Review the size of {pos['symbol']}",
                     "detail": f"{pos['symbol']} is {_pct(pos['weight_pct'])} of the portfolio at {basis}; "
                               "trimming it would reduce single-stock risk."})
    sector = facts.get("largest_sector_at_value") or facts["largest_sector_at_cost"]
    recs.append({"title": f"Watch {sector['name']} exposure",
                 "detail": f"{sector['name']} is the largest sector at {_pct(sector['weight_pct'])} of the "
                           f"portfolio at {basis}."})
    if facts.get("worst_performer"):
        w = facts["worst_performer"]
        recs.append({"title": f"Reassess {w['symbol']}",
                     "detail": f"{w['symbol']} is the weakest performer at {_pct(w['gain_pct'], True)}; "
                               "check whether the original thesis still holds."})
    recs.append({"title": "Rebalance periodically",
                 "detail": f"The top three positions weigh {_pct(facts['top3_weight_at_cost_pct'])} at cost; "
                           "a yearly rebalance keeps this in check."})
    return recs


def fallback_text(field: str, facts: dict) -> str:
    if field == "overview":
        return (f"The portfolio holds {facts['security_count']} securities across "
                f"{facts['sector_count']} sectors, for {_money(facts['total_invested'])} invested.")
    if field == "strategy":
        s = facts["largest_sector_at_cost"]
        return (f"The largest sector is {s['name']} at {_pct(s['weight_pct'])} at cost, and the "
                f"concentration level is {facts['concentration_level']}.")
    if field == "performance" and "total_gain_pct" in facts:
        return (f"The portfolio is worth {_money(facts['current_value'])}, a change of "
                f"{_pct(facts['total_gain_pct'], True)} since purchase.")
    if field == "conclusion":
        return f"The portfolio's concentration level is {facts['concentration_level']}."
    return ""


# --- assembly --------------------------------------------------------------------------------

def renumber(narrative: dict, sources: list[dict]) -> tuple[dict, list[dict]]:
    """Keeps only cited sources, numbered in order of first appearance."""
    order: list[int] = []
    texts = [narrative[f] for f in PROSE_FIELDS] + [
        f"{r['title']} {r['detail']}" for r in narrative["recommendations"]]
    for text in texts:
        for n in CITATION.findall(text):
            n = int(n)
            if 1 <= n <= len(sources) and n not in order:
                order.append(n)
    mapping = {old: new for new, old in enumerate(order, start=1)}

    def sub(text: str) -> str:
        return CITATION.sub(lambda m: f"[{mapping[int(m[1])]}]" if int(m[1]) in mapping else "", text)

    out = {f: sub(narrative[f]) for f in PROSE_FIELDS}
    out["recommendations"] = [{"title": sub(r["title"]), "detail": sub(r["detail"])}
                              for r in narrative["recommendations"]]
    return out, [sources[n - 1] for n in order]


def assemble(narrative: dict, facts: dict, sources: list[dict], portfolio_name: str,
             today: str, model: str, mock: bool) -> str:
    narrative, cited = renumber(narrative, sources)
    lines = [f"# Portfolio analysis report: {portfolio_name}", "",
             f"*{today} · {model}*", ""]
    if mock:
        lines += [MOCK_BANNER, ""]

    lines += ["## 1. Introduction on market landscape", "", narrative["introduction"], ""]

    lines += ["## 2. Portfolio Overview", "",
              f"Total invested: **{_money(facts['total_invested'])}** across {facts['security_count']} "
              f"securities and {facts['sector_count']} sectors ({facts['purchase_count']} purchases between "
              f"{facts['first_purchase']} and {facts['last_purchase']}).", "",
              "| Symbol | Sector | Quantity | Invested | Weight at cost |", "|---|---|---:|---:|---:|"]
    for p in facts["positions"]:
        lines.append(f"| {p['symbol']} | {p['sector']} | {p['quantity']:g} | {_money(p['invested'])} | "
                     f"{_pct(p['weight_at_cost_pct'])} |")
    lines += ["", "| Sector | Invested | Weight at cost |", "|---|---:|---:|"]
    for s in facts["sectors"]:
        lines.append(f"| {s['name']} | {_money(s['invested'])} | {_pct(s['weight_at_cost_pct'])} |")
    lines += ["", narrative["overview"], ""]

    lines += ["## 3. Investment Strategy", ""]
    c = facts["largest_position_at_cost"]
    lines.append(f"- Largest position: **{c['symbol']}**, {_pct(c['weight_pct'])} at cost"
                 + (f"; {facts['largest_position_at_value']['symbol']} "
                    f"{_pct(facts['largest_position_at_value']['weight_pct'])} at market value"
                    if "largest_position_at_value" in facts else ""))
    lines.append(f"- Top 3 positions: {_pct(facts['top3_weight_at_cost_pct'])} at cost"
                 + (f", {_pct(facts['top3_weight_at_value_pct'])} at market value"
                    if "top3_weight_at_value_pct" in facts else ""))
    s = facts["largest_sector_at_cost"]
    lines.append(f"- Largest sector: **{s['name']}**, {_pct(s['weight_pct'])} at cost"
                 + (f"; {facts['largest_sector_at_value']['name']} "
                    f"{_pct(facts['largest_sector_at_value']['weight_pct'])} at market value"
                    if "largest_sector_at_value" in facts else ""))
    lines += [f"- Concentration level: **{facts['concentration_level']}**", "", narrative["strategy"], ""]

    lines += ["## 4. Performance Analysis", ""]
    if "current_value" in facts:
        lines += [f"As of {facts['as_of']}: current value **{_money(facts['current_value'])}** for "
                  f"{_money(facts['total_invested'])} invested, a gain of "
                  f"**{_money(facts['total_gain'], True)} ({_pct(facts['total_gain_pct'], True)})**"
                  + (f", or {_pct(facts['annualized_return_pct'], True)} per year."
                     if facts.get("annualized_return_pct") is not None else "."), "",
                  "| Symbol | Price | Value | Gain | Gain % | Annualized |", "|---|---:|---:|---:|---:|---:|"]
        for p in sorted((p for p in facts["positions"] if "value" in p), key=lambda p: -p["value"]):
            lines.append(f"| {p['symbol']} | {_money(p['price'])} | {_money(p['value'])} | "
                         f"{_money(p['gain'], True)} | {_pct(p['gain_pct'], True)} | "
                         f"{_pct(p['annualized_pct'], True)} |")
        lines += ["", "| Sector | Value | Gain | Gain % | Weight at value |", "|---|---:|---:|---:|---:|"]
        for s in sorted((s for s in facts["sectors"] if "value" in s), key=lambda s: -s["value"]):
            lines.append(f"| {s['name']} | {_money(s['value'])} | {_money(s['gain'], True)} | "
                         f"{_pct(s['gain_pct'], True)} | {_pct(s['weight_at_value_pct'])} |")
        b, w = facts["best_performer"], facts["worst_performer"]
        lines += ["", f"Best performer: **{b['symbol']}** ({_pct(b['gain_pct'], True)}). "
                      f"Weakest: **{w['symbol']}** ({_pct(w['gain_pct'], True)})."]
        if facts["prices_unavailable"]:
            lines += ["", f"Prices unavailable (not estimated): {', '.join(facts['prices_unavailable'])}."]
    else:
        lines.append("No market price could be fetched, so performance cannot be computed.")
    lines += ["", narrative["performance"], ""]

    lines += ["## 5. Recommendations", ""]
    lines += [f"- **{r['title'].rstrip(':')}:** {r['detail']}" for r in narrative["recommendations"]]
    lines += ["", "## 6. Conclusion", "", narrative["conclusion"], "", "## 7. References", ""]
    if cited:
        for n, src in enumerate(cited, start=1):
            title = src["title"].replace("[", "(").replace("]", ")")
            lines.append(f"{n}. [{title}](<{src['url']}>) — {domain(src['url'])}, "
                         f"{src.get('date') or 'date unknown'}")
    else:
        lines.append("No source was cited.")
    lines += ["", "---", "", DISCLAIMER, ""]
    return "\n".join(lines)


# --- the agent ---------------------------------------------------------------------------

def doc_writer_node(services: Services):
    def node(state: dict) -> dict:
        facts = build_facts(state["summary"], state.get("performance"))
        sources = state.get("sources", [])
        checker = Checker(facts, sources)
        extra = state["request"].split("Extra instruction:", 1)
        extra_text = f"- The user also asked: {extra[1].strip()[:300]}\n" if len(extra) == 2 else ""
        system = WRITER_PROMPT.format(today=services.today.isoformat(),
                                      level=facts["concentration_level"], extra=extra_text)
        user = f"FACTS:\n{json.dumps(facts)}\n\nSOURCES:\n{_numbered(sources) or 'none'}"
        errors: list[str] = []
        try:
            draft = services.llm.structured(system, user, ReportNarrative, step="doc_writer_agent").model_dump()
        except LLMError as error:
            errors.append(f"Writer: {error}. The report is written from the data only.")
            services.event("notice", level="warning", message=errors[-1])
            draft = {f: "" for f in PROSE_FIELDS} | {"recommendations": []}

        problems = checker.check(draft)
        services.event("verification", round=1, problems=[p.as_dict() for p in problems])
        final = draft
        if problems and any(draft[f] for f in PROSE_FIELDS):
            services.event("revision", count=len(problems))
            listing = "\n".join(f"- {p}" for p in problems)
            try:
                revised = services.llm.structured(
                    system, user + "\n\n" + REVISION_PROMPT.format(problems=listing, draft=json.dumps(draft)),
                    ReportNarrative, step="doc_writer_agent").model_dump()
                final = revised
                problems = checker.check(revised)
                services.event("verification", round=2, problems=[p.as_dict() for p in problems])
            except LLMError as error:
                errors.append(f"Revision failed: {error}")
                services.event("notice", level="warning", message=errors[-1])

        final, removed = remove_faulty(final, problems)
        filled: list[str] = []
        for field in PROSE_FIELDS:
            if field != "introduction" and len(split_sentences(final[field])) == 0:
                final[field] = fallback_text(field, facts)
                filled.append(field)
        if len(final["recommendations"]) < 3:
            existing = {r["title"].lower() for r in final["recommendations"]}
            for rec in fallback_recommendations(facts):
                if len(final["recommendations"]) >= 3:
                    break
                if rec["title"].lower() not in existing:
                    final["recommendations"].append(rec)
            filled.append("recommendations")
        if not final["introduction"]:
            final["introduction"] = "No verified market commentary could be written for this report."
        if removed or filled:
            services.event("cleanup", removed=removed, completed=filled)

        name = Path(state["portfolio_path"]).name
        report = assemble(final, facts, sources, name, services.today.isoformat(),
                          services.llm.name, services.mock)
        return {"steps": ["writer"], "report": report, "errors": errors}

    return node


