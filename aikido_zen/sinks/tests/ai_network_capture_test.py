import json
from types import SimpleNamespace
from urllib.parse import quote

import httpx
import pytest
import requests
import urllib3

import aikido_zen.helpers.ai_network_capture
import aikido_zen.sinks.httpx
import aikido_zen.sinks.requests
import aikido_zen.sinks.urllib3
import aikido_zen.sinks.botocore
from aikido_zen.test_utils.ai_network_capture import (
    BEDROCK_MODEL,
    INFERENCE_PROFILE_ARN,
    assert_counted_once,
    enable_capture,
    get_ai_stats,
    run_in_protected_app,
    serve_provider,
    stats_row,
)
from aikido_zen.thread.thread_cache import get_cache

HELLO = [{"role": "user", "content": "Hi"}]


@pytest.fixture(scope="module", autouse=True)
def enable_the_flag():
    enable_capture(
        aikido_zen.sinks.httpx,
        aikido_zen.sinks.requests,
        aikido_zen.sinks.urllib3,
    )


@pytest.fixture(scope="module")
def provider():
    with serve_provider() as url:
        yield url


@pytest.fixture(autouse=True)
def setup():
    get_cache().reset()
    yield
    get_cache().reset()


@pytest.mark.parametrize(
    "path, expected",
    [
        ("/openai/v1/chat/completions", ("gpt-4o-mini-2024-07-18", 11, 7)),
        (
            "/openai/deployments/gpt-4o-mini/chat/completions?api-version=2024-10-21",
            ("gpt-4o-mini-2024-07-18", 11, 7),
        ),
        (
            "/v1beta/models/gemini-2.5-flash:generateContent?key=secret",
            ("gemini-2.5-flash-001", 70, 8),
        ),
        ("/v1beta/interactions", ("gemini-3.8-flash", 9, 7)),
    ],
)
def test_ai_path_is_counted_under_the_origin(provider, path, expected):
    requests.post(provider + path, json={})
    assert_counted_once(provider, *expected)


def test_http_clients_count_a_call_on_an_encoded_path_the_same_way(provider):
    path = "/model/" + quote(INFERENCE_PROFILE_ARN, safe="") + "/invoke"
    requests.post(provider + path, json={})
    httpx.post(provider + path, json={})
    urllib3.PoolManager().request("POST", provider + path, body=b"{}")
    assert [(s["provider"], s["model"], s["calls"]) for s in get_ai_stats()] == [
        (provider, "claude-sonnet-4-20250514", 3)
    ]


def test_reported_origin_has_no_user_info(provider):
    url = provider.replace("http://", "http://user:secret@")
    requests.post(url + "/v1/chat/completions?key=secret#top", json={})
    httpx.post(url + "/v1/chat/completions?key=secret", json={})
    urllib3.PoolManager().request(
        "POST", url + "/v1/chat/completions?key=secret", body=b"{}"
    )
    assert [(s["provider"], s["calls"]) for s in get_ai_stats()] == [(provider, 3)]


@pytest.mark.parametrize(
    "method, path", [("GET", "/v1/responses"), ("POST", "/v1/plain")]
)
def test_other_requests_are_not_counted(provider, method, path):
    requests.request(method, provider + path, json={})
    httpx.request(method, provider + path, json={})
    urllib3.PoolManager().request(method, provider + path, body=b"{}")
    assert get_ai_stats() == []


def test_error_responses_are_not_counted(provider):
    url = provider + "/v1/chat/completions?status=503"
    assert requests.post(url, json={}).status_code == 503
    assert httpx.post(url, json={}).status_code == 503
    assert urllib3.PoolManager().request("POST", url, body=b"{}").status == 503
    response = requests.post(provider + "/v1/chat/completions", json={"bad_key": 1})
    assert response.status_code == 401
    assert get_ai_stats() == []


def test_invalid_json_is_swallowed(provider):
    url = provider + "/v1/chat/completions?not-json"
    assert requests.post(url, json={}).content == b"not json {"
    assert httpx.post(url, json={}).content == b"not json {"
    assert urllib3.PoolManager().request("POST", url, body=b"{}").data == (
        b"not json {"
    )
    assert get_ai_stats() == []


def test_body_is_only_parsed_after_method_and_path_match(provider, monkeypatch):
    parsed = []
    monkeypatch.setattr(
        aikido_zen.helpers.ai_network_capture,
        "json",
        SimpleNamespace(loads=lambda body: parsed.append(body)),
    )
    for method, path in (("POST", "/v1/plain"), ("GET", "/v1/chat/completions")):
        requests.request(method, provider + path, json={})
        httpx.request(method, provider + path, json={})
        urllib3.PoolManager().request(method, provider + path, body=b"{}")
    assert parsed == []
    httpx.post(provider + "/v1/chat/completions", json={})
    assert len(parsed) == 1


