"""Command line: run the graph and print each step."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from .config import OUTPUT_DIR, ConfigError, load_settings
from .graph import build_graph, initial_state
from .services import build_services


def save_report(markdown: str, output_dir: Path = OUTPUT_DIR) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"report_{datetime.now():%Y%m%d_%H%M%S}.md"
    path.write_text(markdown, encoding="utf-8")
    return path


def _print_event(type: str, **data) -> None:
    if type == "decision":
        print(f"\n> supervisor -> {data['next']}: {data['reason']}")
    elif type == "agent_started":
        print(f"  [{data['agent']}] started")
    elif type == "tool":
        print(f"    tool {data['name']} {data['args']}")
    elif type == "search":
        print(f"    search {data['index']}/{data['total']}: {data['query']}  ({data['reason']})")
    elif type == "verification":
        print(f"    verification round {data['round']}: {len(data['problems'])} problem(s)")
        for p in data["problems"]:
            print(f"      - {p['field']}: {p['reason']}")
    elif type == "revision":
        print(f"    revision requested ({data['count']} problem(s))")
    elif type == "cleanup":
        for r in data["removed"]:
            print(f"    removed: {r[:120]}")
    elif type in ("notice", "portfolio_invalid", "guard"):
        print(f"    ! {data.get('message') or data}")
        for p in data.get("problems", []):
            print(f"      - {p}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="portfolio-agents", description=__doc__)
    parser.add_argument("request", help='e.g. "Write a report on data/portfolios/balanced.json"')
    parser.add_argument("--portfolio", help="portfolio file under data/portfolios")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    try:
        services = build_services(load_settings(), emit=_print_event, delay=0)
    except ConfigError as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 2
    state = build_graph(services).invoke(initial_state(args.request, args.portfolio))
    result = state.get("report") or state.get("research_notes")
    if not result:
        print(f"\nNo result: {state.get('reason')}")
        return 1
    print("\n" + result)
    if state.get("report"):
        print(f"\nSaved to {save_report(state['report'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
