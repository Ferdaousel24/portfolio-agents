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

| Agent | Role | LangChain tools |
|---|---|---|
| `team_supervisor` | Oversees and orchestrates the three agents: picks the next one depending on the user's query, with a one-sentence reason | none (structured output) |
| `read_portfolio_agent` | Reads the portfolio from the given path, validates it and computes the allocation | `read_portfolio`, `portfolio_summary` |
| `search_agent` | Retrieves relevant websites: plans its searches, gets prices and computes performance | `tavily_tool` (LangChain's pre-built Tavily tool, `langchain-tavily`), `get_market_prices` (Yahoo Finance), `portfolio_performance` |
| `doc_writer_agent` | Writes the detailed report with the required outline, has it verified, revises once | none: it only gets a fact sheet and numbered sources |

The tools are LangChain tools (`tools.py`, `@tool`). The model is `openai/gpt-oss-120b` on Groq through LangChain (`ChatGroq`, `llm.py`). **Mock mode** swaps the model, `tavily_tool` and the prices for fakes with the same interface, so the whole graph runs offline without any key.

## Assignment criteria

### 1. The role and interaction of the agents

Each agent has one job and its own tools (see the table above). The agents never call each other: every interaction goes through `team_supervisor`. The path depends on the user's query:

- **Full report:** supervisor → `read_portfolio_agent` → supervisor → `search_agent` → supervisor → `doc_writer_agent` → supervisor → FINISH.
- **Market question** ("What is happening in the energy sector?"): supervisor → `search_agent` → supervisor → FINISH.
- **Invalid portfolio:** supervisor → `read_portfolio_agent` (rejects the file and lists every problem) → supervisor → FINISH, with no report.

### 2. Communication and coordination

The agents communicate through a **shared graph state** (`AgentState` in `graph.py`), not through free-form chat. Each node reads what it needs and returns only what it adds.

| State field | Written by | Read by |
|---|---|---|
| `request`, `portfolio_path`, `wants_report` | the user | supervisor, all agents |
| `summary` | `read_portfolio_agent` | `search_agent`, `doc_writer_agent` |
| `performance`, `sources`, `research_notes` | `search_agent` | `doc_writer_agent`, result |
| `report` | `doc_writer_agent` | supervisor (the work is done) |
| `next`, `reason`, `iterations` | supervisor | the graph's conditional edge |
| `steps`, `errors` | every node (appended) | supervisor, interface |

**Coordination** is centralised in the graph: one edge from START to the supervisor, a conditional edge from the supervisor to the chosen agent (or END), and an edge from every agent back to the supervisor. Every step is also published as an event and streamed to the web interface (Server-Sent Events), so the coordination can be watched live.

### 3. Decision-making strategies

The common principle is that **the model proposes and the code verifies**.

- **Routing.** The supervisor's model reads a summary of the state and returns `{next, reason}`. Guards then correct impossible choices: no writer before the portfolio and the research, never the same agent twice, at most 6 decisions. If the model's answer can't be used, rule-based routing takes over. Every correction shows up in the timeline.
- **Searches.** The search agent's model proposes its own queries, each with a reason. The code dates them, removes duplicates, caps them at 6 and makes sure they cover the market, the macro economy, the largest positions, the weakest stock and any sector above 40%. News older than six months is dropped.
- **Verification.** The writer never computes a number. Every sentence is checked (`verify.py`): figures must exist in the data or in a cited source, best and worst performers must be named correctly, there must be no invented thresholds or averages, counts must be right, the tone must match the computed concentration level, and every `[n]` citation must point to a real source. The writer gets **one revision**. Anything still wrong is removed, and Python fills in any section that ends up empty.

### 4. Practical benefits of a multi-agent architecture in finance

- **Facts kept apart from language.** Calculations are deterministic Python tools, and the model only chooses and explains. In finance, an invented figure is worse than no figure.
- **Traceability.** Each decision has a reason, each search has a reason and each market claim has a source, so a reader can audit how the report was produced.
- **Specialisation.** Each agent has a short prompt and only the tools it needs. That is easier to test and improve than one large prompt that does everything.
- **Control points.** Because the work passes through a supervisor and a verification step, rules can be enforced between agents.
- **Resilience.** Failures stay local: an unavailable price is reported as unavailable (never estimated), and each model step has a fallback.
- **Extensibility.** A new specialist (risk, ESG, tax) is one more node connected to the supervisor.

The cost is real too: more model calls, more latency and more code than a single prompt.

## Report structure

The outline required by the assignment: **Introduction on market landscape** (cited) · **Portfolio Overview** · **Investment Strategy** · **Performance Analysis** · **Recommendations** (3 to 5) · **Conclusion** · **References** (only the sources actually cited), followed by a "not financial advice" disclaimer. The tables come from Python and the commentary from the model.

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
  tools.py       the agents' LangChain tools
  search.py      tavily_tool (langchain-tavily) and result parsing
  llm.py         ChatGroq structured output
  mock.py        fake model, prices and news
  runs.py, api.py  background runs and FastAPI + Server-Sent Events
frontend/        React + TypeScript live interface (Vite)
```

## Known limitations

- Prices come from Yahoo Finance through `yfinance`, which is unofficial. A missing price is reported as unavailable and never estimated.
- The verifier is based on rules (regular expressions), so it can't catch every wrong claim. It is deliberately strict about figures.
- Each report makes about 5 to 8 model calls and up to 6 Tavily searches, so free quotas can run out.
- The API has no authentication. Run it only on your own machine.
