import asyncio
import base64
import gc
import io
import json
import logging
from urllib.parse import urlencode
from weakref import ref
from wsgiref.util import FileWrapper, setup_testing_defaults

import pytest

pytest.importorskip(
    "django.http", reason="Django 4.0 imports cgi, which Python 3.13 removed"
)

import django
from asgiref.testing import ApplicationCommunicator
from django.conf import settings
from django.core.handlers.asgi import ASGIHandler
from django.core.handlers.wsgi import WSGIHandler
from django.http import (
    FileResponse,
    HttpRequest,
    HttpResponse,
    HttpResponseRedirect,
    JsonResponse,
    StreamingHttpResponse,
)
from django.test import Client, override_settings
from django.urls import path

from aikido_zen.context import current_context, get_current_context
from aikido_zen import set_rate_limit_group, set_user
from aikido_zen.background_process.ipc import IPCClient
from aikido_zen.storage.attack_wave_detector_store import attack_wave_detector_store
from aikido_zen.thread.thread_cache import get_cache
from aikido_zen.test_utils import fake_sidequest

if not settings.configured:
    settings.configure(ALLOWED_HOSTS=["testserver"], SECRET_KEY="test")
    django.setup()


def current_route():
    context = get_current_context()
    return context.route if context else None


def serve(path, file_wrapper=None):
    environ = {"PATH_INFO": path, "QUERY_STRING": ""}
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


def create_view(request):
    return JsonResponse({"app": request.POST.dict(), "zen": get_current_context().body})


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
    path("create", create_view),
]


@pytest.fixture(autouse=True)
def run_around_tests():
    current_context.set(None)
    get_cache().reset()
    with override_settings(ROOT_URLCONF=__name__):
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


def identify_request(get_response):
    def middleware(request):
        set_user({"id": "reader"})
        set_rate_limit_group("team")
        return get_response(request)

    return middleware


@pytest.mark.parametrize("asgi", [False, True], ids=["wsgi", "asgi"])
def test_rate_limit_checks_the_current_identity(asgi, monkeypatch):
    endpoint = {"method": "GET", "route": "/free", "rateLimiting": {"enabled": True}}
    monkeypatch.setattr(get_cache().config, "endpoints", [endpoint])
    decisions = []

    class LocalIPC:
        key = None

        def send_message(self, message):
            if message.identifier == "SHOULD_RATELIMIT":
                decisions.append(message.request)
                return {"success": True, "data": {"block": True, "trigger": "group"}}
            return {"success": False}

    monkeypatch.setattr(IPCClient, "get", staticmethod(LocalIPC))

    async def asgi_status():
        client = ApplicationCommunicator(ASGIHandler(), scope_for("/free"))
        await client.send_input({"type": "http.request", "body": b""})
        start = await client.receive_output(5)
        await client.wait()
        return start["status"]

    with override_settings(
        MIDDLEWARE=[
            f"{__name__}.identify_request",
            "aikido_zen.middleware.AikidoDjangoMiddleware",
        ]
    ):
        status = (
            asyncio.run(asgi_status()) if asgi else Client().get("/free").status_code
        )

    assert status == 429
    assert len(decisions) == 1
    assert decisions[0]["user"] == {"id": "reader"}
    assert decisions[0]["group"] == "team"
    assert decisions[0]["route_metadata"]["route"] == "/free"
    assert get_current_context() is None


def use_the_real_ip_header(get_response):
    def middleware(request):
        request.META["REMOTE_ADDR"] = request.META["HTTP_X_REAL_IP"]
        return get_response(request)

    return middleware


def test_rate_limit_checks_the_ip_an_earlier_middleware_set(monkeypatch):
    endpoint = {"method": "GET", "route": "/free", "rateLimiting": {"enabled": True}}
    monkeypatch.setattr(get_cache().config, "endpoints", [endpoint])
    decisions = []

    class LocalIPC:
        key = None

        def send_message(self, message):
            if message.identifier == "SHOULD_RATELIMIT":
                decisions.append(message.request)
            return {"success": False}

    monkeypatch.setattr(IPCClient, "get", staticmethod(LocalIPC))
    with override_settings(
        MIDDLEWARE=[
            f"{__name__}.use_the_real_ip_header",
            "aikido_zen.middleware.AikidoDjangoMiddleware",
        ]
    ):
        assert Client().get("/free", HTTP_X_REAL_IP="10.1.1.1").status_code == 200
    assert [decision["remote_address"] for decision in decisions] == ["10.1.1.1"]


def redirect_rate_limited_requests(get_response):
    def middleware(request):
        response = get_response(request)
        return HttpResponseRedirect("/") if response.status_code == 429 else response

    return middleware


