# portfolio-agents

A multi-agent system built with LangGraph. It reads an investment portfolio, researches the market and writes a sourced analysis report. A web interface shows the agents working live.

## Architecture

```mermaid
graph TD
  START([start]) --> S[team_supervisor]
  S -. read_portfolio .-> R[read_portfolio_agent]
  S -. search .-> Q[search_agent]
  S -. writer .-> W[doc_writer_agent]
  S -. FINISH .-> END([end])
  R --> S
  Q --> S
  W --> S
```

A supervisor sits at the centre. It picks one agent at a time, and every agent hands control back to it.

| Agent | Role | Tools |
|---|---|---|
| `team_supervisor` | Picks the next agent and gives a one-sentence reason | none (structured output) |
| `read_portfolio_agent` | Loads and validates the portfolio file, then computes the allocation | `read_portfolio`, `portfolio_summary` |
| `search_agent` | Gets prices, computes performance, plans and runs web searches | `get_market_prices` (Yahoo Finance), `portfolio_performance`, Tavily search |
| `doc_writer_agent` | Writes the commentary and recommendations, has them verified, revises once | none: it only gets a fact sheet and numbered sources |

The model is `openai/gpt-oss-120b` on Groq. **Mock mode** swaps the model, the search and the prices for fakes, so the whole graph runs offline without any key.

### How the agents coordinate

The agents never call each other. They share one **graph state** (`graph.py`, `AgentState`): each node reads what it needs and returns only what it adds (`summary`, `performance`, `sources`, `report`, ...).

### How decisions are made: the model proposes, the code verifies

- **Routing.** The supervisor's choice goes through guards: no writer before the portfolio and the research, never the same agent twice, at most 6 decisions. If the model's answer can't be used, rule-based routing takes over. Every correction shows up in the timeline.
- **Searches.** The search agent's model proposes its own queries. The code dates them, removes duplicates, caps them at 6 and makes sure they cover the market, the macro economy, the largest positions, the weakest stock and any sector above 40%. News older than six months is dropped.
- **Verification.** The writer never computes a number. Every sentence is checked (`verify.py`): figures must exist in the data or in a cited source, best and worst performers must be named correctly, there must be no invented thresholds or averages, counts must be right, the tone must match the computed concentration level, and every `[n]` citation must point to a real source. The writer gets **one revision**. Anything still wrong is removed, and Python fills in any section that ends up empty.

### Report structure

1. Introduction on market landscape (cited) · 2. Portfolio Overview · 3. Investment Strategy · 4. Performance Analysis · 5. Recommendations (3 to 5) · 6. Conclusion · 7. References (only the sources actually cited), followed by a "not financial advice" disclaimer. The tables come from Python and the commentary from the model.

## Quick start (Windows PowerShell)

Requires Python 3.11+ and Node.js 20+.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
cd frontend; npm install; cd ..
```

**API keys.** Copy `.env.example` to `.env`, then fill in `GROQ_API_KEY` ([console.groq.com](https://console.groq.com)) and `TAVILY_API_KEY` ([tavily.com](https://tavily.com)). Both have free tiers. To run without keys, set `$env:LLM_PROVIDER = "mock"` before you start the API.

First terminal, the API on port 8000:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agents.api
```

Second terminal, the interface on port 5173:

```powershell
cd frontend; npm run dev
```

Open http://localhost:5173, pick a portfolio and click **Start the analysis**.

You can also use the command line. Reports are saved in `outputs/`:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agents "Write a report on data/portfolios/balanced.json"
```

In mock mode the writer's first draft deliberately contains an invented figure, so you can watch the verification and the revision happen.

### Your own portfolio

Upload a JSON file in the interface, or put it in `data/portfolios/`:

```json
[{"symbol": "AAPL", "sector": "Technology", "quantity": 20, "purchase_price": 172.40,
  "total_invested": 3448.00, "purchase_date": "2022-06-08"}]
```

Each line is validated: quantity and prices must be positive, `total_invested` must match quantity × price (within 1%), and dates can't be in the future. All problems are listed at once (try `invalid.json`).

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

The tests run in mock mode and never touch the network.

## Project layout

```
src/portfolio_agents/
  graph.py       state, supervisor, guards, graph assembly
  agents.py      portfolio reader and search agent (search planning)
  writer.py      report writer, revision, report assembly
  verify.py      sentence-by-sentence verification
  facts.py       fact sheet and concentration level
  portfolio.py   validation and allocation summary
  market.py      Yahoo Finance prices and performance
  search.py      Tavily search
  llm.py         Groq structured-output wrapper
  mock.py        fake model, prices and news
  runs.py, api.py  background runs and FastAPI + Server-Sent Events
frontend/        React + TypeScript live interface (Vite)
```

## Known limitations

- Prices come from Yahoo Finance through `yfinance`, which is unofficial. A missing price is reported as unavailable and never estimated.
- The verifier is based on rules (regular expressions), so it can't catch every wrong claim. It is deliberately strict about figures.
- Each report makes about 5 to 8 model calls and up to 6 Tavily searches, so free quotas can run out.
- The API has no authentication. Run it only on your own machine.
