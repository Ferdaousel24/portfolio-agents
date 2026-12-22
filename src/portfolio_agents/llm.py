"""A small model interface: structured answers validated by Pydantic, plus usage counting."""

from __future__ import annotations

import json
from typing import Callable, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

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
        from groq import Groq

        self.client = Groq(api_key=api_key, timeout=timeout, max_retries=2)
        self.model = model
        self.name = f"groq · {model}"
        self.on_usage = on_usage

    def _call(self, messages: list[dict], schema: type[BaseModel], step: str) -> str:
        json_schema = schema.model_json_schema()
        try:
            response = self.client.chat.completions.create(
                model=self.model, messages=messages, temperature=0.2,
                response_format={"type": "json_schema",
                                 "json_schema": {"name": schema.__name__, "schema": json_schema}},
            )
        except Exception as error:
            # Models without structured outputs: plain JSON mode, schema given in the prompt.
            if "response_format" not in str(error) and "json_schema" not in str(error):
                raise
            hinted = [{**messages[0], "content": messages[0]["content"]
                       + f"\nReturn a JSON object matching this JSON schema:\n{json.dumps(json_schema)}"},
                      *messages[1:]]
            response = self.client.chat.completions.create(
                model=self.model, messages=hinted, temperature=0.2,
                response_format={"type": "json_object"},
            )
        tokens = response.usage.total_tokens if response.usage else 0
        if self.on_usage:
            self.on_usage(step, tokens)
        return response.choices[0].message.content or ""

    def structured(self, system: str, user: str, schema: type[T], step: str) -> T:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        last_error: Exception | None = None
        for _ in range(2):  # one retry, telling the model what was wrong
            try:
                content = self._call(messages, schema, step)
            except Exception as error:  # network, quota, server
                raise LLMError(friendly_error(error)) from error
            try:
                return schema.model_validate_json(content)
            except (ValidationError, json.JSONDecodeError) as error:
                last_error = error
                messages += [
                    {"role": "assistant", "content": content},
                    {"role": "user", "content": f"Invalid answer: {str(error)[:400]}. "
                                                "Answer again with valid JSON only."},
                ]
        raise LLMError(f"Unusable answer from the model: {str(last_error)[:200]}")