@pytest.mark.parametrize("asgi", [False, True], ids=["wsgi", "asgi"])
@pytest.mark.parametrize(
    "block, outer_middleware, status",
    [
        (True, [], 429),
        (True, [f"{__name__}.redirect_rate_limited_requests"], 302),
        (False, [], 200),
    ],
)
def test_request_is_counted_once_when_the_aikido_middleware_blocks_it_or_not(
    asgi, block, outer_middleware, status, monkeypatch
):
    endpoint = {"method": "GET", "route": "/free", "rateLimiting": {"enabled": True}}
    monkeypatch.setattr(get_cache().config, "endpoints", [endpoint])

    class LocalIPC:
        key = None

        def send_message(self, message):
            if message.identifier == "SHOULD_RATELIMIT":
                return {"success": True, "data": {"block": block, "trigger": "ip"}}
            return {"success": False}

    monkeypatch.setattr(IPCClient, "get", staticmethod(LocalIPC))
    with override_settings(
        MIDDLEWARE=[
            *outer_middleware,
            "aikido_zen.middleware.AikidoDjangoMiddleware",
        ]
    ):
        assert send(asgi)[0] == status
    assert get_cache().stats.total_hits == 1


@pytest.fixture
def attack_waves():
    detector = attack_wave_detector_store._get_detector()
    detector.suspicious_requests_map.clear()
    detector.sent_events_map.clear()
    return lambda: get_cache().stats.attack_waves_detected


async def status_over_asgi(path):
    client = ApplicationCommunicator(ASGIHandler(), scope_for(path))
    await client.send_input({"type": "http.request", "body": b""})
    start = await client.receive_output(5)
    await client.wait()
    return start["status"]


def get_status(path, asgi):
    return (
        asyncio.run(status_over_asgi(path)) if asgi else Client().get(path).status_code
    )


@pytest.mark.parametrize("asgi", [False, True], ids=["wsgi", "asgi"])
def test_scanner_requests_answered_with_a_404_report_an_attack_wave(asgi, attack_waves):
    for i in range(15):
        assert get_status(f"/wp-login-{i}.php", asgi) == 404
    assert attack_waves() == 1


def answer_every_request_itself(get_response):
    def middleware(request):
        return HttpResponse(status=404)

    return middleware


def test_a_response_from_a_middleware_counts_for_attack_waves(attack_waves):
    with override_settings(MIDDLEWARE=[f"{__name__}.answer_every_request_itself"]):
        for i in range(15):
            assert Client().get(f"/wp-login-{i}.php").status_code == 404
    assert attack_waves() == 1


@pytest.mark.parametrize("asgi", [False, True], ids=["wsgi", "asgi"])
def test_only_requests_that_match_a_url_pattern_add_a_route(asgi):
    assert get_status("/free", asgi) == 200
    with override_settings(
        MIDDLEWARE=["django.middleware.security.SecurityMiddleware"],
        SECURE_SSL_REDIRECT=True,
    ):
        assert get_status("/never-configured", asgi) == 301
    routes = get_cache().routes.routes.values()
    assert [route["path"] for route in routes] == ["/free"]


def block_ips(*ips):
    get_cache().apply_firewall_lists(
        {
            "blockedIPAddresses": [
                {"key": "geo", "description": "geo restrictions", "ips": list(ips)}
            ]
        }
    )


@pytest.mark.parametrize("asgi", [False, True], ids=["wsgi", "asgi"])
def test_a_blocked_ip_is_blocked_on_a_path_that_matches_no_url_pattern(asgi):
    block_ips("1.1.1.1", "127.0.0.1")
    assert get_status("/no-route-here", asgi) == 403


def test_a_blocked_ip_is_blocked_when_a_middleware_answers_every_request():
    block_ips("127.0.0.1")
    with override_settings(MIDDLEWARE=[f"{__name__}.answer_every_request_itself"]):
        assert Client().get("/free").status_code == 403


@pytest.mark.parametrize("asgi", [False, True], ids=["wsgi", "asgi"])
def test_a_blocked_request_is_closed_with_its_response(asgi, monkeypatch):
    block_ips("1.1.1.1", "127.0.0.1")
    closed = []
    close = HttpRequest.close
    monkeypatch.setattr(
        HttpRequest, "close", lambda request: closed.append(request) or close(request)
    )
    assert get_status("/free", asgi) == 403
    assert len(closed) == 1


def test_a_blocked_request_is_not_counted():
    block_ips("127.0.0.1")
    with override_settings(MIDDLEWARE=[f"{__name__}.use_the_real_ip_header"]):
        assert Client().get("/free", HTTP_X_REAL_IP="5.6.7.8").status_code == 403
    assert get_cache().stats.total_hits == 0


