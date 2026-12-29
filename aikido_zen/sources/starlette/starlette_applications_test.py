from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from aikido_zen.context import current_context
from aikido_zen.sources.functions.request_handler import request_handler
from aikido_zen.thread.thread_cache import get_cache
from . import starlette_applications, starlette_routing


@pytest.fixture(autouse=True)
def calls(monkeypatch):
    current_context.set(None)
    recorded = []
    monkeypatch.setattr(
        starlette_applications,
        "request_handler",
        lambda **kwargs: recorded.append(kwargs),
    )
    yield recorded
    current_context.set(None)


def make_scope(**extra):
    return {
        "type": "http",
        "method": "GET",
        "headers": [],
        "query_string": b"",
        "client": ("1.1.1.1", 0),
        "server": ("localhost", 80),
        "scheme": "http",
        "path": "/",
        **extra,
    }


def respond(status):
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": status, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    return app


async def call(app, scope, by_position=3):
    sent = []

    async def send(message):
        sent.append(message["type"])

    arguments = [("scope", scope), ("receive", None), ("send", send)]
    args = tuple(value for _, value in arguments[:by_position])
    kwargs = dict(arguments[by_position:])
    await starlette_applications._call(app, None, args, kwargs)
    return sent


@pytest.mark.asyncio
@pytest.mark.parametrize("by_position", [0, 2, 3])
async def test_the_status_of_a_response_is_reported(calls, by_position):
    sent = await call(respond(404), make_scope(), by_position)

    assert sent == ["http.response.start", "http.response.body"]
    assert calls == [
        {"stage": "pre_response"},
        {"stage": "post_response", "status_code": 404, "discover_route": False},
    ]


@pytest.mark.asyncio
async def test_a_mounted_app_keeps_the_request_of_the_app_around_it(calls):
    inner = respond(200)
    contexts = []

    async def outer(scope, receive, send):
        contexts.append(current_context.get())
        await starlette_applications._call(inner, None, (scope, receive, send), {})
        contexts.append(current_context.get())

    await call(outer, make_scope())

    assert contexts[0] is contexts[1]
    assert calls == [
        {"stage": "pre_response"},
        {"stage": "post_response", "status_code": 200, "discover_route": False},
    ]


@pytest.mark.asyncio
async def test_a_request_inside_a_request_does_not_replace_its_context(calls):
    contexts = []

    async def app(scope, receive, send):
        contexts.append(current_context.get())
        await call(respond(200), make_scope(path="/inside"))
        contexts.append(current_context.get())
        await respond(200)(scope, receive, send)

    await call(app, make_scope())

    assert contexts[0] is contexts[1]
    assert current_context.get() is None


@pytest.mark.asyncio
async def test_a_response_that_a_mounted_app_reported_is_not_reported_again(calls):
    async def mounted_app(scope, receive, send):
        request_handler(stage="post_response", status_code=404)
        await respond(404)(scope, receive, send)

    await call(mounted_app, make_scope())

    assert calls == [{"stage": "pre_response"}]


@pytest.mark.asyncio
async def test_a_blocked_request_is_answered_without_the_app_and_not_reported(
    calls, monkeypatch
):
    def block_the_request(**kwargs):
        calls.append(kwargs)
        if kwargs["stage"] == "pre_response":
            return "blocked", 403
        return None

    monkeypatch.setattr(starlette_applications, "request_handler", block_the_request)
    app = AsyncMock()

    sent = await call(app, make_scope(path="/no-route-here"))

    app.assert_not_awaited()
    assert sent == ["http.response.start", "http.response.body"]
    assert calls == [{"stage": "pre_response"}]


@pytest.mark.asyncio
async def test_a_zen_block_behind_a_scope_copy_is_not_reported(calls):
    async def blocked_route(scope, receive, send):
        starlette_applications.get_request_state(scope)["skip_post_response"] = True
        await respond(403)(scope, receive, send)

    async def copying_middleware(scope, receive, send):
        await blocked_route(dict(scope), receive, send)

    await call(copying_middleware, make_scope())

    assert calls == [{"stage": "pre_response"}]


@pytest.mark.asyncio
async def test_an_app_response_behind_a_scope_copy_is_reported(calls):
    async def copying_middleware(scope, receive, send):
        await respond(403)(dict(scope), receive, send)

    await call(copying_middleware, make_scope())

    assert calls == [
        {"stage": "pre_response"},
        {"stage": "post_response", "status_code": 403, "discover_route": False},
    ]


@pytest.mark.asyncio
async def test_only_a_response_from_a_route_is_used_for_route_discovery(
    calls, monkeypatch
):
    monkeypatch.setattr(starlette_routing, "extract_data_from_request", AsyncMock())
    endpoint = starlette_routing.aik_route_func_wrapper(AsyncMock())

    async def route(scope, receive, send):
        await endpoint(SimpleNamespace(scope=scope))
        await respond(200)(scope, receive, send)

    async def copying_middleware(scope, receive, send):
        await route(dict(scope), receive, send)

    await call(copying_middleware, make_scope())
    await call(respond(307), make_scope())

    assert calls == [
        {"stage": "pre_response"},
        {"stage": "post_response", "status_code": 200, "discover_route": True},
        {"stage": "pre_response"},
        {"stage": "post_response", "status_code": 307, "discover_route": False},
    ]


@pytest.mark.asyncio
async def test_only_a_request_that_is_not_blocked_is_counted(monkeypatch):
    monkeypatch.setattr(starlette_applications, "request_handler", request_handler)
    get_cache().reset()

    async def get_status():
        send = AsyncMock()
        arguments = (make_scope(), None, send)
        await starlette_applications._call(respond(200), None, arguments, {})
        return send.await_args_list[0].args[0]["status"]

    assert await get_status() == 200
    assert get_cache().stats.total_hits == 1

    get_cache().apply_firewall_lists(
        {"blockedIPAddresses": [{"description": "test", "ips": ["1.1.1.1"]}]}
    )
    assert await get_status() == 403
    assert get_cache().stats.total_hits == 1
    get_cache().reset()
