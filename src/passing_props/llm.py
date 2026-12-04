"""Model client used only by the Passing Research agent and the Arbiter.

The lines job does not import this module.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from passing_props.errors import FailClosedError
from passing_props.files import redact

Opener = Callable[..., Any]


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ModelTurn:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)


class LLMClient(Protocol):
    def complete(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
    ) -> ModelTurn:
        """One model turn. `system` is the spec prompt, unmodified."""


class OpenAICompatibleClient:
    """Chat-completions client. The API key stays in the Authorization header."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        opener: Opener | None = None,
        timeout: float = 60.0,
    ) -> None:
        if not api_key or not base_url or not model:
            raise FailClosedError(
                "LLM client needs an API key, base URL, and model. Refusing to fabricate output.",
                stage="llm",
            )
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.opener = opener or urllib.request.urlopen
        self.timeout = timeout

    def complete(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
    ) -> ModelTurn:
        url = f"{self.base_url}/chat/completions"
        body: dict[str, Any] = {
            "model": self.model,
            "temperature": 0,
            "messages": [{"role": "system", "content": system}, *messages],
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        raw_body = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=raw_body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "skobet-passing-props/1.0",
            },
            method="POST",
        )
        try:
            with self.opener(request, timeout=self.timeout) as response:
                payload = response.read()
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                detail = ""
            raise FailClosedError(
                f"LLM HTTP {exc.code}",
                stage="llm",
                details=[redact(detail, self.api_key)],
            ) from None
        except urllib.error.URLError as exc:
            raise FailClosedError(
                f"LLM request failed: {redact(str(exc.reason), self.api_key)}",
                stage="llm",
            ) from None
        try:
            data = json.loads(payload.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise FailClosedError(f"LLM returned invalid JSON: {exc}", stage="llm") from None
        if not isinstance(data, dict):
            raise FailClosedError("LLM response must be a JSON object", stage="llm")
        return _parse_turn(data)


def client_from_env() -> OpenAICompatibleClient:
    import os

    api_key = os.environ.get("PASSING_PROPS_LLM_API_KEY", "").strip()
    base_url = os.environ.get("PASSING_PROPS_LLM_BASE_URL", "").strip()
    model = os.environ.get("PASSING_PROPS_LLM_MODEL", "").strip()
    if not api_key or not base_url or not model:
        raise FailClosedError(
            "Research and Arbiter need PASSING_PROPS_LLM_API_KEY, "
            "PASSING_PROPS_LLM_BASE_URL, and PASSING_PROPS_LLM_MODEL. "
            "Refusing to fabricate artifacts.",
            stage="llm",
        )
    return OpenAICompatibleClient(api_key=api_key, base_url=base_url, model=model)


def _parse_turn(data: dict[str, Any]) -> ModelTurn:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise FailClosedError("LLM response missing choices", stage="llm")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(message, dict):
        raise FailClosedError("LLM response missing message", stage="llm")
    tool_calls: list[ToolCall] = []
    for raw in message.get("tool_calls") or []:
        if not isinstance(raw, dict):
            raise FailClosedError("LLM tool call is not an object", stage="llm")
        function = raw.get("function") or {}
        if not isinstance(function, dict):
            raise FailClosedError("LLM tool call is missing a function", stage="llm")
        name = function.get("name")
        if not isinstance(name, str) or not name:
            raise FailClosedError("LLM tool call is missing a name", stage="llm")
        arguments = _parse_arguments(function.get("arguments"))
        call_id = raw.get("id")
        tool_calls.append(
            ToolCall(
                id=str(call_id) if call_id else "",
                name=name,
                arguments=arguments,
            )
        )
    content = message.get("content")
    if content is not None and not isinstance(content, str):
        raise FailClosedError("LLM content must be a string or null", stage="llm")
    return ModelTurn(content=content, tool_calls=tool_calls)


def _parse_arguments(raw: Any) -> dict[str, Any]:
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise FailClosedError(f"Tool arguments are not JSON: {exc}", stage="llm") from None
        if not isinstance(parsed, dict):
            raise FailClosedError("Tool arguments must be a JSON object", stage="llm")
        return parsed
    raise FailClosedError("Tool arguments must be a JSON object", stage="llm")
