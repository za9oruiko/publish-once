"""One call to a language model behind any OpenAI-compatible address: OpenRouter, a local server, others."""

import json
import os
import time
from dataclasses import dataclass, field

import httpx
import jsonschema

OPENROUTER = "https://openrouter.ai/api/v1"
TRY_AGAIN = {408, 409, 425, 429, 500, 502, 503, 504}


class ModelError(Exception):
    """The model could not be reached."""


class NoAnswer(ModelError):
    """The model answered twice without the agreed fields."""


@dataclass
class Usage:
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    dollars: float = 0.0

    def add(self, usage: dict) -> None:
        self.calls += 1
        self.tokens_in += usage.get("prompt_tokens") or 0
        self.tokens_out += usage.get("completion_tokens") or 0
        self.dollars += usage.get("cost") or 0.0


@dataclass
class Model:
    name: str
    url: str = OPENROUTER
    key: str = field(default="", repr=False)
    http: httpx.Client = field(default_factory=lambda: httpx.Client(timeout=120), repr=False)
    pause: float = 2.0

    @classmethod
    def from_env(cls) -> "Model | None":
        """The model named in the environment, or nothing if no key is set."""
        url = os.environ.get("MODEL_URL") or OPENROUTER
        key, name = os.environ.get("OPENROUTER_API_KEY", ""), os.environ.get("MODEL", "")
        if not name or (url == OPENROUTER and not key):
            return None
        return cls(name, url.rstrip("/"), key)

    def ask(self, messages: list[dict], schema: dict, usage: Usage) -> dict:
        """The answer as an object that fits the schema. A broken answer is asked for once more."""
        problem = ""
        for _ in range(2):
            text = self._call(messages, schema, usage)
            try:
                answer = json.loads(text[text.find("{") : text.rfind("}") + 1])
                jsonschema.validate(answer, schema)
                return answer
            except (json.JSONDecodeError, jsonschema.ValidationError) as error:
                problem = str(error).splitlines()[0]
        raise NoAnswer(f"{self.name} did not return the agreed fields: {problem}")

    def _call(self, messages: list[dict], schema: dict, usage: Usage) -> str:
        body = {
            "model": self.name,
            "messages": messages,
            "max_tokens": 1500,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": schema},
            },
        }
        if self.url == OPENROUTER:  # no hidden thinking, so that models are compared on equal terms
            body |= {"reasoning": {"effort": "none"}, "provider": {"require_parameters": True}}
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        reason = ""
        for attempt in range(5):
            if attempt:
                time.sleep(self.pause * 2 ** (attempt - 1))
            try:
                reply = self.http.post(f"{self.url}/chat/completions", json=body, headers=headers)
            except httpx.TransportError as error:
                reason = type(error).__name__
                continue
            if reply.status_code in TRY_AGAIN:
                reason = f"HTTP {reply.status_code}"
                continue
            if reply.status_code != 200:
                raise ModelError(f"{self.name}: HTTP {reply.status_code}")
            try:
                data = reply.json()
            except json.JSONDecodeError:
                raise ModelError(f"{self.url} does not answer like a language model") from None
            usage.add(data.get("usage") or {})
            choices = data.get("choices") or []
            content = choices[0]["message"].get("content") if choices else ""
            if content:
                return content
            reason = "an empty answer"
        raise ModelError(f"{self.name}: {reason} after 5 attempts")
