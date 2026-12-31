from __future__ import annotations

import json

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from newsweave.config import MODEL_CAPABILITIES  # noqa: F401  (documents coupling)
from newsweave.llm import (
    LLMApiError,
    LLMBudgetExceeded,
    LLMClient,
    LLMConfigurationError,
    LLMResponseError,
    MissingAPIKeyError,
    UsageLedger,
    list_go_models,
    make_session_id,
)


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str
    score: int


def chat_response(content: str = '{"answer": "ok", "score": 5}', *, list_cost: float = 0.0012) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-test",
            "model": "deepseek-v4.1-flash-1214",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": 120,
                "completion_tokens": 30,
                "total_tokens": 150,
                "cost": 0.0,
                "opencode": {
                    "list_cost": list_cost,
                    "allowance": list_cost,
                    "billing_source": "go",
                },
            },
        },
    )


def test_complete_json_sends_go_headers_and_parses_usage(monkeypatch):
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return chat_response()

    client = LLMClient(
        api_key="oc_sk_test_key",
        transport=httpx.MockTransport(handler),
        sleep_fn=lambda _: None,
        backoff_base=0,
    )
    result = client.complete_json(
        model="deepseek-v4.1-flash",
        messages=[
            {"role": "system", "content": "Answer with JSON."},
            {"role": "user", "content": "ping"},
        ],
        schema=Answer,
        session_id="ses_unit_test",
        effort="low",
        temperature=0.2,
    )

    assert result.parsed == Answer(answer="ok", score=5)
    assert result.response_model == "deepseek-v4.1-flash-1214"
    assert result.response_format_mode == "json_schema"
    assert result.session_id == "ses_unit_test"

    req = captured[0]
    assert str(req.url) == "https://opencode.ai/inference/go/openai/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer oc_sk_test_key"
    assert req.headers["x-opencode-session"] == "ses_unit_test"
    assert req.headers["user-agent"].startswith("newsweave/")
    body = json.loads(req.content)
    assert body["model"] == "deepseek-v4.1-flash"
    assert body["reasoning_effort"] == "low"
    assert body["temperature"] == 0.2
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["name"] == "Answer"

    usage = result.usage
    assert usage.prompt_tokens == 120
    assert usage.completion_tokens == 30
    assert usage.total_tokens == 150
    assert usage.cost == 0.0
    assert usage.list_cost == pytest.approx(0.0012)
    assert usage.allowance == pytest.approx(0.0012)
    assert usage.billing_source == "go"
    assert client.ledger.call_count == 1
    assert client.ledger.total_list_cost == pytest.approx(0.0012)
    assert client.ledger.summary()["calls"] == 1
    client.close()


def test_falls_back_to_json_object_when_response_format_rejected():
    requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
        if body["response_format"]["type"] == "json_schema":
            return httpx.Response(
                400,
                json={"error": {"message": "response_format json_schema is not supported for this model"}},
            )
        return chat_response()

    client = LLMClient(
        api_key="k",
        transport=httpx.MockTransport(handler),
        sleep_fn=lambda _: None,
        backoff_base=0,
    )
    result = client.complete_json(
        model="claude-haiku-5-5",
        messages=[{"role": "user", "content": "Say ok"}],
        schema=Answer,
        session_id="ses_fallback",
        effort="low",
    )
    assert result.response_format_mode == "json_object"
    assert len(requests) == 2
    assert requests[1]["response_format"] == {"type": "json_object"}
    assert any("JSON schema" in m["content"] for m in requests[1]["messages"] if m["role"] == "system")
    assert result.parsed.answer == "ok"


def test_retries_on_429_and_500_then_succeeds():
    sleeps: list[float] = []
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={"error": "slow down"})
        if calls["n"] == 2:
            return httpx.Response(502, text="bad gateway")
        return chat_response()

    client = LLMClient(
        api_key="k",
        transport=httpx.MockTransport(handler),
        sleep_fn=sleeps.append,
        backoff_base=0.5,
        max_retries=3,
    )
    result = client.complete_json(
        model="deepseek-v4.1-flash",
        messages=[{"role": "user", "content": "hi"}],
        schema=Answer,
        session_id="ses_retry",
    )
    assert result.parsed.answer == "ok"
    assert calls["n"] == 3
    assert sleeps == [0.0, 1.0]
    assert client.ledger.call_count == 1


