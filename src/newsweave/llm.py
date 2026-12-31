"""OpenCode Go API client (OpenAI-compatible Chat Completions).

The OpenCode Go subscription exposes an OpenAI-compatible endpoint at
``https://opencode.ai/inference/go/openai/v1``. Every Go text model works through it
(translations are handled server-side). This client adds the headers Go asks clients to
send, strict Pydantic-validated JSON responses, bounded retries and usage accounting based
on the `usage.opencode.*` fields Go returns.

Usage inside the Go allowance is not billed per token: the ledger therefore tracks
`usage.opencode.list_cost` (list-price-equivalent, used for the project cap) and
`usage.opencode.allowance` (how much counted against the Go monthly limit) separately.
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Generic, Self, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from . import DEFAULT_USER_AGENT, OPENCODE_GO_BASE_URL, OPENCODE_GO_ROOT
from .config import MODEL_CAPABILITIES

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """Base class for LLM client errors."""


class MissingAPIKeyError(LLMError):
    """Raised when OPENCODE_API_KEY is not available."""


class LLMConfigurationError(LLMError):
    """Raised for invalid client/role settings before a request is made."""


class LLMApiError(LLMError):
    """Raised when the OpenCode Go API returns an error or is unreachable."""

    def __init__(self, message: str, *, status_code: int | None = None, response_body: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body


class LLMResponseError(LLMError):
    """Raised when a response cannot be parsed into the requested schema."""


class LLMBudgetExceeded(LLMError):
    """Raised when cumulative list-price-equivalent usage passes the configured cap."""


@dataclass
class UsageRecord:
    """Usage reported by one Go API response."""

    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost: float = 0.0
    list_cost: float = 0.0
    allowance: float = 0.0
    billing_source: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_usage(cls, model: str, usage: dict[str, Any] | None) -> UsageRecord:
        usage = usage or {}
        prompt = int(usage.get("prompt_tokens", usage.get("input_tokens", 0)) or 0)
        completion = int(usage.get("completion_tokens", usage.get("output_tokens", 0)) or 0)
        total = int(usage.get("total_tokens", prompt + completion) or 0)
        if not total:
            total = prompt + completion
        op = usage.get("opencode") or {}
        cost = float(usage.get("cost", 0.0) or 0.0)
        list_cost = float(op.get("list_cost", cost) or 0.0)
        allowance = float(op.get("allowance", 0.0) or 0.0)
        billing_source = op.get("billing_source")
        return cls(
            model=model,
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=total,
            cost=cost,
            list_cost=list_cost,
            allowance=allowance,
            billing_source=billing_source if billing_source is None else str(billing_source),
            raw=usage,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "cost": self.cost,
            "list_cost": self.list_cost,
            "allowance": self.allowance,
            "billing_source": self.billing_source,
        }


@dataclass
class UsageLedger:
    """Running usage totals with an optional fail-closed list-price cap."""

    max_list_price_usd: float | None = None
    entries: list[UsageRecord] = field(default_factory=list)
    warn_fraction: float = 0.70
    warned: bool = False

    def record(self, usage: UsageRecord) -> None:
        self.entries.append(usage)
        if self.max_list_price_usd is not None:
            limit = self.max_list_price_usd
            total = self.total_list_cost
            if not self.warned and limit > 0 and total >= self.warn_fraction * limit:
                self.warned = True
            if total > limit + 1e-9:
                raise LLMBudgetExceeded(
                    f"OpenCode Go usage cap exceeded: list-price-equivalent "
                    f"${total:.4f} > cap ${limit:.4f}"
                )

    @property
    def total_list_cost(self) -> float:
        return sum(e.list_cost for e in self.entries)

    @property
    def total_allowance(self) -> float:
        return sum(e.allowance for e in self.entries)

    @property
    def total_tokens(self) -> int:
        return sum(e.total_tokens for e in self.entries)

    @property
    def call_count(self) -> int:
        return len(self.entries)

    def summary(self) -> dict[str, Any]:
        return {
            "calls": self.call_count,
            "list_price_usd": round(self.total_list_cost, 6),
            "allowance_usd": round(self.total_allowance, 6),
            "total_tokens": self.total_tokens,
            "cap_list_price_usd": self.max_list_price_usd,
        }


@dataclass
class LLMResult(Generic[T]):
    parsed: T
    raw_content: str
    requested_model: str
    response_model: str
    usage: UsageRecord
    session_id: str
    response_format_mode: str
    raw_response: dict[str, Any] = field(default_factory=dict)


def make_session_id(label: str = "newsweave") -> str:
    """Create a stable-format session id for one logical conversation."""
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", label).strip("-").lower()[:32] or "newsweave"
    return f"ses_{slug}_{uuid.uuid4().hex[:16]}"


def _strip_code_fence(text: str) -> str:
    stripped = text.strip()
    match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", stripped, flags=re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else stripped


def _extract_content(data: dict[str, Any]) -> str:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise LLMResponseError("OpenCode Go response has no choices")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(message, dict):
        raise LLMResponseError("OpenCode Go response choice has no message")
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
            elif isinstance(item, str):
                parts.append(item)
        return "".join(parts)
    if content is None:
        raise LLMResponseError("OpenCode Go response has empty content")
    return str(content)


def _parse_json_content(content: str, schema: type[T]) -> T:
    if not content or not content.strip():
        raise ValueError("empty response content")
    text = _strip_code_fence(content)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise
        data = json.loads(text[start : end + 1])
    return schema.model_validate(data)


def _looks_like_schema_format_rejection(body: str) -> bool:
    lower = body.lower()
    if not any(token in lower for token in ("response_format", "json_schema", "json schema", "structured output")):
        return False
    return any(
        token in lower
        for token in (
            "unsupported",
            "not supported",
            "invalid",
            "unknown",
            "unrecognized",
            "does not support",
            "not allowed",
        )
    )


class LLMClient:
    """Thin OpenAI-compatible client for OpenCode Go."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = OPENCODE_GO_BASE_URL,
        user_agent: str = DEFAULT_USER_AGENT,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 120.0,
        max_retries: int = 3,
        backoff_base: float = 0.5,
        sleep_fn: Callable[[float], None] = time.sleep,
        ledger: UsageLedger | None = None,
    ):
        key = (api_key if api_key is not None else os.environ.get("OPENCODE_API_KEY", "")).strip()
        if not key:
            raise MissingAPIKeyError(
                "OPENCODE_API_KEY is not set. Create an OpenCode Console API key for a workspace "
                "with an active Go subscription and add it to .env (see .env.example)."
            )
        self._api_key = key
        self.base_url = base_url.rstrip("/")
        self.user_agent = user_agent
        self.max_retries = max(0, int(max_retries))
        self.backoff_base = max(0.0, float(backoff_base))
        self._sleep = sleep_fn
        self.ledger = ledger or UsageLedger()
        self._client = httpx.Client(
            base_url=self.base_url + "/",
            headers={"User-Agent": user_agent},
            timeout=timeout,
            transport=transport,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _headers(self, session_id: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "x-opencode-session": session_id,
            "User-Agent": self.user_agent,
        }

    def _backoff(self, failures: int, retry_after: str | None = None) -> float:
        if retry_after:
            try:
                return min(max(float(retry_after), 0.0), 30.0)
            except ValueError:
                pass
        return self.backoff_base * (2 ** max(failures - 1, 0))

    def complete_json(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        schema: type[T],
        session_id: str,
        effort: str | None = None,
        temperature: float | None = None,
        seed: int | None = None,
        max_tokens: int | None = None,
    ) -> LLMResult[T]:
        """Request a JSON response validated against a Pydantic model.

        Uses `response_format: json_schema` first; if a translated model rejects it with a
        400-class error, retries in `json_object` mode with the schema embedded in the
        conversation. Transport errors, 429s, 5xx responses and unparseable JSON are retried
        with bounded backoff.
        """
        if not session_id:
            raise LLMConfigurationError("session_id is required (sent as x-opencode-session)")
        caps = MODEL_CAPABILITIES.get(model)
        if caps is not None and temperature is not None and not caps["temperature"]:
            raise LLMConfigurationError(
                f"model {model!r} does not accept a temperature parameter; remove it from the role config"
            )

        schema_dict = schema.model_json_schema()
        schema_name = re.sub(r"[^a-zA-Z0-9_-]", "_", schema.__name__)
        base_messages = [dict(m) for m in messages]

        payload: dict[str, Any] = {"model": model, "messages": base_messages}
        if effort is not None:
            payload["reasoning_effort"] = effort
        if temperature is not None:
            payload["temperature"] = temperature
        if seed is not None:
            payload["seed"] = seed
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        mode = "json_schema"
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": schema_name, "schema": schema_dict},
        }

        transport_failures = 0
        parse_failures = 0
        fallback_used = False
        schema_repair_note = (
            "Return only a single valid JSON object matching this JSON schema, with no markdown "
            f"or commentary: {json.dumps(schema_dict, ensure_ascii=False)}"
        )
        max_steps = max(self.max_retries + 3, 8)

        for _ in range(max_steps):
            try:
                response = self._client.post(
                    "chat/completions", headers=self._headers(session_id), json=payload
                )
            except httpx.HTTPError as exc:
                transport_failures += 1
                if transport_failures <= self.max_retries:
                    self._sleep(self._backoff(transport_failures))
                    continue
                raise LLMApiError(f"OpenCode Go request failed: {exc}") from exc

            if response.status_code == 429 or response.status_code >= 500:
                transport_failures += 1
                if transport_failures <= self.max_retries:
                    self._sleep(
                        self._backoff(transport_failures, response.headers.get("Retry-After"))
                    )
                    continue
                raise LLMApiError(
                    f"OpenCode Go returned HTTP {response.status_code}",
                    status_code=response.status_code,
                    response_body=response.text[:2000],
                )

            if response.status_code >= 400:
                body_text = response.text[:2000]
                if (
                    response.status_code in (400, 422)
                    and mode == "json_schema"
                    and not fallback_used
                    and _looks_like_schema_format_rejection(body_text)
                ):
                    fallback_used = True
                    mode = "json_object"
                    payload["response_format"] = {"type": "json_object"}
                    payload["messages"] = [*base_messages, {"role": "system", "content": schema_repair_note}]
                    continue
                raise LLMApiError(
                    f"OpenCode Go returned HTTP {response.status_code}: {body_text[:500]}",
                    status_code=response.status_code,
                    response_body=body_text,
                )

            try:
                data = response.json()
            except ValueError as exc:
                transport_failures += 1
                if transport_failures <= self.max_retries:
                    self._sleep(self._backoff(transport_failures))
                    continue
                raise LLMApiError("OpenCode Go returned a non-JSON response body") from exc

            if not isinstance(data, dict):
                raise LLMResponseError("OpenCode Go returned an unexpected response shape")

            usage = UsageRecord.from_usage(model, data.get("usage"))
            self.ledger.record(usage)

            try:
                content = _extract_content(data)
                parsed = _parse_json_content(content, schema)
            except (ValidationError, ValueError, LLMResponseError) as exc:
                parse_failures += 1
                if parse_failures <= self.max_retries:
                    try:
                        bad_content = _extract_content(data)
                    except LLMResponseError:
                        bad_content = ""
                    if not payload["messages"] or payload["messages"][-1].get("role") != "system":
                        payload["messages"] = [*base_messages, {"role": "system", "content": schema_repair_note}]
                    payload["messages"] = [
                        *payload["messages"],
                        {"role": "assistant", "content": bad_content},
                        {
                            "role": "user",
                            "content": (
                                "Your previous response was not valid for the required JSON schema. "
                                f"Error: {str(exc)[:600]}. Return only the corrected JSON object."
                            ),
                        },
                    ]
                    mode = "json_object" if mode == "json_object" else mode
                    continue
                raise LLMResponseError(
                    f"could not parse {schema.__name__} from {model} after {parse_failures} attempts: {exc}"
                ) from exc

            return LLMResult(
                parsed=parsed,
                raw_content=content,
                requested_model=model,
                response_model=str(data.get("model", model)),
                usage=usage,
                session_id=session_id,
                response_format_mode=mode,
                raw_response=data,
            )

        raise LLMResponseError(f"{model} did not return a valid {schema.__name__} within the retry budget")


def list_go_models(
    *,
    root: str = OPENCODE_GO_ROOT,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 30.0,
    user_agent: str = DEFAULT_USER_AGENT,
) -> list[dict[str, Any]]:
    """Fetch the public OpenCode Go model catalogue (no API key needed)."""
    url = f"{root.rstrip('/')}/v1/models"
    try:
        with httpx.Client(timeout=timeout, transport=transport, headers={"User-Agent": user_agent}) as client:
            response = client.get(url)
    except httpx.HTTPError as exc:
        raise LLMApiError(f"could not reach OpenCode Go model catalogue: {exc}") from exc
    if response.status_code >= 400:
        raise LLMApiError(
            f"OpenCode Go model catalogue returned HTTP {response.status_code}",
            status_code=response.status_code,
            response_body=response.text[:1000],
        )
    try:
        data = response.json()
    except ValueError as exc:
        raise LLMApiError("OpenCode Go model catalogue returned invalid JSON") from exc
    models = data.get("data") if isinstance(data, dict) else None
    if not isinstance(models, list):
        raise LLMApiError("OpenCode Go model catalogue has an unexpected shape")
    return [m for m in models if isinstance(m, dict)]
