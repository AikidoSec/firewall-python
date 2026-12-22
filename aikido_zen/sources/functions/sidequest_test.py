import asyncio
import base64
import http.server
import json
import os
import signal
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import aikido_zen.sinks.socket  # Import to ensure patching
import aikido_zen.sources.functions.sidequest as sidequest
from aikido_zen.context import Context, current_context
from aikido_zen.thread.thread_cache import get_cache
from .request_handler import outer_request_state
from .sidequest import (
    try_sidequest,
    try_sidequest_async,
    inflight_requests,
    parse_decoy,
)

SETTINGS = {
    "responseTimeoutMs": 500,
    "maxBodySizeBytes": 4096,
    "maxInflightRequests": 2,
}
FORM = {"kind": "form", "continuationId": "c1", "bodyFields": ["answer", "challenge"]}


@pytest.fixture(autouse=True)
def run_around_tests(monkeypatch):
    monkeypatch.setenv("AIKIDO_TOKEN", "AIK_test")
    get_cache().reset()
    yield
    get_cache().reset()
    current_context.set(None)


def make_context(method="GET", settings=SETTINGS):
    context = Context(
        context_obj={
            "remote_address": "1.2.3.4",
            "method": method,
            "url": "http://localhost/backups.zip",
            "route": "/backups.zip",
            "source": "flask",
            "protection_forced_off": None,
        }
    )
    context.sidequest_settings = settings
    return context


def answer(data, status_code=200):
    return MagicMock(
        return_value=SimpleNamespace(status_code=status_code, json=lambda: data)
    )


def answers(*datas):
    return MagicMock(
        side_effect=[
            SimpleNamespace(
                status_code=200 if data else 204, json=lambda data=data: data
            )
            for data in datas
        ]
    )


def wait_for_no_inflight_requests():
    deadline = time.monotonic() + 2
    while inflight_requests.count and time.monotonic() < deadline:
        time.sleep(0.01)
    return inflight_requests.count


DECOY = {
    "kind": "decoy",
    "status": 200,
    "headers": {
        "Content-Type": "application/zip",
        "Content-Length": "999",
        "Cache-Control": "public",
        "Connection": "close",
    },
    "bodyBase64": base64.b64encode(b"PK fake").decode(),
}


def test_serves_a_decoy_with_its_headers_and_no_store(monkeypatch):
    post = answer(DECOY)
    monkeypatch.setattr(sidequest.requests, "post", post)

    decoy = try_sidequest(make_context(), "/backups.zip", None)

    assert decoy.status == 200
    assert decoy.headers == [
        ("Content-Type", "application/zip"),
        ("Cache-Control", "no-store"),
        ("Content-Length", "7"),
    ]
    assert decoy.body == b"PK fake"
    assert post.call_args.kwargs["json"] == {
        "ipAddress": "1.2.3.4",
        "method": "GET",
        "path": "/backups.zip",
    }
    assert post.call_args.args[0].endswith("api/runtime/sidequest/response")
    assert wait_for_no_inflight_requests() == 0


def test_no_decoy_request_without_a_path(monkeypatch):
    post = answer(DECOY)
    monkeypatch.setattr(sidequest.requests, "post", post)
    assert try_sidequest(make_context(), None, None) is None
    post.assert_not_called()


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "OPTIONS"])
def test_aikido_chooses_the_methods_that_get_decoys(monkeypatch, method):
    post = answer(DECOY)
    monkeypatch.setattr(sidequest.requests, "post", post)
    assert (
        try_sidequest(make_context(method=method), "/backups.zip", None).status == 200
    )
    assert post.call_args.kwargs["json"]["method"] == method


def test_no_decoy_request_when_protection_is_forced_off(monkeypatch):
    post = answer(DECOY)
    monkeypatch.setattr(sidequest.requests, "post", post)
    monkeypatch.setattr(sidequest, "is_protection_forced_off_cached", lambda c: True)
    assert try_sidequest(make_context(), "/backups.zip", None) is None
    post.assert_not_called()