@pytest.mark.parametrize("asgi", [False, True], ids=["wsgi", "asgi"])
def test_a_response_from_a_middleware_is_counted_with_its_ip_match(asgi):
    get_cache().apply_firewall_lists(
        {
            "monitoredIPAddresses": [
                {"key": "tor", "description": "tor", "ips": ["1.1.1.1", "127.0.0.1"]}
            ]
        }
    )
    with override_settings(
        MIDDLEWARE=["django.middleware.security.SecurityMiddleware"],
        SECURE_SSL_REDIRECT=True,
    ):
        assert get_status("/free", asgi) == 301
    record = get_cache().stats.get_record()
    assert record["requests"]["total"] == 1
    assert record["ipAddresses"]["breakdown"] == {"tor": 1}


@pytest.fixture
def sidequest(monkeypatch):
    return fake_sidequest(monkeypatch, ["1.1.1.1", "127.0.0.1"])


async def send_over_asgi(method, path, body, headers):
    scope = scope_for(path)
    scope["method"] = method
    scope["raw_path"] = path.encode()
    scope["headers"] = [(name.encode(), value.encode()) for name, value in headers]
    client = ApplicationCommunicator(ASGIHandler(), scope)
    await client.send_input({"type": "http.request", "body": body})
    start = await client.receive_output(5)
    content = b""
    while True:
        message = await client.receive_output(5)
        content += message.get("body", b"")
        if not message.get("more_body"):
            break
    await client.wait()
    response_headers = {k.decode().lower(): v.decode() for k, v in start["headers"]}
    return start["status"], response_headers, content


def send(asgi, method="GET", path="/free", body=b"", content_type=None):
    headers = []
    if content_type:
        headers = [("content-type", content_type), ("content-length", str(len(body)))]
    if asgi:
        return asyncio.run(send_over_asgi(method, path, body, headers))
    response = Client().generic(
        method, path, body, content_type or "application/octet-stream", RAW_URI=path
    )
    headers = {name.lower(): value for name, value in response.items()}
    return response.status_code, headers, response.content


DECOY = {
    "kind": "decoy",
    "status": 200,
    "headers": {"Content-Type": "application/zip"},
    "bodyBase64": base64.b64encode(b"PK fake").decode(),
}
SIDEQUEST_FORM = {"kind": "form", "continuationId": "c1", "bodyFields": ["answer"]}


@pytest.mark.parametrize("asgi", [False, True], ids=["wsgi", "asgi"])
def test_sidequest_decoy_is_served_before_the_middleware(asgi, sidequest):
    lookups, answers = sidequest
    answers.append(DECOY)
    with override_settings(MIDDLEWARE=[f"{__name__}.answer_every_request_itself"]):
        status, headers, body = send(asgi, path="/backups%2Ezip")
    assert (status, body) == (200, b"PK fake")
    assert headers["content-type"] == "application/zip"
    assert headers["cache-control"] == "no-store"
    assert headers["content-length"] == "7"
    assert lookups[0]["path"] == "/backups%2Ezip"
    assert get_cache().stats.total_hits == 0
    assert not get_cache().routes.routes


@pytest.mark.parametrize("asgi", [False, True], ids=["wsgi", "asgi"])
def test_sidequest_miss_runs_the_app(asgi, sidequest):
    lookups, answers = sidequest
    answers.append(None)
    assert send(asgi)[2] == b"ok"
    assert len(lookups) == 1
    assert get_cache().stats.total_hits == 1


@pytest.mark.parametrize("asgi", [False, True], ids=["wsgi", "asgi"])
def test_blocked_request_is_not_counted_and_gets_no_decoy(asgi, sidequest):
    lookups, _ = sidequest
    block_ips("1.1.1.1", "127.0.0.1")
    assert send(asgi)[0] == 403
    assert get_cache().stats.total_hits == 0
    assert lookups == []


@pytest.mark.parametrize("asgi", [False, True], ids=["wsgi", "asgi"])
def test_sidequest_form_miss_leaves_the_whole_body_for_the_app_and_zen(asgi, sidequest):
    lookups, answers = sidequest
    answers.extend([SIDEQUEST_FORM, None])
    fields = {"answer": "AB12", "dog_name": "Bobby' OR 1=1 --"}
    body = urlencode(fields).encode()
    form = "application/x-www-form-urlencoded"
    status, _, content = send(asgi, "POST", "/create", body, form)
    assert status == 200
    seen = json.loads(content)
    assert seen["app"] == fields
    assert seen["zen"] == {name: [value] for name, value in fields.items()}
    assert len(lookups) == 2


def test_sidequest_form_body_shorter_than_its_length_is_left_for_the_app(sidequest):
    lookups, answers = sidequest
    answers.extend([SIDEQUEST_FORM, None])
    body = b"answer=AB12"
    form = "application/x-www-form-urlencoded"
    extra = {"CONTENT_LENGTH": "100", "wsgi.input": io.BytesIO(body)}
    response = Client().generic(
        "POST", "/create", body, form, RAW_URI="/create", **extra
    )
    assert json.loads(response.content)["app"] == {"answer": "AB12"}
    assert len(lookups) == 1
