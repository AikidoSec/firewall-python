from unittest.mock import patch

import pytest

from aikido_zen.context import Context, current_context
from aikido_zen.thread.thread_cache import get_cache
from .asgi import AikidoASGIMiddleware


async def call_middleware(result):
    sent = []

    async def app(scope, receive, send):
        raise AssertionError("app should not be called")

    async def send(message):
        sent.append(message)

    with patch("aikido_zen.middleware.asgi.should_block_request", return_value=result):
        await AikidoASGIMiddleware(app)({"type": "http"}, None, send)
    return sent


@pytest.mark.asyncio
async def test_rate_limited_response_has_retry_after():
    sent = await call_middleware(
        {
            "block": True,
            "type": "ratelimited",
            "trigger": "user",
            "ip": "1.1.1.1",
            "retry_after_seconds": 7,
        }
    )
    assert sent[0]["status"] == 429
    assert sent[0]["headers"] == [
        (b"content-type", b"text/plain"),
        (b"retry-after", b"7"),
    ]
    assert sent[1]["body"] == b"You are rate limited by Zen."


@pytest.mark.asyncio
async def test_rate_limited_response_without_retry_after_seconds():
    sent = await call_middleware(
        {
            "block": True,
            "type": "ratelimited",
            "trigger": "user",
            "ip": "1.1.1.1",
            "retry_after_seconds": None,
        }
    )
    assert sent[0]["status"] == 429
    assert sent[0]["headers"] == [(b"content-type", b"text/plain")]


@pytest.mark.asyncio
async def test_blocked_user_response_has_no_retry_after():
    sent = await call_middleware({"block": True, "type": "blocked", "trigger": "user"})
    assert sent[0]["status"] == 403
    assert sent[0]["headers"] == [(b"content-type", b"text/plain")]


@pytest.mark.asyncio
async def test_checks_the_ip_an_earlier_middleware_set_in_a_copied_scope():
    scope = {
        "type": "http",
        "method": "GET",
        "headers": [],
        "query_string": b"",
        "client": ("1.1.1.1", 0),
        "server": ("localhost", 80),
        "scheme": "http",
        "path": "/",
    }
    context = Context(req=scope, source="starlette")
    context.user = {"id": "123"}
    context.set_as_current_context()
    get_cache().config.blocked_uids = ["123"]
    get_cache().config.set_bypassed_ips(["9.9.9.9"])
    sent = []

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200})

    async def send(message):
        sent.append(message)

    async def earlier_middleware(scope, receive, send):
        await AikidoASGIMiddleware(app)(
            {**scope, "client": ("9.9.9.9", 0)}, receive, send
        )

    try:
        await earlier_middleware(scope, None, send)
    finally:
        current_context.set(None)
        get_cache().reset()
    assert sent[0]["status"] == 200