@pytest.mark.parametrize("pad, counted", [(2_000_000, 1), (2_100_000, 0)])
def test_only_a_response_up_to_the_size_limit_is_counted(provider, pad, counted):
    response = requests.post(provider + f"/v1/chat/completions?pad={pad}", json={})
    assert response.json()["model"] == "gpt-4o-mini-2024-07-18"
    assert sum(s["calls"] for s in get_ai_stats()) == counted


MISTRAL = 'client = mistralai.Mistral(api_key="test", server_url=url + "/mistral")\n'
SDK_CALLS = {
    "openai": 'client = openai.OpenAI(api_key="test", base_url=url + "/v1", max_retries=0)\n'
    'client.chat.completions.create(model="gpt-4o-mini", messages=HELLO)',
    "anthropic": 'client = anthropic.Anthropic(api_key="test", base_url=url, max_retries=0)\n'
    'client.messages.create(model="claude-sonnet-4", max_tokens=5, messages=HELLO)',
    "mistralai": MISTRAL
    + 'client.chat.complete(model="mistral-small-latest", messages=HELLO)',
    "mistralai.agents": MISTRAL
    + 'client.agents.complete(agent_id="agent", messages=HELLO)',
    "mistralai.fim": MISTRAL
    + 'client.fim.complete(model="codestral-latest", prompt="def f():")',
}


@pytest.mark.parametrize(
    "call, model, input_tokens, output_tokens",
    [
        ("openai", "gpt-4o-mini-2024-07-18", 11, 7),
        ("anthropic", "claude-sonnet-4-20250514", 21, 12),
        ("mistralai", "mistral-small-latest", 11, 7),
        ("mistralai.agents", "mistral-small-latest", 11, 7),
        ("mistralai.fim", "mistral-small-latest", 11, 7),
    ],
)
@pytest.mark.parametrize("flag", [None, "true"])
def test_an_sdk_call_is_counted_once(
    provider, flag, call, model, input_tokens, output_tokens
):
    sdk = call.split(".")[0]
    pytest.importorskip(sdk)
    script = f"""
import json, sys
import {sdk}
from aikido_zen.thread.thread_cache import get_cache

url = sys.argv[1]
HELLO = {HELLO!r}
{SDK_CALLS[call]}
print(json.dumps(get_cache().ai_stats.get_stats()))
"""
    reported_by = provider if flag else sdk
    assert run_in_protected_app(script, flag, provider) == [
        stats_row(reported_by, model, input_tokens, output_tokens)
    ]


@pytest.fixture
def bedrock(provider):
    boto3 = pytest.importorskip("boto3")
    return boto3.client(
        "bedrock-runtime",
        region_name="us-east-1",
        endpoint_url=provider,
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )


def test_boto3_bedrock_call_is_counted_by_the_botocore_sink_only(bedrock):
    response = bedrock.invoke_model(
        modelId=BEDROCK_MODEL,
        body=json.dumps({"messages": HELLO}),
    )
    assert json.loads(response["body"].read())["model"] == "claude-sonnet-4-20250514"
    assert get_ai_stats() == [stats_row("bedrock", BEDROCK_MODEL, 0, 0)]


def test_boto3_converse_reports_cached_tokens(bedrock):
    bedrock.converse(
        modelId=BEDROCK_MODEL, messages=[{"role": "user", "content": [{"text": "Hi"}]}]
    )
    assert [row["tokens"] for row in get_ai_stats()] == [
        {
            "input": 1548,
            "output": 40,
            "total": 1588,
            "cacheRead": 1024,
            "cacheWrite": 512,
        }
    ]


@pytest.mark.parametrize("flag, patched", [(None, False), ("true", True)])
def test_http_clients_are_only_patched_and_counted_with_the_flag(
    provider, flag, patched
):
    script = """
import json, sys
import httpx, requests, urllib3.connectionpool
from aikido_zen.thread.thread_cache import get_cache

url = sys.argv[1]
methods = [
    httpx.Client.send,
    httpx.AsyncClient.send,
    requests.Session.send,
    urllib3.connectionpool.HTTPConnectionPool.urlopen,
]
bodies = [
    requests.post(url, json={}).content,
    httpx.post(url, json={}).content,
    urllib3.PoolManager().request("POST", url, body=b"{}").data,
]
print(json.dumps({
    "wrapped": [hasattr(method, "__wrapped__") for method in methods],
    "models": [json.loads(body)["model"] for body in bodies],
    "calls": [stats["calls"] for stats in get_cache().ai_stats.get_stats()],
}))
"""
    output = run_in_protected_app(script, flag, provider + "/v1/chat/completions")
    assert output == {
        "wrapped": [patched] * 4,
        "models": ["gpt-4o-mini-2024-07-18"] * 3,
        "calls": [3] if patched else [],
    }
