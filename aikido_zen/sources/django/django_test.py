from wsgiref.util import setup_testing_defaults

import pytest

pytest.importorskip(
    "django.http", reason="Django 4.0 imports cgi, which Python 3.13 removed"
)

import django
from django.conf import settings
from django.core.handlers.wsgi import WSGIHandler
from django.core.signals import request_finished
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.test import override_settings
from django.urls import path

from aikido_zen.context import current_context, get_current_context

if not settings.configured:
    settings.configure(ALLOWED_HOSTS=["testserver"], SECRET_KEY="test")
    django.setup()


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


urlpatterns = [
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
