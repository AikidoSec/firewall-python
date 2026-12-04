import asyncio
import gc
import json
import logging
import sqlite3
from weakref import ref
from wsgiref.util import FileWrapper, setup_testing_defaults
from importlib import import_module
from unittest.mock import MagicMock, patch

import pytest

pytest.importorskip(
    "django.http", reason="Django 4.0 imports cgi, which Python 3.13 removed"
)

import django
from asgiref.testing import ApplicationCommunicator
from django.conf import settings
from django.core.handlers.asgi import ASGIHandler
from django.core.handlers.wsgi import WSGIHandler
from django.http import FileResponse, HttpResponse, JsonResponse, StreamingHttpResponse
from django.test import AsyncClient, Client, override_settings
from django.urls import path

import aikido_zen.sinks.sqlite3
from aikido_zen.context import Context, current_context, get_current_context
from aikido_zen.context.users import set_user
from aikido_zen.errors import AikidoSQLInjection
from aikido_zen.thread.thread_cache import get_cache

if not settings.configured:
    settings.configure(ALLOWED_HOSTS=["testserver"], SECRET_KEY="test")
    django.setup()

run_init_stage_module = import_module("aikido_zen.sources.django.run_init_stage")


def current_route():
    context = get_current_context()
    return context.route if context else None


def serve(path, file_wrapper=None, query=""):
    environ = {"PATH_INFO": path, "QUERY_STRING": query}
    if file_wrapper:
        environ["wsgi.file_wrapper"] = file_wrapper
    setup_testing_defaults(environ)
    return WSGIHandler()(environ, lambda status, headers: None)


def scope_for(path):
    return {
        "type": "http",
        "method": "GET",
        "path": path,
        "root_path": "",
        "query_string": b"",
        "headers": [],
        "client": ("1.1.1.1", 1),
        "server": ("testserver", 80),
        "scheme": "http",
        "http_version": "1.1",
    }


async def run_inner_asgi_request(path):
    messages = [{"type": "http.request", "body": b"", "more_body": False}]

    async def receive():
        if messages:
            return messages.pop()
        await asyncio.Event().wait()

    async def send(message):
        pass

    await ASGIHandler()(scope_for(path), receive, send)


class SqlBeforeRewriteMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        sqlite3.connect(":memory:").cursor().execute("SELECT 1")
        return self.get_response(request)


META_REWRITES = {
    "HTTP_X_REAL_IP": "REMOTE_ADDR",
    "HTTP_X_REWRITE_QUERY": "QUERY_STRING",
    "HTTP_X_REWRITE_COOKIE": "HTTP_COOKIE",
    "HTTP_X_REWRITE_USER_AGENT": "HTTP_USER_AGENT",
}


class RewriteMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        for header, key in META_REWRITES.items():
            if header in request.META:
                request.META[key] = request.META[header]
        client = request.META.get("HTTP_X_SCOPE_CLIENT")
        if client:
            request.scope["client"] = (client, 0)
        forwarded_for = request.META.get("HTTP_X_SCOPE_FORWARDED_FOR")
        if forwarded_for:
            request.scope["headers"].append(
                (b"x-forwarded-for", forwarded_for.encode())
            )
        path = request.META.get("HTTP_X_REWRITE_PATH")
        if path:
            request.META["PATH_INFO"] = request.path_info = path
        return self.get_response(request)


class SetUserMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user_id = request.GET.get("user")
        if user_id:
            set_user({"id": user_id, "name": f"User {user_id}"})
        return self.get_response(request)


def ok(request):
    return HttpResponse("ok")


def raises_view(request):
    raise RuntimeError("the view failed")


stream_cleanups = []
stream_contexts = []


def stream_view(request):
    stream_contexts.append(ref(get_current_context()))

    def body():
        try:
            for _ in range(2):
                yield current_route().encode()
        finally:
            stream_cleanups.append(current_route())

    return StreamingHttpResponse(body())


def nested_view(request):
    inner = serve("/free")
    after_inner_returned = current_route()
    inner.close()
    return JsonResponse(
        {
            "after_inner_returned": after_inner_returned,
            "after_inner_closed": current_route(),
        }
    )


def view_using_the_test_client(request):
    Client().get("/free")
    return JsonResponse(
        {"after_inner_returned": current_route(), "after_inner_closed": current_route()}
    )


