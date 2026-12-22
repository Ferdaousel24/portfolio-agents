"""The model: Groq through LangChain (``ChatGroq``), with structured answers validated by Pydantic."""

from __future__ import annotations

import re
import time
from typing import Callable, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)
UsageCallback = Callable[[str, int], None]  # (step, tokens)


class LLMError(RuntimeError):
    """The model failed or returned an unusable answer."""


class LLM(Protocol):
    name: str

    def structured(self, system: str, user: str, schema: type[T], step: str) -> T: ...


def friendly_error(error: Exception) -> str:
    text = f"{type(error).__name__}: {error}"
    lowered = text.lower()
    if "rate limit" in lowered or "429" in lowered:
        return "Groq rate limit reached (free quota). Wait a minute or use mock mode."
    if "401" in lowered or "invalid api key" in lowered or "authentication" in lowered:
        return "Groq rejected the API key. Check GROQ_API_KEY in .env."
    if "timeout" in lowered or "connection" in lowered:
        return "Could not reach Groq (network or timeout)."
    return text[:300]


class GroqLLM:
    def __init__(self, api_key: str, model: str, on_usage: UsageCallback | None = None,
                 timeout: float = 60.0):
        from langchain_groq import ChatGroq

        self.chat = ChatGroq(model=model, api_key=api_key, temperature=0.2, timeout=timeout,
                             max_retries=2)
        self.name = f"groq · {model}"
        self.on_usage = on_usage

    @staticmethod
    def _invoke(runnable, prompt, max_wait: float = 30.0):
        """Free Groq quotas count tokens per minute: on a rate limit, wait as asked, then retry once."""
        try:
            return runnable.invoke(prompt)
        except Exception as error:
            text = str(error)
            if "rate limit" not in text.lower() and "429" not in text:
                raise
            found = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", text)
            wait = (int(found[1] or 0) * 60 + float(found[2]) + 1) if found else 20.0
            if wait > max_wait:
                raise
            time.sleep(wait)
            return runnable.invoke(prompt)

    def structured(self, system: str, user: str, schema: type[T], step: str) -> T:
        messages = [("system", system), ("user", user)]
        last_error: object = None
        for method in ("json_schema", "json_mode"):  # json_mode for models without structured outputs
            runnable = self.chat.with_structured_output(schema, method=method, include_raw=True)
            prompt = messages if method == "json_schema" else [
                ("system", f"{system}\nReturn a JSON object matching this JSON schema:\n"
                           f"{schema.model_json_schema()}"), ("user", user)]
            for _ in range(2):  # one retry when the answer does not parse
                try:
                    out = self._invoke(runnable, prompt)
                except Exception as error:
                    text = str(error)
                    if method == "json_schema" and ("response_format" in text or "json_schema" in text):
                        break  # try json_mode
                    raise LLMError(friendly_error(error)) from error
                usage = getattr(out["raw"], "usage_metadata", None) or {}
                if self.on_usage:
                    self.on_usage(step, usage.get("total_tokens", 0))
                if out["parsed"] is not None:
                    return out["parsed"]
                last_error = out["parsing_error"]
            else:
                break
        raise LLMError(f"Unusable answer from the model: {str(last_error)[:200]}")
