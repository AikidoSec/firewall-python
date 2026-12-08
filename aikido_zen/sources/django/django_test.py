import asyncio
import json
from wsgiref.util import setup_testing_defaults

import pytest

pytest.importorskip(
    "django.http", reason="Django 4.0 imports cgi, which Python 3.13 removed"
)

import django
from asgiref.testing import ApplicationCommunicator
from django.conf import settings
from django.core.handlers.asgi import ASGIHandler
from django.core.handlers.wsgi import WSGIHandler
from django.core.signals import request_finished
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.test import override_settings
from django.urls import path

from aikido_zen.context import current_context, get_current_context

if not settings.configured:
    settings.configure(ALLOWED_HOSTS=["testserver"], SECRET_KEY="test")
    django.setup()


def scope_for(route):
    return {
        "type": "http",
        "method": "GET",
        "path": route,
        "root_path": "",
        "query_string": b"",
        "headers": [],
        "client": ("1.1.1.1", 1),
        "server": ("testserver", 80),
        "scheme": "http",
        "http_version": "1.1",
    }


async def run_inner_request(route):
    messages = [{"type": "http.request", "body": b"", "more_body": False}]

    async def receive():
        if messages:
            return messages.pop()
        await asyncio.Event().wait()

    async def send(message):
        pass

    await ASGIHandler()(scope_for(route), receive, send)


def ok(request):
    return HttpResponse("ok")


def stream_view(request):
    def body():
        for _ in range(2):
            yield get_current_context().route.encode()

    return StreamingHttpResponse(body())


def raises_view(request):
    raise RuntimeError("the view failed")


def closes_another_response_view(request):
    HttpResponse("other").close()
    return JsonResponse({"route": get_current_context().route})


def nested_request_view(request):
    inner = serve("/free")
    after_inner_returned = get_current_context().route
    inner.close()
    return JsonResponse(
        {
            "after_inner_returned": after_inner_returned,
            "after_inner_closed": get_current_context().route,
        }
    )


async def nested_view(request):
    before = get_current_context().route
    await run_inner_request("/free")
    return JsonResponse(
        {"before": before, "after_inner_request": get_current_context().route}
    )


urlpatterns = [
    path("nested-async", nested_view),
    path("nested", nested_request_view),
    path("free", ok),
    path("stream", stream_view),
    path("raises", raises_view),
    path("closes-another-response", closes_another_response_view),
]


@pytest.fixture(autouse=True)
def run_around_tests():
    current_context.set(None)
    with override_settings(ROOT_URLCONF=__name__):
        yield
    current_context.set(None)


def serve(path):
    """Serves a request through the real WSGI handler, which a server does not close yet"""
    environ = {"PATH_INFO": path, "QUERY_STRING": ""}
    setup_testing_defaults(environ)
    return WSGIHandler()(environ, lambda status, headers: None)


@pytest.mark.parametrize(
    "path, status",
    [("/free", 200), ("/does-not-exist", 404), ("/raises", 500)],
    ids=["served", "not_found", "view_raises"],
)
def test_request_context_ends_when_the_response_is_closed(path, status):
    response = serve(path)
    assert response.status_code == status
    assert get_current_context().route == path
    response.close()
    assert get_current_context() is None


def test_receiver_is_connected_once():
    uids = [key[0] for key, *_ in request_finished.receivers]
    assert uids.count("aikido_zen_end_request_context") == 1


def test_streaming_body_sees_the_request_context_until_it_is_closed():
    response = serve("/stream")
    assert b"".join(response) == b"/stream/stream"
    response.close()
    assert get_current_context() is None


def test_closing_another_response_in_a_view_keeps_the_context():
    response = serve("/closes-another-response")
    assert b"/closes-another-response" in b"".join(response)
    assert get_current_context().route == "/closes-another-response"


def test_nested_request_gives_the_outer_request_its_context_back():
    response = serve("/nested")
    body = json.loads(b"".join(response))
    assert body == {
        "after_inner_returned": "/nested",
        "after_inner_closed": "/nested",
    }
    assert get_current_context().route == "/nested"
    response.close()
    assert get_current_context() is None


@pytest.mark.asyncio
async def test_inner_asgi_request_gives_the_outer_request_its_context_back():
    communicator = ApplicationCommunicator(ASGIHandler(), scope_for("/nested-async"))
    await communicator.send_input(
        {"type": "http.request", "body": b"", "more_body": False}
    )
    start = await communicator.receive_output(5)
    body = await communicator.receive_output(5)
    assert start["status"] == 200
    assert json.loads(body["body"]) == {
        "before": "/nested-async",
        "after_inner_request": "/nested-async",
    }
