import io

import pytest
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from .read_form_body import read_form_body

FORM = "application/x-www-form-urlencoded"
JSON = "application/json"


def make_environ(data=b"a=1&b=2", content_type=FORM, method="POST", **overrides):
    environ = EnvironBuilder(
        method=method, data=data, content_type=content_type
    ).get_environ()
    environ.update(overrides)
    return environ


@pytest.mark.parametrize(
    "method, content_type, media_type, data",
    [
        ("POST", "Application/X-WWW-Form-Urlencoded; charset=utf-8", FORM, b"a=1"),
        ("PUT", "application/json; charset=utf-8", JSON, b'{"a": "1"}'),
        ("GET", FORM, FORM, b""),
        ("POST", FORM, FORM, b"a=" + b"x" * 4094),
    ],
)
def test_form_body_is_read_and_left_for_the_app(method, content_type, media_type, data):
    environ = make_environ(data=data, content_type=content_type, method=method)
    assert read_form_body(environ, 4096) == (media_type, data)
    assert Request(environ).get_data() == data


class ThreeBytesPerRead(io.BytesIO):
    def read(self, size=-1):
        return super().read(min(size, 3))


def test_body_that_arrives_in_parts_is_read_whole():
    environ = make_environ(data=b"answer=AB12")
    environ["wsgi.input"] = ThreeBytesPerRead(b"answer=AB12")
    assert read_form_body(environ, 4096) == (FORM, b"answer=AB12")
    assert Request(environ).get_data() == b"answer=AB12"


def test_body_shorter_than_its_length_is_left_for_the_app():
    environ = make_environ(data=b"answer=AB12", CONTENT_LENGTH="100")
    assert read_form_body(environ, 4096) is None
    assert environ["wsgi.input"].read() == b"answer=AB12"


@pytest.mark.parametrize(
    "overrides",
    [
        {"content_type": "multipart/form-data; boundary=x"},
        {"content_type": "text/plain"},
        {"HTTP_CONTENT_ENCODING": "gzip"},
        {"HTTP_TRANSFER_ENCODING": "chunked"},
        {"CONTENT_LENGTH": ""},
        {"CONTENT_LENGTH": "abc"},
        {"CONTENT_LENGTH": "-1"},
        {"data": b"a=" + b"x" * 4096},
    ],
)
def test_other_bodies_are_not_read(overrides):
    environ = make_environ(**overrides)
    stream = environ["wsgi.input"]
    assert read_form_body(environ, 4096) is None
    assert environ["wsgi.input"] is stream