def test_retry_exhaustion_raises_api_error():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503, text="unavailable")

    client = LLMClient(
        api_key="k",
        transport=httpx.MockTransport(handler),
        sleep_fn=lambda _: None,
        backoff_base=0,
        max_retries=1,
    )
    with pytest.raises(LLMApiError) as exc_info:
        client.complete_json(
            model="deepseek-v4.1-flash",
            messages=[{"role": "user", "content": "hi"}],
            schema=Answer,
            session_id="ses_retry_fail",
        )
    assert exc_info.value.status_code == 503
    assert calls["n"] == 2  # one initial call + one retry
    assert client.ledger.call_count == 0


def test_non_retryable_401_raises_without_retry():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(401, json={"error": {"message": "invalid api key"}})

    client = LLMClient(
        api_key="bad",
        transport=httpx.MockTransport(handler),
        sleep_fn=lambda _: None,
        backoff_base=0,
        max_retries=3,
    )
    with pytest.raises(LLMApiError) as exc_info:
        client.complete_json(
            model="deepseek-v4.1-flash",
            messages=[{"role": "user", "content": "hi"}],
            schema=Answer,
            session_id="ses_401",
        )
    assert exc_info.value.status_code == 401
    assert calls["n"] == 1


def test_parse_failure_repairs_with_feedback():
    requests: list[dict] = []
    responses = ["not json at all", '```json\n{"answer": "fixed", "score": 7}\n```']

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return chat_response(responses[len(requests) - 1])

    client = LLMClient(
        api_key="k",
        transport=httpx.MockTransport(handler),
        sleep_fn=lambda _: None,
        backoff_base=0,
    )
    result = client.complete_json(
        model="deepseek-v4.1-flash",
        messages=[{"role": "user", "content": "Return JSON"}],
        schema=Answer,
        session_id="ses_repair",
    )
    assert result.parsed == Answer(answer="fixed", score=7)
    assert len(requests) == 2
    second_messages = requests[1]["messages"]
    assert any(m["role"] == "assistant" and m["content"] == "not json at all" for m in second_messages)
    assert any("not valid for the required JSON schema" in m["content"] for m in second_messages if m["role"] == "user")
    assert client.ledger.call_count == 2  # both responses reported usage


def test_unparseable_after_retries_raises_response_error():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return chat_response("{broken")

    client = LLMClient(
        api_key="k",
        transport=httpx.MockTransport(handler),
        sleep_fn=lambda _: None,
        backoff_base=0,
        max_retries=1,
    )
    with pytest.raises(LLMResponseError):
        client.complete_json(
            model="deepseek-v4.1-flash",
            messages=[{"role": "user", "content": "Return JSON"}],
            schema=Answer,
            session_id="ses_bad",
        )
    assert calls["n"] == 2


def test_missing_api_key_raises(monkeypatch):
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    with pytest.raises(MissingAPIKeyError):
        LLMClient(api_key="")


def test_temperature_rejected_for_claude_haiku():
    called = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        called["n"] += 1
        return chat_response()

    client = LLMClient(api_key="k", transport=httpx.MockTransport(handler), sleep_fn=lambda _: None)
    with pytest.raises(LLMConfigurationError):
        client.complete_json(
            model="claude-haiku-5-5",
            messages=[{"role": "user", "content": "hi"}],
            schema=Answer,
            session_id="ses_temp",
            temperature=0.1,
        )
    assert called["n"] == 0


def test_budget_cap_is_fail_closed_but_usage_recorded():
    ledger = UsageLedger(max_list_price_usd=0.0005)
    client = LLMClient(
        api_key="k",
        transport=httpx.MockTransport(lambda request: chat_response(list_cost=0.0012)),
        sleep_fn=lambda _: None,
        ledger=ledger,
    )
    with pytest.raises(LLMBudgetExceeded):
        client.complete_json(
            model="deepseek-v4.1-flash",
            messages=[{"role": "user", "content": "hi"}],
            schema=Answer,
            session_id="ses_budget",
        )
    assert ledger.call_count == 1
    assert ledger.total_list_cost == pytest.approx(0.0012)


def test_list_go_models_public_endpoint():
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(
            200,
            json={"object": "list", "data": [{"id": "deepseek-v4.1-flash"}, {"id": "claude-haiku-5-5"}]},
        )

    models = list_go_models(root="https://example.test/go", transport=httpx.MockTransport(handler))
    assert [m["id"] for m in models] == ["deepseek-v4.1-flash", "claude-haiku-5-5"]
    assert requested == ["https://example.test/go/v1/models"]


def test_session_id_format():
    sid = make_session_id("Smoke Creator / test")
    assert sid.startswith("ses_smoke-creator-test_")
    assert make_session_id() != make_session_id()
