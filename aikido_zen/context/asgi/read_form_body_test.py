import pytest

from .read_form_body import FormBody

FORM = "application/x-www-form-urlencoded"


def make_scope(body_length, content_type=FORM, **headers):
    headers = {
        "content-type": content_type,
        "content-length": str(body_length),
        **headers,
    }
    return {
        "headers": [
            (name.replace("_", "-").encode(), value.encode())
            for name, value in headers.items()
        ]
    }


def make_receive(*messages):
    messages = list(messages)
    calls = []

    async def receive():
        calls.append(1)
        return messages.pop(0)

    return receive, calls


def request(body, more_body=False):
    return {"type": "http.request", "body": body, "more_body": more_body}


async def read(form_body, max_bytes=4096):
    return await form_body.read(max_bytes)


@pytest.mark.asyncio
async def test_body_in_parts_is_read_and_given_to_the_app_again():
    messages = [request(b"answer", True), request(b"=AB12", True), request(b"")]
    receive, _ = make_receive(*messages, {"type": "http.disconnect"})
    form_body = FormBody(make_scope(11), receive)

    assert await read(form_body) == (FORM, b"answer=AB12")
    assert [await form_body.receive() for _ in range(3)] == messages
    assert await form_body.receive() == {"type": "http.disconnect"}


@pytest.mark.asyncio
async def test_client_that_leaves_gives_the_app_its_disconnect():
    messages = [request(b"answer", True), {"type": "http.disconnect"}]
    receive, _ = make_receive(*messages)
    form_body = FormBody(make_scope(11), receive)

    assert await read(form_body) is None
    assert [await form_body.receive() for _ in range(2)] == messages


@pytest.mark.asyncio
async def test_body_shorter_than_its_length_is_left_for_the_app():
    receive, _ = make_receive(request(b"answer=AB12"))
    form_body = FormBody(make_scope(100), receive)

    assert await read(form_body) is None
    assert await form_body.receive() == request(b"answer=AB12")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scope",
    [
        make_scope(11, content_encoding="gzip"),
        make_scope(11, transfer_encoding="chunked"),
        {"headers": [(b"content-type", b"text/plain")] + make_scope(11)["headers"]},
        {
            "headers": make_scope(11, content_encoding="gzip")["headers"]
            + [(b"content-encoding", b"")]
        },
    ],
)
async def test_other_bodies_are_not_read(scope):
    receive, calls = make_receive(request(b"answer=AB12"))
    form_body = FormBody(scope, receive)

    assert await read(form_body) is None
    assert calls == []
    assert await form_body.receive() == request(b"answer=AB12")


@pytest.mark.asyncio
async def test_header_names_in_any_case_are_read():
    scope = {"headers": [(b"Content-Type", FORM.encode()), (b"Content-Length", b"11")]}
    receive, _ = make_receive(request(b"answer=AB12"))
    assert await read(FormBody(scope, receive)) == (FORM, b"answer=AB12")