opened_files = []


def real_file_view(request):
    opened_files.append(open(__file__, "rb"))
    return FileResponse(opened_files[-1])


closed_with = []


class ClosableChunks:
    def __iter__(self):
        return iter([b"a", b"b"])

    def close(self):
        closed_with.append(current_route())


class AsyncClosableChunks:
    async def _chunks(self):
        yield b"a"
        yield b"b"

    def __aiter__(self):
        return self._chunks()

    def close(self):
        closed_with.append(current_route())


def closable_stream_view(request):
    return StreamingHttpResponse(ClosableChunks())


async def async_closable_stream_view(request):
    return StreamingHttpResponse(AsyncClosableChunks())


async def ok_async(request):
    return HttpResponse("ok")


async def nested_async_view(request):
    await run_inner_asgi_request("/free-async")
    return JsonResponse({"after_inner_request": current_route()})


def sql_view(request):
    sqlite3.connect(":memory:").cursor().execute("SELECT '" + request.GET["q"] + "'")


def request_view(request):
    context = get_current_context()
    return JsonResponse(
        {
            "app_cookie": request.COOKIES.get("lang"),
            "zen_user_agent": context.get_user_agent(),
        }
    )


def current_context_view(request):
    context = get_current_context()
    if context is None:
        return JsonResponse({})
    user = context.user["id"] if context.user else None
    return JsonResponse(
        {"user": user, "ip": context.remote_address, "body": context.body}
    )


urlpatterns = [
    path("free", ok),
    path("raises", raises_view),
    path("stream", stream_view),
    path("nested", nested_view),
    path("nested-test-client", view_using_the_test_client),
    path("real-file", real_file_view),
    path("closable-stream", closable_stream_view),
    path("async-closable-stream", async_closable_stream_view),
    path("free-async", ok_async),
    path("nested-async", nested_async_view),
    path("limited", ok),
    path("context", current_context_view),
    path("sql", sql_view),
    path("request", request_view),
]


@pytest.fixture(autouse=True)
def run_around_tests():
    current_context.set(None)
    get_cache().reset()
    with override_settings(
        ROOT_URLCONF=__name__,
        MIDDLEWARE=[
            f"{__name__}.RewriteMiddleware",
            f"{__name__}.SetUserMiddleware",
            "aikido_zen.middleware.AikidoDjangoMiddleware",
        ],
    ):
        yield
    current_context.set(None)
    get_cache().reset()


@pytest.mark.parametrize(
    "path, status",
    [("/free", 200), ("/does-not-exist", 404), ("/raises", 500)],
    ids=["served", "not_found", "view_raises"],
)
def test_request_context_ends_when_get_response_returns(path, status):
    response = serve(path)
    assert response.status_code == status
    assert get_current_context() is None


def test_streamed_body_gets_the_request_context_for_each_chunk():
    response = serve("/stream")
    assert b"".join(response) == b"/stream/stream"
    assert get_current_context() is None


def test_stream_closed_early_runs_its_cleanup_and_releases_the_context(caplog):
    caplog.set_level(logging.WARNING, logger="Zen")
    stream_cleanups.clear()
    stream_contexts.clear()
    response = serve("/stream")
    assert next(iter(response)) == b"/stream"
    response.close()
    assert stream_cleanups == ["/stream"]
    assert get_current_context() is None
    gc.collect()
    assert stream_contexts[0]() is None


def test_stream_read_to_the_end_is_closed_with_the_request_context():
    closed_with.clear()
    response = serve("/closable-stream")
    assert b"".join(response) == b"ab"
    response.close()
    assert closed_with == ["/closable-stream"]
    assert get_current_context() is None


@pytest.mark.asyncio
@pytest.mark.skipif(django.VERSION < (4, 2), reason="Async streaming needs Django 4.2")
async def test_async_stream_read_to_the_end_is_closed_with_the_request_context():
    closed_with.clear()
    communicator = ApplicationCommunicator(
        ASGIHandler(), scope_for("/async-closable-stream")
    )
    await communicator.send_input(
        {"type": "http.request", "body": b"", "more_body": False}
    )
    await communicator.receive_output(5)
    body = b""
    while True:
        message = await communicator.receive_output(5)
        body += message.get("body", b"")
        if not message.get("more_body"):
            break
    await communicator.wait()
    assert body == b"ab"
    assert closed_with == ["/async-closable-stream"]