@pytest.mark.parametrize("data, status_code", [(None, 204), ({"kind": "form"}, 200)])
def test_miss_runs_the_app(monkeypatch, data, status_code):
    monkeypatch.setattr(sidequest.requests, "post", answer(data, status_code))
    assert try_sidequest(make_context(), "/backups.zip", None) is None


def test_late_answer_runs_the_app_and_frees_its_slot_when_it_ends(monkeypatch):
    release = threading.Event()

    def slow_post(*args, **kwargs):
        release.wait(2)
        return SimpleNamespace(status_code=200, json=lambda: DECOY)

    monkeypatch.setattr(sidequest.requests, "post", slow_post)
    context = make_context(settings={**SETTINGS, "responseTimeoutMs": 50})
    try:
        started = time.monotonic()
        assert try_sidequest(context, "/backups.zip", None) is None
        assert time.monotonic() - started < 1
        assert inflight_requests.count == 1
    finally:
        release.set()
    assert wait_for_no_inflight_requests() == 0


def test_answer_after_the_deadline_runs_the_app(monkeypatch):
    now = [0.0]

    def late_post(*args, **kwargs):
        now[0] = 1.0
        return SimpleNamespace(status_code=200, json=lambda: DECOY)

    monkeypatch.setattr(sidequest, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(sidequest.requests, "post", late_post)
    context = make_context(settings={**SETTINGS, "responseTimeoutMs": 50})
    assert try_sidequest(context, "/backups.zip", None) is None
    assert wait_for_no_inflight_requests() == 0


def test_call_whose_thread_starts_after_the_deadline_is_not_sent(monkeypatch):
    caller = threading.current_thread()
    clock = SimpleNamespace(
        monotonic=lambda: 0.0 if threading.current_thread() is caller else 1.0
    )
    post = answer(DECOY)
    monkeypatch.setattr(sidequest, "time", clock)
    monkeypatch.setattr(sidequest.requests, "post", post)
    assert try_sidequest(make_context(), "/backups.zip", None) is None
    assert wait_for_no_inflight_requests() == 0
    post.assert_not_called()


def test_no_decoy_request_at_the_in_flight_limit(monkeypatch):
    post = answer(DECOY)
    monkeypatch.setattr(sidequest.requests, "post", post)
    monkeypatch.setattr(inflight_requests, "count", SETTINGS["maxInflightRequests"])
    assert try_sidequest(make_context(), "/backups.zip", None) is None
    post.assert_not_called()


def test_decoy_request_thread_that_cannot_start_frees_its_slot(monkeypatch):
    monkeypatch.setattr(sidequest.requests, "post", answer(DECOY))
    monkeypatch.setattr(
        sidequest.threading.Thread,
        "start",
        MagicMock(side_effect=RuntimeError("can't start new thread")),
    )
    assert try_sidequest(make_context(), "/backups.zip", None) is None
    assert inflight_requests.count == 0


@pytest.mark.skipif(not hasattr(os, "fork"), reason="fork is not available")
def test_worker_forked_during_a_decoy_request_can_request_decoys(monkeypatch):
    release = threading.Event()

    def slow_post(*args, **kwargs):
        release.wait(2)
        return SimpleNamespace(status_code=200, json=lambda: DECOY)

    monkeypatch.setattr(sidequest.requests, "post", slow_post)
    settings = {**SETTINGS, "maxInflightRequests": 1}
    context = make_context(settings={**settings, "responseTimeoutMs": 50})
    try:
        assert try_sidequest(context, "/backups.zip", None) is None
        with inflight_requests.lock:
            pid = os.fork()
            if pid == 0:
                signal.alarm(2)
                sidequest.requests.post = answer(DECOY)
                decoy = try_sidequest(
                    make_context(settings=settings), "/backups.zip", None
                )
                os._exit(0 if decoy else 1)  # pylint: disable=protected-access
        assert os.waitpid(pid, 0)[1] == 0
    finally:
        release.set()
    assert wait_for_no_inflight_requests() == 0


def test_outbound_blocking_stops_the_decoy_request_and_the_app_runs(monkeypatch):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.dumps(DECOY).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("AIKIDO_ENDPOINT", f"http://127.0.0.1:{server.server_port}/")
    try:
        assert try_sidequest(make_context(), "/backups.zip", None).body == b"PK fake"
        get_cache().config.set_block_new_outgoing_requests(True)
        assert try_sidequest(make_context(), "/backups.zip", None) is None
    finally:
        server.shutdown()
    assert wait_for_no_inflight_requests() == 0


@pytest.mark.parametrize(
    "data",
    [
        {**DECOY, "status": 199},
        {**DECOY, "status": 600},
        {**DECOY, "status": "200"},
        {**DECOY, "status": 204},
        {**DECOY, "bodyBase64": "not base64!"},
        {**DECOY, "bodyBase64": "é"},
        {**DECOY, "bodyBase64": 5},
        {**DECOY, "headers": {"X-Bad\n": "a"}},
        {**DECOY, "headers": {"X-Bad": "a\r\nSet-Cookie: x"}},
        {**DECOY, "headers": {"X-Bad": 1}},
        {**DECOY, "headers": "a"},
        {**DECOY, "kind": "other"},
        "decoy",
    ],
)
def test_invalid_decoys_are_ignored(data):
    assert parse_decoy(data) is None


@pytest.mark.parametrize("status", [204, 304])
def test_decoy_without_headers_or_body(status):
    assert parse_decoy({"kind": "decoy", "status": status, "headers": None}) == (
        status,
        [("Cache-Control", "no-store")],
        b"",
    )


URLENCODED = "application/x-www-form-urlencoded"
JSON = "application/json"


def body_reader(body, media_type=URLENCODED):
    return MagicMock(return_value=None if body is None else (media_type, body))


def test_form_submits_only_the_allowed_fields_within_the_deadline(monkeypatch):
    post = answers(FORM, DECOY)
    monkeypatch.setattr(sidequest.requests, "post", post)
    read_body = body_reader(b"answer=AB12&challenge=c-token&password=hunter2")

    decoy = try_sidequest(make_context(method="POST"), "/backups.zip", read_body)

    assert decoy.body == b"PK fake"
    read_body.assert_called_once_with(SETTINGS["maxBodySizeBytes"])
    submit = post.call_args_list[1]
    assert submit.args[0].endswith("api/runtime/sidequest/submit")
    assert submit.kwargs["json"] == {
        "ipAddress": "1.2.3.4",
        "continuationId": "c1",
        "bodyFields": {"answer": "AB12", "challenge": "c-token"},
    }
    assert 0 < submit.kwargs["timeout"] < SETTINGS["responseTimeoutMs"] / 1000


@pytest.mark.parametrize("data", [DECOY, None])
def test_body_is_only_read_for_a_form(monkeypatch, data):
    monkeypatch.setattr(sidequest.requests, "post", answers(data))
    read_body = body_reader(b"answer=1")
    try_sidequest(make_context(method="POST"), "/backups.zip", read_body)
    read_body.assert_not_called()


def test_json_form_submits_strings_booleans_and_safe_numbers(monkeypatch):
    names = ["text", "yes", "one", "fraction", "digits", "zero", "null", "object"]
    names += ["array", "max_int", "unsafe_int", "infinite", "huge", "min_int"]
    post = answers({**FORM, "bodyFields": names}, DECOY)
    monkeypatch.setattr(sidequest.requests, "post", post)
    body = (
        b'{"text": "x", "yes": true, "one": 1, "fraction": -1.5, "digits": "1",'
        b' "zero": 0, "null": null, "object": {"x": "y"}, "array": ["x"],'
        b' "max_int": 9007199254740991, "unsafe_int": 9007199254740992,'
        b' "infinite": 1e999, "huge": 1e300, "min_int": -9007199254740991,'
        b' "other": "secret"}'
    )

    context = make_context(method="PUT")
    assert try_sidequest(context, "/backups.zip", body_reader(body, JSON)) is not None
    assert json.dumps(post.call_args.kwargs["json"]["bodyFields"]) == (
        '{"text": "x", "yes": true, "one": 1, "fraction": -1.5, "digits": "1",'
        ' "zero": 0, "max_int": 9007199254740991, "min_int": -9007199254740991}'
    )


@pytest.mark.parametrize(
    "form, media_type, body",
    [
        (FORM, URLENCODED, None),
        (FORM, URLENCODED, b"answer=1&answer=2&challenge=c"),
        (FORM, URLENCODED, b"answer=%FF%FE"),
        (FORM, URLENCODED, b"answer=\xff\xfe"),
        ({**FORM, "continuationId": ""}, URLENCODED, b"answer=1"),
        ({**FORM, "bodyFields": "answer"}, URLENCODED, b"answer=1"),
        ({**FORM, "bodyFields": ["answer", 1]}, URLENCODED, b"answer=1"),
        (FORM, JSON, b""),
        (FORM, JSON, b'["answer"]'),
        (FORM, JSON, b'{"answer": "1"'),
        (FORM, JSON, b'{"answer": NaN}'),
        (FORM, JSON, b"[" * 2048 + b"]" * 2048),
    ],
)
def test_form_without_a_usable_body_or_answer_is_not_submitted(
    monkeypatch, form, media_type, body
):
    post = answers(form, DECOY)
    monkeypatch.setattr(sidequest.requests, "post", post)
    context = make_context(method="POST")
    read_body = body_reader(body, media_type)
    assert try_sidequest(context, "/backups.zip", read_body) is None
    assert post.call_count == 1


def test_late_form_submit_runs_the_app(monkeypatch):
    release = threading.Event()

    def post(url, **kwargs):
        if url.endswith("/submit"):
            release.wait(2)
            return SimpleNamespace(status_code=200, json=lambda: DECOY)
        return SimpleNamespace(status_code=200, json=lambda: FORM)

    monkeypatch.setattr(sidequest.requests, "post", post)
    context = make_context(
        method="POST", settings={**SETTINGS, "responseTimeoutMs": 50}
    )
    try:
        started = time.monotonic()
        assert try_sidequest(context, "/backups.zip", body_reader(b"answer=1")) is None
        assert time.monotonic() - started < 1
        assert inflight_requests.count == 1
    finally:
        release.set()
    assert wait_for_no_inflight_requests() == 0


def test_no_form_submit_after_the_deadline(monkeypatch):
    post = answers(FORM, DECOY)
    monkeypatch.setattr(sidequest.requests, "post", post)
    context = make_context(
        method="POST", settings={**SETTINGS, "responseTimeoutMs": 50}
    )

    def slow_read_body(max_bytes):
        time.sleep(0.1)
        return URLENCODED, b"answer=1"

    assert try_sidequest(context, "/backups.zip", slow_read_body) is None
    assert wait_for_no_inflight_requests() == 0
    assert post.call_count == 1


def test_body_that_cannot_be_read_runs_the_app(monkeypatch):
    post = answers(FORM, DECOY)
    monkeypatch.setattr(sidequest.requests, "post", post)
    read_body = MagicMock(side_effect=OSError("client left"))

    assert try_sidequest(make_context(method="POST"), "/backups.zip", read_body) is None
    assert post.call_count == 1
    assert wait_for_no_inflight_requests() == 0


async def read_no_body(max_bytes):
    return None


@pytest.mark.asyncio
async def test_request_that_a_mounted_app_sees_again_has_one_lookup(monkeypatch):
    post = answer(None, 204)
    monkeypatch.setattr(sidequest.requests, "post", post)
    token = outer_request_state.set({})
    try:
        assert await try_sidequest_async(make_context(), "/x", read_no_body) is None
        assert await try_sidequest_async(make_context(), "/x", read_no_body) is None
    finally:
        outer_request_state.reset(token)
    assert post.call_count == 1


@pytest.mark.asyncio
async def test_no_lookup_thread_starts_at_the_in_flight_limit(monkeypatch):
    start = MagicMock(side_effect=RuntimeError("can't start new thread"))
    monkeypatch.setattr(sidequest.threading.Thread, "start", start)
    monkeypatch.setattr(inflight_requests, "count", SETTINGS["maxInflightRequests"])
    assert await try_sidequest_async(make_context(), "/x", read_no_body) is None
    start.assert_not_called()


@pytest.mark.asyncio
async def test_late_answer_on_an_event_loop_frees_its_slot_when_it_ends(monkeypatch):
    release = threading.Event()

    def slow_post(*args, **kwargs):
        release.wait(2)
        return SimpleNamespace(status_code=200, json=lambda: DECOY)

    monkeypatch.setattr(sidequest.requests, "post", slow_post)
    context = make_context(settings={**SETTINGS, "responseTimeoutMs": 50})
    try:
        assert await try_sidequest_async(context, "/x", read_no_body) is None
        assert inflight_requests.count == 1
    finally:
        release.set()
    assert wait_for_no_inflight_requests() == 0


async def read_held_back_body(max_bytes):
    await asyncio.Event().wait()


@pytest.mark.asyncio
async def test_body_held_back_past_the_deadline_runs_the_app_and_frees_its_slot(
    monkeypatch,
):
    monkeypatch.setattr(sidequest.requests, "post", answers(FORM, DECOY))
    context = make_context(
        method="POST", settings={**SETTINGS, "responseTimeoutMs": 50}
    )
    lookup = try_sidequest_async(context, "/x", read_held_back_body)
    assert await asyncio.wait_for(lookup, 2) is None
    assert inflight_requests.count == 0


@pytest.mark.asyncio
async def test_request_cancelled_during_the_body_read_frees_its_slot(monkeypatch):
    monkeypatch.setattr(sidequest.requests, "post", answers(FORM, DECOY))
    reading = asyncio.Event()

    async def read_body(max_bytes):
        reading.set()
        await read_held_back_body(max_bytes)

    lookup = asyncio.ensure_future(
        try_sidequest_async(make_context(method="POST"), "/x", read_body)
    )
    await asyncio.wait_for(reading.wait(), 2)
    lookup.cancel()
    with pytest.raises(asyncio.CancelledError):
        await lookup
    assert inflight_requests.count == 0


@pytest.mark.asyncio
async def test_lookups_on_an_event_loop_wait_for_aikido_at_the_same_time(monkeypatch):
    executor_threads = min(32, (os.cpu_count() or 1) + 4)
    lookups = executor_threads + 1
    waiting = []
    answer_sent = threading.Event()

    def post(*args, **kwargs):
        waiting.append(1)
        answer_sent.wait(2)
        return SimpleNamespace(status_code=200, json=lambda: DECOY)

    monkeypatch.setattr(sidequest.requests, "post", post)
    settings = {**SETTINGS, "responseTimeoutMs": 2000, "maxInflightRequests": lookups}
    pending = [
        asyncio.ensure_future(
            try_sidequest_async(make_context(settings=settings), "/x", read_no_body)
        )
        for _ in range(lookups)
    ]
    deadline = time.monotonic() + 1
    while len(waiting) < lookups and time.monotonic() < deadline:
        await asyncio.sleep(0.01)
    answer_sent.set()

    assert len(waiting) == lookups
    decoys = await asyncio.gather(*pending)
    assert [decoy.body for decoy in decoys] == [b"PK fake"] * lookups
