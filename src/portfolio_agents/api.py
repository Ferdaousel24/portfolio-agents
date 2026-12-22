"""HTTP API (FastAPI) on top of the graph, with a Server-Sent Events stream per run."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Literal

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .cli import save_report
from .config import PROJECT_ROOT, UPLOAD_DIR, Settings, load_settings
from .portfolio import PortfolioError, list_portfolios, load_portfolio, parse_holdings, summarize
from .runs import RunError, RunManager

FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
MAX_UPLOAD_LINES = 200


class RunRequest(BaseModel):
    mode: Literal["report", "market", "free"]
    portfolio: str | None = Field(default=None, max_length=120)
    holdings: list | None = Field(default=None, max_length=MAX_UPLOAD_LINES)
    question: str | None = Field(default=None, max_length=800)
    instruction: str | None = Field(default=None, max_length=400)


def _portfolio_error(error: PortfolioError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"message": str(error), "problems": error.problems})


def _store_upload(holdings: list) -> str:
    """Validated uploads are written under data/portfolios/uploads, the only place agents read."""
    parse_holdings(holdings)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    name = f"upload_{uuid.uuid4().hex[:8]}.json"
    (UPLOAD_DIR / name).write_text(json.dumps(holdings, indent=1), encoding="utf-8")
    return f"data/portfolios/uploads/{name}"


def build_request(body: RunRequest, path: str | None) -> str:
    if body.mode == "report":
        text = f"Write a full analysis report on {path}."
        if body.instruction and body.instruction.strip():
            text += f" Extra instruction: {body.instruction.strip()}"
        return text
    question = (body.question or "").strip()
    if body.mode == "free" and path:
        question += f" (portfolio: {path})"
    return question


def create_app(settings: Settings | None = None, delay: float = 0.6) -> FastAPI:
    settings = settings or load_settings()
    manager = RunManager(settings, delay=delay, save=save_report)
    app = FastAPI(title="Portfolio Agents API")
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["*"], allow_headers=["*"])

    @app.exception_handler(RunError)
    async def _run_error(_: Request, error: RunError):
        return JSONResponse(status_code=error.status, content={"message": str(error)})

    @app.get("/api/health")
    def health():
        return {"ok": True, "mock": settings.mock,
                "model": "mock model" if settings.mock else settings.groq_model}

    @app.get("/api/portfolios")
    def portfolios():
        return [{"name": name} for name in list_portfolios()]

    @app.get("/api/portfolios/{name}")
    def portfolio(name: str):
        try:
            return summarize(load_portfolio(name))
        except PortfolioError as error:
            return _portfolio_error(error)

    @app.post("/api/portfolios/validate")
    def validate(holdings: list = Body(...)):
        try:
            return summarize(parse_holdings(holdings))
        except PortfolioError as error:
            return _portfolio_error(error)

    @app.post("/api/runs")
    def start_run(body: RunRequest):
        path = None
        if body.holdings is not None:
            try:
                path = _store_upload(body.holdings)
            except PortfolioError as error:
                return _portfolio_error(error)
        elif body.portfolio:
            if "/" in body.portfolio or "\\" in body.portfolio:
                raise HTTPException(400, "Give a file name from data/portfolios.")
            path = f"data/portfolios/{body.portfolio}"
        if body.mode == "report" and not path:
            raise HTTPException(400, "A report needs a portfolio.")
        if body.mode != "report" and not (body.question or "").strip():
            raise HTTPException(400, "Write a question.")
        meta = {"portfolio": body.portfolio or ("upload" if path else None), "mock": settings.mock,
                "model": "mock model" if settings.mock else settings.groq_model}
        run = manager.start(body.mode, build_request(body, path), path, meta)
        return {"id": run.id}

    @app.get("/api/runs/{run_id}/events")
    async def events(run_id: str, request: Request, after: int = 0):
        run = manager.get(run_id)

        async def stream():
            seq = after
            while True:
                for event in run.events_after(seq):
                    seq = event["seq"]
                    yield f"id: {seq}\ndata: {json.dumps(event)}\n\n"
                if run.finished and seq >= len(run.events):
                    yield "event: end\ndata: {}\n\n"
                    return
                if await request.is_disconnected():
                    return
                await asyncio.sleep(0.15)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/api/runs/{run_id}/cancel")
    def cancel(run_id: str):
        manager.get(run_id).cancel.set()
        return {"ok": True}

    @app.get("/api/runs/{run_id}/result")
    def result(run_id: str):
        run = manager.get(run_id)
        if not run.result:
            raise HTTPException(404, "No result yet.")
        return run.result

    @app.get("/api/runs/{run_id}/report.md")
    def download(run_id: str):
        run = manager.get(run_id)
        if not run.result:
            raise HTTPException(404, "No result yet.")
        return PlainTextResponse(run.result["markdown"], media_type="text/markdown",
                                 headers={"Content-Disposition": f'attachment; filename="report_{run_id[:8]}.md"'})

    if FRONTEND_DIST.is_dir():  # production build served by the same process
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
    return app


def main() -> None:
    import os

    import uvicorn

    uvicorn.run(create_app(), host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8000")))


if __name__ == "__main__":
    main()