@pytest.mark.parametrize("path", ["/nested", "/nested-test-client"])
def test_nested_request_gives_the_outer_view_its_context_back(path):
    body = json.loads(b"".join(serve(path)))
    assert body == {"after_inner_returned": path, "after_inner_closed": path}


@pytest.mark.asyncio
async def test_nested_asgi_request_gives_the_outer_view_its_context_back():
    communicator = ApplicationCommunicator(ASGIHandler(), scope_for("/nested-async"))
    await communicator.send_input(
        {"type": "http.request", "body": b"", "more_body": False}
    )
    await communicator.receive_output(5)
    body = await communicator.receive_output(5)
    assert json.loads(body["body"]) == {"after_inner_request": "/nested-async"}


def test_real_file_reaches_the_servers_file_wrapper_unchanged():
    response = serve("/real-file", file_wrapper=FileWrapper)
    assert type(response) is FileWrapper
    assert response.filelike is opened_files[-1]
    with open(__file__, "rb") as file:
        assert b"".join(response) == file.read()
    response.close()


def send_message(message):
    if message.identifier != "SHOULD_RATELIMIT":
        return {"success": False}
    route = message.request["route_metadata"]["route"]
    return {"success": True, "data": {"block": route == "/limited", "trigger": "ip"}}


def rate_limit_limited_route():
    get_cache().config.set_endpoints(
        [
            {
                "method": "GET",
                "route": "/limited",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 1,
                    "windowSizeInMS": 1000,
                },
            }
        ]
    )
    ipc = MagicMock()
    ipc.send_message.side_effect = send_message
    return patch("aikido_zen.background_process.ipc.IPCClient.get", return_value=ipc)


def test_rate_limit_applies_to_the_current_request():
    client = Client()
    with rate_limit_limited_route():
        assert client.get("/limited").status_code == 429
        assert client.get("/free").status_code == 200


def test_rate_limit_checks_the_path_and_ip_set_by_a_middleware():
    with rate_limit_limited_route():
        response = Client().get(
            "/free", HTTP_X_REWRITE_PATH="/limited", HTTP_X_REAL_IP="9.9.9.9"
        )
    assert response.status_code == 429
    assert response.content == b"You are rate limited by Zen. (Your IP: 9.9.9.9)"


def test_user_set_in_middleware_reaches_the_view():
    client = Client()
    assert client.get("/context", {"user": "1"}).json()["user"] == "1"
    assert client.get("/context", {"user": "2"}).json()["user"] == "2"


def test_blocked_user_does_not_carry_over_to_the_next_request():
    get_cache().config.blocked_uids = ["2"]
    client = Client()
    assert client.get("/free", {"user": "2"}).status_code == 403
    assert client.get("/free").status_code == 200


def test_blocked_user_gets_403_through_the_wsgi_handler():
    get_cache().config.blocked_uids = ["2"]
    assert serve("/free", query="user=2").status_code == 403
    assert serve("/free").status_code == 200


def test_body_is_added_to_the_context_the_middleware_used():
    response = Client().post(
        "/context?user=1", data={"name": "alice"}, content_type="application/json"
    )
    assert response.json() == {
        "user": "1",
        "ip": "127.0.0.1",
        "body": {"name": "alice"},
    }


def test_ip_set_by_a_middleware_reaches_the_view():
    response = Client().get("/context", {"user": "1"}, HTTP_X_REAL_IP="9.9.9.9")
    assert response.json() == {"user": "1", "ip": "9.9.9.9", "body": None}


def test_route_allowlist_checks_the_ip_set_by_a_middleware():
    get_cache().config.set_endpoints(
        [
            {
                "method": "GET",
                "route": "/free",
                "forceProtectionOff": False,
                "allowedIPAddresses": ["10.1.1.1"],
                "rateLimiting": {"enabled": False},
            }
        ]
    )
    client = Client()
    assert client.get("/free", HTTP_X_REAL_IP="10.1.1.1").status_code == 200
    assert client.get("/free", HTTP_X_REAL_IP="9.9.9.9").status_code == 403


