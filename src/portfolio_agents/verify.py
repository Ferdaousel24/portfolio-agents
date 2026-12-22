"""Checks every sentence the writer produced against the fact sheet and the sources.

- each percentage and amount must exist in the data (or in a cited source);
- best / worst performers and contributors must be named correctly;
- no invented threshold, target, limit or "portfolio average";
- counts of securities and sectors must be right;
- the tone must match the computed concentration level;
- a citation [n] must point to an existing source.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'(\[*])")
CITATION = re.compile(r"\[(\d+)\]")
ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
NUMBER = re.compile(r"(?<![\w.])([-+−]?)(\$?)(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s?(%|percent\b)?")

_WORDS = "one two three four five six seven eight nine ten eleven twelve".split()
_COUNT = re.compile(rf"\b(\d+|{'|'.join(_WORDS)})[\s-]+(?:different |distinct |individual )?"
                    r"(sectors?|securities|stocks|holdings|positions|companies)\b", re.I)
_COUNT_CONTEXT = re.compile(r"\b(across|spans?|spanning|holds?|contains?|comprises?|of|in|total)\s+$", re.I)

_BEST = re.compile(r"\b(best|top[\s-]perform\w*|strongest|highest (?:gain|return)\w*)\b", re.I)
_WORST = re.compile(r"\b(worst|weakest|poorest|laggard|lowest (?:gain|return)\w*)\b", re.I)
_TOP_CONTRIB = re.compile(r"\b((?:largest|biggest|main|top|primary) (?:dollar )?(?:gain|contribut)\w*)\b", re.I)
_NOT_FIRST = re.compile(r"\b(second|third|among|one of|next)\b", re.I)
_RULES = re.compile(r"\b(thresholds?|guidelines?|mandates?|ceilings?|investment polic(?:y|ies)|"
                    r"(?:the|a|its|\d+%) (?:\w+ )?(?:limit|cap|target|benchmark)s?\b|"
                    r"(?:portfolio|sector)(?:'s)? average)", re.I)
_PORTFOLIO_WORDS = re.compile(r"\b(portfolio|allocation|holdings?|positions?|weight\w*|exposure)\b", re.I)

TONE = {
    "high": re.compile(r"\b((?:well|broadly|highly|adequately)[\s-](?:diversified|balanced)|"
                       r"(?:low|limited|minimal|no) concentration)", re.I),
    "moderate": re.compile(r"\b((?:highly|heavily|extremely|very)[\s-]concentrated|"
                           r"(?:well|broadly|highly)[\s-]diversified)", re.I),
    "low": re.compile(r"\b((?:highly|heavily|extremely|very)[\s-]concentrated|"
                      r"(?:high|heavy|severe|significant) concentration)", re.I),
}


@dataclass(frozen=True)
class Problem:
    field: str
    reason: str
    sentence: str = ""

    def __str__(self) -> str:
        return f'{self.field}: {self.reason}' + (f' Sentence: "{self.sentence}"' if self.sentence else "")

    def as_dict(self) -> dict:
        return {"field": self.field, "reason": self.reason, "sentence": self.sentence}


def split_sentences(text: str) -> list[str]:
    return [s for line in text.splitlines() for s in SENTENCE_END.split(line.strip()) if s]


def _flatten_numbers(value, out: set[float]) -> None:
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        out.add(abs(float(value)))
    elif isinstance(value, dict):
        for v in value.values():
            _flatten_numbers(v, out)
    elif isinstance(value, list):
        for v in value:
            _flatten_numbers(v, out)


def numbers_in_text(text: str) -> set[float]:
    found = set()
    for m in NUMBER.finditer(ISO_DATE.sub(" ", text)):
        found.add(abs(float(m[3].replace(",", "") + (m[4] or ""))))
    return found


def figures(sentence: str) -> list[tuple[str, float, bool]]:
    """(text, value, significant): money, percentages and decimals are significant;
    years, citations and small counts are not."""
    clean = CITATION.sub(" ", ISO_DATE.sub(" ", sentence))
    out = []
    for m in NUMBER.finditer(clean):
        value = float(m[3].replace(",", "") + (m[4] or ""))
        money, pct, decimal = bool(m[2]), bool(m[5]), bool(m[4])
        year = not (money or pct or decimal) and 1990 <= value <= 2100
        small = not (money or pct or decimal) and value <= 12
        out.append((m[0].strip(), value, not (year or small)))
    return out


class Checker:
    def __init__(self, facts: dict, sources: list[dict]):
        self.facts = facts
        self.sources = sources
        self.known: set[float] = set()
        _flatten_numbers(facts, self.known)
        self.symbols = [p["symbol"] for p in facts["positions"]]

    def _known(self, value: float, extra: set[float]) -> bool:
        for k in self.known | extra:
            if abs(value - k) <= 0.011 or abs(value - round(k, 1)) < 1e-9:
                return True
            if k >= 10 and abs(value - round(k)) < 1e-9:
                return True
        return False

    def _mentioned(self, sentence: str) -> set[str]:
        return {s for s in self.symbols if re.search(rf"\b{re.escape(s)}\b", sentence)}

    def sentence_problems(self, field: str, sentence: str) -> list[Problem]:
        problems: list[Problem] = []
        cited = [int(n) for n in CITATION.findall(sentence)]
        for n in cited:
            if not 1 <= n <= len(self.sources):
                problems.append(Problem(field, f"citation [{n}] does not match any source.", sentence))
        extra: set[float] = set()
        for n in cited:
            if 1 <= n <= len(self.sources):
                extra |= numbers_in_text(self.sources[n - 1].get("content", ""))
        for text, value, significant in figures(sentence):
            if significant and not self._known(abs(value), extra):
                problems.append(Problem(field, f"figure not in the data: {text}.", sentence))

        for m in _COUNT.finditer(sentence):
            if not _COUNT_CONTEXT.search(sentence[: m.start()]):
                continue
            raw = m[1].lower()
            value = int(raw) if raw.isdigit() else _WORDS.index(raw) + 1
            sectors = m[2].lower().startswith("sector")
            expected = self.facts["sector_count" if sectors else "security_count"]
            if value != expected:
                what = "sectors" if sectors else "securities"
                problems.append(Problem(field, f"wrong count: the portfolio has {expected} {what}.", sentence))

        mentioned = self._mentioned(sentence)
        if mentioned and not _NOT_FIRST.search(sentence):
            for pattern, key, label in ((_BEST, "best_performer", "best performer"),
                                        (_WORST, "worst_performer", "worst performer"),
                                        (_TOP_CONTRIB, "largest_dollar_gain", "largest dollar gain")):
                truth = self.facts.get(key)
                if truth and pattern.search(sentence) and truth["symbol"] not in mentioned:
                    problems.append(Problem(field, f"the {label} is {truth['symbol']}.", sentence))

        rule = _RULES.search(sentence)
        if rule and not (cited and not _PORTFOLIO_WORDS.search(sentence)):
            problems.append(Problem(field, f'"{rule[0]}": no threshold, target, limit or average '
                                           "exists in the data.", sentence))

        level = self.facts["concentration_level"]
        tone = TONE[level].search(sentence)
        if tone and not re.search(r"\b(not|isn't|less|more|toward|improve)\b", sentence, re.I):
            problems.append(Problem(field, f'"{tone[0]}" contradicts the computed concentration '
                                           f"level ({level}).", sentence))
        return problems

    def check(self, narrative: dict) -> list[Problem]:
        problems: list[Problem] = []
        for field in PROSE_FIELDS:
            for sentence in split_sentences(narrative.get(field, "")):
                problems += self.sentence_problems(field, sentence)
        if self.sources and not CITATION.search(narrative.get("introduction", "")):
            problems.append(Problem("introduction", "market claims must cite at least one source [n]."))
        recs = narrative.get("recommendations", [])
        if not 3 <= len(recs) <= 5:
            problems.append(Problem("recommendations", f"{len(recs)} recommendations; 3 to 5 are required."))
        for i, rec in enumerate(recs, start=1):
            text = f"{rec['title']}: {rec['detail']}"
            field = f"recommendations[{i}]"
            problems += self.sentence_problems(field, text)
            if not any(sig for _, _, sig in figures(text)):
                problems.append(Problem(field, "no supporting figure from the data.", text))
        return problems


PROSE_FIELDS = ("introduction", "overview", "strategy", "performance", "conclusion")


def remove_faulty(narrative: dict, problems: list[Problem]) -> tuple[dict, list[str]]:
    """Removes the sentences and recommendations that are still wrong after the revision."""
    bad = {(p.field, p.sentence) for p in problems if p.sentence}
    removed: list[str] = []
    cleaned = dict(narrative)
    for field in PROSE_FIELDS:
        kept = []
        for sentence in split_sentences(narrative.get(field, "")):
            if (field, sentence) in bad:
                removed.append(f"{field}: {sentence}")
            else:
                kept.append(sentence)
        cleaned[field] = " ".join(kept)
    recs = []
    for i, rec in enumerate(narrative.get("recommendations", []), start=1):
        if any(p.field == f"recommendations[{i}]" for p in problems):
            removed.append(f"recommendation: {rec['title']}")
        else:
            recs.append(rec)
    cleaned["recommendations"] = recs[:5]
    return cleaned, removed


def facts_json(facts: dict) -> str:
    return json.dumps(facts, indent=None)
