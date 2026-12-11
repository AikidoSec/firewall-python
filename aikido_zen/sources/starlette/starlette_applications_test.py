import pytest

from aikido_zen.context import current_context
from . import starlette_applications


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
async def test_the_status_of_a_response_is_reported(calls):
    sent = await call(respond(404), make_scope())

    assert sent == ["http.response.start", "http.response.body"]
    assert calls == [
        {"stage": "init"},
        {"stage": "post_response", "status_code": 404},
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("by_position", [0, 2])
async def test_send_passed_by_name_is_wrapped_too(calls, by_position):
    sent = await call(respond(404), make_scope(), by_position)

    assert sent == ["http.response.start", "http.response.body"]
    assert calls == [
        {"stage": "init"},
        {"stage": "post_response", "status_code": 404},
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
        {"stage": "init"},
        {"stage": "post_response", "status_code": 200},
    ]


@pytest.mark.asyncio
async def test_a_zen_block_behind_a_scope_copy_is_not_reported(calls):
    async def blocked_route(scope, receive, send):
        starlette_applications.skip_post_response(scope)
        await respond(403)(scope, receive, send)

    async def copying_middleware(scope, receive, send):
        await blocked_route(dict(scope), receive, send)

    await call(copying_middleware, make_scope())

    assert calls == [{"stage": "init"}]


@pytest.mark.asyncio
async def test_an_app_response_behind_a_scope_copy_is_reported(calls):
    async def copying_middleware(scope, receive, send):
        await respond(403)(dict(scope), receive, send)

    await call(copying_middleware, make_scope())

    assert calls == [
        {"stage": "init"},
        {"stage": "post_response", "status_code": 403},
    ]