def test_cookie_changed_by_a_middleware_reaches_the_view():
    client = Client()
    client.cookies["lang"] = "en"
    response = client.get("/request", HTTP_X_REWRITE_COOKIE="lang=fr")
    assert response.json()["app_cookie"] == "fr"


def test_user_agent_changed_by_a_middleware_reaches_the_checks():
    response = Client().get(
        "/request",
        HTTP_USER_AGENT="original",
        HTTP_X_REWRITE_USER_AGENT="rewritten",
    )
    assert response.json()["zen_user_agent"] == "rewritten"


def test_csrf_cookie_does_not_read_the_request_again():
    client = Client()
    client.cookies["csrftoken"] = "a" * 32
    with override_settings(
        MIDDLEWARE=["django.middleware.csrf.CsrfViewMiddleware"]
    ), patch.object(
        Context, "set_request", autospec=True, side_effect=Context.set_request
    ) as set_request:
        assert client.get("/free").status_code == 200
    assert set_request.call_count == 1


def rewrite_after_a_query():
    return override_settings(
        MIDDLEWARE=[
            f"{__name__}.SqlBeforeRewriteMiddleware",
            f"{__name__}.RewriteMiddleware",
        ]
    )


def test_query_rewritten_after_a_query_is_scanned(monkeypatch):
    monkeypatch.setenv("AIKIDO_BLOCK", "1")
    with rewrite_after_a_query(), pytest.raises(AikidoSQLInjection):
        Client().get("/sql", {"q": "alice"}, HTTP_X_REWRITE_QUERY="q=x' OR '1'='1")


def test_path_rewritten_after_a_query_decides_if_protection_is_off(monkeypatch):
    monkeypatch.setenv("AIKIDO_BLOCK", "1")
    get_cache().config.set_endpoints(
        [
            {
                "method": "*",
                "route": "/internal",
                "forceProtectionOff": True,
                "rateLimiting": {"enabled": False},
            }
        ]
    )
    with rewrite_after_a_query(), pytest.raises(AikidoSQLInjection):
        Client().get("/internal", {"q": "x' OR '1'='1"}, HTTP_X_REWRITE_PATH="/sql")


def test_previous_context_is_dropped_when_the_context_cannot_be_created():
    client = Client()
    assert client.get("/context", {"user": "1"}).json()["user"] == "1"
    with patch.object(run_init_stage_module, "_create_context", side_effect=Exception):
        assert client.get("/context").json() == {}


def test_context_is_dropped_when_the_request_cannot_be_read_again():
    def half_updated(request):
        get_current_context().url = None
        raise ValueError("the middleware broke the request")

    with patch.object(run_init_stage_module, "_get_request_context", half_updated):
        assert Client().get("/context").json() == {}


async def get_async(path, query_string=b"q=1", **headers):
    # AsyncClient sends an empty query string as str, ASGI servers send bytes.
    return await AsyncClient().get(path, QUERY_STRING=query_string, **headers)


@pytest.mark.asyncio
async def test_rate_limit_applies_to_the_current_request_async():
    with rate_limit_limited_route():
        assert (await get_async("/limited")).status_code == 429
        assert (await get_async("/free")).status_code == 200


@pytest.mark.asyncio
async def test_rate_limit_checks_the_ip_a_middleware_set_in_the_scope():
    with rate_limit_limited_route():
        response = await get_async("/limited", **{"x-scope-client": "9.9.9.9"})
    assert response.status_code == 429
    assert response.content == b"You are rate limited by Zen. (Your IP: 9.9.9.9)"


@pytest.mark.asyncio
async def test_user_set_in_middleware_reaches_the_view_async():
    assert (await get_async("/context", b"user=1")).json()["user"] == "1"


@pytest.mark.asyncio
@pytest.mark.parametrize("header", ["x-scope-client", "x-scope-forwarded-for"])
async def test_route_allowlist_checks_the_ip_a_middleware_set_in_the_scope(header):
    get_cache().config.set_endpoints(
        [
            {
                "method": "GET",
                "route": "/free",
                "forceProtectionOff": False,
                "allowedIPAddresses": ["10.1.1.1"],
                "rateLimiting": {"enabled": False},
            }
        ]
    )
    assert (await get_async("/free", **{header: "10.1.1.1"})).status_code == 200
    assert (await get_async("/free", **{header: "9.9.9.9"})).status_code == 403
