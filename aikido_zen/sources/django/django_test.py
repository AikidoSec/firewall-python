import asyncio
import gc
import json
import logging
from io import BytesIO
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
from django.core.files.base import File
from django.http import FileResponse, HttpResponse, JsonResponse, StreamingHttpResponse
from django.test import Client, override_settings
from django.urls import path
from django.utils.functional import lazy

from aikido_zen.context import current_context, get_current_context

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


file_reads = []


class RecordingFile(BytesIO):
    def read(self, *args):
        file_reads.append(current_route())
        return super().read(*args)


def file_view(request):
    return FileResponse(RecordingFile(b"contents"))


def django_file_view(request):
    return FileResponse(File(RecordingFile(b"contents")))


opened_files = []


def real_file_view(request):
    opened_files.append(open(__file__, "rb"))
    return FileResponse(opened_files[-1])


lazy_route = lazy(lambda: current_route() or "none", str)


def lazy_stream_view(request):
    return StreamingHttpResponse([lazy_route()])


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


urlpatterns = [
    path("free", ok),
    path("raises", raises_view),
    path("stream", stream_view),
    path("nested", nested_view),
    path("nested-test-client", view_using_the_test_client),
    path("file", file_view),
    path("django-file", django_file_view),
    path("real-file", real_file_view),
    path("lazy-stream", lazy_stream_view),
    path("closable-stream", closable_stream_view),
    path("async-closable-stream", async_closable_stream_view),
    path("free-async", ok_async),
    path("nested-async", nested_async_view),
]


@pytest.fixture(autouse=True)
def run_around_tests():
    current_context.set(None)
    with override_settings(ROOT_URLCONF=__name__):
        yield
    current_context.set(None)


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


def test_lazy_chunk_is_rendered_with_the_request_context():
    assert b"".join(serve("/lazy-stream")) == b"/lazy-stream"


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


@pytest.mark.parametrize("path", ["/file", "/django-file"])
def test_file_sent_with_the_servers_file_wrapper_is_read_with_the_request_context(path):
    file_reads.clear()
    response = serve(path, file_wrapper=FileWrapper)
    assert type(response) is FileWrapper
    assert b"".join(response) == b"contents"
    assert set(file_reads) == {path}


def test_real_file_reaches_the_servers_file_wrapper_unchanged():
    response = serve("/real-file", file_wrapper=FileWrapper)
    assert type(response) is FileWrapper
    assert response.filelike is opened_files[-1]
    with open(__file__, "rb") as file:
        assert b"".join(response) == file.read()
    response.close()
