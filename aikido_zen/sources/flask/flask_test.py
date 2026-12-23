import pytest
from collections import deque
from wsgiref.util import FileWrapper
import signal
from unittest.mock import patch
import aikido_zen.sources.flask
from aikido_zen.background_process.ipc import IPCClient
from aikido_zen.context import current_context, get_current_context
from aikido_zen.thread.thread_cache import get_cache

sample_environ = {
    "REQUEST_METHOD": "POST",
    "HTTP_HEADER_1": "header 1 value",
    "HTTP_HEADER_2": "Header 2 value",
    "RANDOM_VALUE": "Random value",
    "HTTP_COOKIE": "sessionId=abc123xyz456;",
    "wsgi.url_scheme": "https",
    "HTTP_HOST": "example.com",
    "PATH_INFO": "/hello",
    "QUERY_STRING": "user=JohnDoe&age=30&age=35",
    "body": "username=JohnDoe&age=30&age=35",
    "CONTENT_TYPE": "application/x-www-form-urlencoded",
    "REMOTE_ADDR": "198.51.100.23",
}

sample_environ_malformed_cookie = {
    "REQUEST_METHOD": "POST",
    "HTTP_HEADER_1": "header 1 value",
    "HTTP_HEADER_2": "Header 2 value",
    "RANDOM_VALUE": "Random value",
    "HTTP_COOKIE": "\u0000" * 10,
    "wsgi.url_scheme": "https",
    "HTTP_HOST": "example.com",
    "PATH_INFO": "/hello",
    "QUERY_STRING": "user=JohnDoe&age=30&age=35",
    "body": '{"asd": 1}',
    "CONTENT_TYPE": "application/x-www-form-urlencoded",
    "REMOTE_ADDR": "198.51.100.23",
}

sample_environ_malformed_json = {
    "REQUEST_METHOD": "POST",
    "HTTP_HEADER_1": "header 1 value",
    "HTTP_HEADER_2": "Header 2 value",
    "RANDOM_VALUE": "Random value",
    "HTTP_COOKIE": "sessionId=abc123xyz456;",
    "wsgi.url_scheme": "https",
    "HTTP_HOST": "example.com",
    "PATH_INFO": "/hello",
    "body": '{"asd": 1invalidjson}',
    "QUERY_STRING": "user=JohnDoe",
    "CONTENT_TYPE": "application/json",
    "REMOTE_ADDR": "198.51.100.23",
}

sample_environ_view_args_and_malformed_json = {
    "REQUEST_METHOD": "POST",
    "HTTP_COOKIE": "sessionId=abc123xyz456;",
    "HTTP_HEADER_1": "header 1 value",
    "HTTP_HEADER_2": "Header 2 value",
    "HTTP_HOST": "example.com",
    "CONTENT_TYPE": "application/json",
    "PATH_INFO": "/hello/JohnDoe/30",
    "QUERY_STRING": "",
    "body": '{"invalid_json": true',
    "REMOTE_ADDR": "198.51.100.23",
    "wsgi.url_scheme": "https",
}


class TimeoutException(Exception):
    pass


def timeout_handler(signum, frame):
    raise TimeoutException


signal.signal(signal.SIGALRM, timeout_handler)


def test_flask_all_3_func_with_view_args_and_invalid_json_body():
    with patch(
        "aikido_zen.sources.functions.request_handler.request_handler"
    ) as mock_request_handler:
        IPCClient.reset()
        current_context.set(None)
        contexts = []
        mock_request_handler.side_effect = lambda **kwargs: contexts.append(
            get_current_context()
        )

        from flask import Flask

        app = Flask(__name__)

        @app.route("/hello/<user>/<age>", methods=["POST"])
        def hello(user, age):
            return f"User: {user}, Age: {age}"

        try:
            signal.alarm(1)

            app(sample_environ_view_args_and_malformed_json, lambda x, y: x)
            app.run()

        except TimeoutException:
            pass
        context = contexts[0]

        assert context.method == "POST"
        assert context.body is None
        assert context.headers == {
            "COOKIE": ["sessionId=abc123xyz456;"],
            "HEADER_1": ["header 1 value"],
            "HEADER_2": ["Header 2 value"],
            "HOST": ["example.com"],
            "CONTENT_TYPE": ["application/json"],
        }
        calls = mock_request_handler.call_args_list
        assert len(calls) == 2
        assert calls[0][1]["stage"] == "init"
        assert calls[1][1]["stage"] == "post_response"
        assert calls[1][1]["status_code"] == 200

        assert context.route_params["user"] == "JohnDoe"
        assert context.route_params["age"] == "30"


def test_flask_all_3_func_with_malformed_cookie():
    """When the flask body can not be parsed (because it contains invalid json for example), we should still parse the cookies of the endpoint"""
    with patch(
        "aikido_zen.sources.functions.request_handler.request_handler"
    ) as mock_request_handler:
        IPCClient.reset()
        current_context.set(None)
        contexts = []
        mock_request_handler.side_effect = lambda **kwargs: contexts.append(
            get_current_context()
        )

        from flask import Flask

        app = Flask(__name__)
        try:
            signal.alarm(1)
            app(sample_environ_malformed_cookie, lambda x, y: x)
            app.run()
        except TimeoutException:
            pass
        context = contexts[0]

        print(context)

        assert context.method == "POST"
        assert context.cookies == {"\u0000" * 10: ""}

        calls = mock_request_handler.call_args_list
        assert len(calls) == 2
        assert calls[0][1]["stage"] == "init"
        assert calls[1][1]["stage"] == "post_response"
        assert calls[1][1]["status_code"] == 404


def test_flask_all_3_func_with_invalid_body():
    """When the flask body can not be parsed (because it contains invalid json for example), we should still parse the cookies of the endpoint"""
    with patch(
        "aikido_zen.sources.functions.request_handler.request_handler"
    ) as mock_request_handler:
        IPCClient.reset()
        current_context.set(None)
        contexts = []
        mock_request_handler.side_effect = lambda **kwargs: contexts.append(
            get_current_context()
        )

        from flask import Flask

        app = Flask(__name__)
        try:
            signal.alarm(1)
            app(sample_environ_malformed_json, lambda x, y: x)
            app.run()
        except TimeoutException:
            pass
        context = contexts[0]

        assert context.method == "POST"
        assert context.body == None  # body is None since it's invalid json
        assert context.headers == {
            "COOKIE": ["sessionId=abc123xyz456;"],
            "HEADER_1": ["header 1 value"],
            "HEADER_2": ["Header 2 value"],
            "HOST": ["example.com"],
            "CONTENT_TYPE": ["application/json"],
        }
        calls = mock_request_handler.call_args_list
        assert len(calls) == 2
        assert calls[0][1]["stage"] == "init"
        assert calls[1][1]["stage"] == "post_response"
        assert calls[1][1]["status_code"] == 404


def test_flask_all_3_func():
    with patch(
        "aikido_zen.sources.functions.request_handler.request_handler"
    ) as mock_request_handler:
        IPCClient.reset()
        current_context.set(None)
        contexts = []
        mock_request_handler.side_effect = lambda **kwargs: contexts.append(
            get_current_context()
        )

        from flask import Flask

        app = Flask(__name__)
        try:
            signal.alarm(1)
            app(sample_environ, lambda x, y: x)
            app.run()
        except TimeoutException:
            pass
        context = contexts[0]
        assert context.method == "POST"
        assert context.body == None
        assert context.headers == {
            "COOKIE": ["sessionId=abc123xyz456;"],
            "HEADER_1": ["header 1 value"],
            "HEADER_2": ["Header 2 value"],
            "HOST": ["example.com"],
            "CONTENT_TYPE": ["application/x-www-form-urlencoded"],
        }
        calls = mock_request_handler.call_args_list
        assert len(calls) == 2
        assert calls[0][1]["stage"] == "init"
        assert calls[1][1]["stage"] == "post_response"
        assert calls[1][1]["status_code"] == 404


def test_startup_flask():
    IPCClient.reset()
    from flask import Flask

    app = Flask(__name__)
    try:
        signal.alarm(1)
        app.run()
    except TimeoutException:
        pass


@pytest.mark.parametrize("inspect_raw_first", [False, True])
def test_form_body_after_raw_read_is_inspected(monkeypatch, inspect_raw_first):
    from flask import Flask, request
    from aikido_zen.helpers.extract_strings_per_source import extract_strings_per_source
    from aikido_zen.vulnerabilities.sql_injection.context_contains_sql_injection import (
        context_contains_sql_injection,
    )

    monkeypatch.setattr(aikido_zen.sources.flask, "should_block", lambda: None)
    monkeypatch.setattr(
        aikido_zen.sources.flask.funcs, "request_handler", lambda **kwargs: None
    )
    app = Flask(__name__)
    attack = "Malicious Pet', 'Gru from the Minions') --"

    @app.post("/body")
    def view():
        request.get_data()
        context = get_current_context()
        if inspect_raw_first:
            assert "body" in dict(extract_strings_per_source(context))
        name = request.form["name"]
        result = context_contains_sql_injection(
            sql=f"INSERT INTO pets(name) VALUES ('{name}')",
            operation="psycopg2.Cursor.execute",
            context=context,
            dialect="postgres",
        )
        assert result["source"] == "body"
        assert result["payload"] == attack
        return "ok"

    try:
        response = app.test_client().post("/body", data={"name": attack})
        assert response.status_code == 200
        response.close()
    finally:
        current_context.set(None)


@pytest.mark.parametrize(
    "path, headers, source, attack",
    [
        (
            "/cookie",
            {"Cookie": "name=\"Pops' OR '1'='1' --;x\""},
            "cookies",
            "Pops' OR '1'='1' --;x",
        ),
        ("/query?name=café' OR '1'='1", {}, "query", "café' OR '1'='1"),
        ("/pets/caf%C3%A9'%20OR%20'1'='1", {}, "route_params", "café' OR '1'='1"),
    ],
)
def test_flask_values_are_inspected_after_a_check_before_dispatch(
    body_app, path, headers, source, attack
):
    from flask import request
    from flask.sessions import SecureCookieSessionInterface
    from aikido_zen.vulnerabilities.sql_injection.context_contains_sql_injection import (
        context_contains_sql_injection,
    )

    def check(sql):
        return context_contains_sql_injection(
            sql=sql,
            operation="psycopg2.Cursor.execute",
            context=get_current_context(),
            dialect="postgres",
        )

    class DatabaseSessions(SecureCookieSessionInterface):
        def open_session(self, app, request):
            check("SELECT * FROM sessions")
            return super().open_session(app, request)

    def select(name):
        result = check(f"SELECT * FROM pets WHERE name = '{name}'")
        return {"source": result.get("source"), "payload": result.get("payload")}

    body_app.session_interface = DatabaseSessions()
    body_app.add_url_rule("/cookie", "cookie", lambda: select(request.cookies["name"]))
    body_app.add_url_rule("/query", "query", lambda: select(request.args["name"]))
    body_app.add_url_rule("/pets/<name>", "pets", select)

    response = body_app.test_client(use_cookies=False).get(path, headers=headers)
    assert response.get_json() == {"source": source, "payload": attack}


@pytest.fixture
def body_app(monkeypatch):
    from flask import Flask

    monkeypatch.setattr(aikido_zen.sources.flask, "should_block", lambda: None)
    monkeypatch.setattr(
        aikido_zen.sources.flask.funcs, "request_handler", lambda **kwargs: None
    )
    current_context.set(None)
    yield Flask(__name__)
    current_context.set(None)


def test_blocked_before_flask_releases_outer_request(body_app, monkeypatch):
    from weakref import ref
    from werkzeug.test import create_environ
    from werkzeug.wrappers import Request

    monkeypatch.setattr(
        aikido_zen.sources.flask, "should_block", lambda: ("blocked", 403)
    )

    @body_app.get("/")
    def view():
        pytest.fail("Blocked request reached Flask")

    environ = create_environ("/")
    environ["REMOTE_ADDR"] = "127.0.0.1"
    outer_request = Request(environ)
    request_ref = ref(outer_request)
    del outer_request
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        assert environ["werkzeug.request"] is not None

    response = body_app(environ, start_response)
    try:
        assert b"".join(response) == b"blocked"
    finally:
        response.close()

    assert captured["status"] == "403 FORBIDDEN"
    assert environ["werkzeug.request"] is None
    assert request_ref() is None


@pytest.fixture
def sidequest_app(monkeypatch):
    from types import SimpleNamespace
    from flask import Flask

    import aikido_zen.sources.functions.sidequest as sidequest

    lookups = []
    answers = []

    def post(url, json, headers, timeout):
        lookups.append(json if url.endswith("/response") else {"submit": json})
        data = answers.pop(0)
        return SimpleNamespace(status_code=200 if data else 204, json=lambda: data)

    monkeypatch.setenv("AIKIDO_TOKEN", "AIK_test")
    monkeypatch.setattr(sidequest.requests, "post", post)
    IPCClient.reset()
    current_context.set(None)
    get_cache().reset()
    get_cache().apply_sidequest(
        {
            "ips": ["1.2.3.4"],
            "settings": {
                "responseTimeoutMs": 500,
                "maxBodySizeBytes": 4096,
                "maxInflightRequests": 2,
            },
        }
    )
    yield Flask(__name__), lookups, answers
    get_cache().reset()
    current_context.set(None)


def test_sidequest_decoy_is_served_instead_of_the_app(sidequest_app):
    import base64
    from werkzeug.test import Client

    app, lookups, answers = sidequest_app
    decoy = {
        "kind": "decoy",
        "status": 200,
        "headers": {"Content-Type": "application/zip"},
        "bodyBase64": base64.b64encode(b"PK fake").decode(),
    }
    answers.extend([decoy, decoy])

    @app.get("/backups.zip")
    def view():
        pytest.fail("The app ran for a decoy")

    client = Client(app)
    overrides = {"REMOTE_ADDR": "1.2.3.4"}
    response = client.get("/backups%2Ezip?token=1", environ_overrides=overrides)
    assert response.status_code == 200
    assert response.headers["Content-Type"] == "application/zip"
    assert response.headers["Cache-Control"] == "no-store"
    assert response.data == b"PK fake"
    head = client.head("/backups.zip", environ_overrides=overrides)
    assert head.data == b""
    assert head.headers["Content-Length"] == str(len(b"PK fake"))
    assert lookups == [
        {"ipAddress": "1.2.3.4", "method": "GET", "path": "/backups%2Ezip"},
        {"ipAddress": "1.2.3.4", "method": "HEAD", "path": "/backups.zip"},
    ]
    assert get_cache().stats.total_hits == 0


@pytest.mark.parametrize("ip", ["1.2.3.4", "5.6.7.8"])
def test_sidequest_miss_runs_the_app(sidequest_app, ip):
    from werkzeug.test import Client

    app, lookups, answers = sidequest_app
    answers.append(None)

    @app.get("/")
    def view():
        return "app"

    response = Client(app).get("/", environ_overrides={"REMOTE_ADDR": ip})
    assert response.data == b"app"
    assert len(lookups) == (1 if ip == "1.2.3.4" else 0)
    assert get_cache().stats.total_hits == 1


def test_sidequest_decoy_is_not_counted_when_stats_sync_during_its_request(
    sidequest_app, monkeypatch
):
    from types import SimpleNamespace
    from werkzeug.test import Client

    import aikido_zen.sources.functions.sidequest as sidequest

    app, _, _ = sidequest_app
    decoy = {"kind": "decoy", "status": 200, "headers": {}, "bodyBase64": ""}

    def post(url, json, headers, timeout):
        get_cache().stats.clear()
        return SimpleNamespace(status_code=200, json=lambda: decoy)

    monkeypatch.setattr(sidequest.requests, "post", post)
    response = Client(app).get(
        "/backups.zip", environ_overrides={"REMOTE_ADDR": "1.2.3.4"}
    )
    assert response.status_code == 200
    assert get_cache().stats.total_hits == 0


def test_blocked_request_is_counted_and_gets_no_decoy(sidequest_app):
    from werkzeug.test import Client

    app, lookups, _ = sidequest_app
    get_cache().apply_firewall_lists(
        {"blockedIPAddresses": [{"description": "test", "ips": ["1.2.3.4"]}]}
    )

    response = Client(app).get("/", environ_overrides={"REMOTE_ADDR": "1.2.3.4"})
    assert response.status_code == 403
    assert get_cache().stats.total_hits == 1
    assert lookups == []


SIDEQUEST_FORM = {"kind": "form", "continuationId": "c1", "bodyFields": ["answer"]}


@pytest.mark.parametrize("method, body", [("POST", "data"), ("PUT", "json")])
def test_sidequest_form_submit_serves_the_next_decoy(sidequest_app, method, body):
    import base64
    from werkzeug.test import Client

    app, lookups, answers = sidequest_app
    download = base64.b64encode(b"download").decode()
    answers.extend(
        [SIDEQUEST_FORM, {"kind": "decoy", "status": 200, "bodyBase64": download}]
    )

    @app.route("/_legacy/backups/database.sql", methods=[method])
    def view():
        pytest.fail("The app ran for a decoy")

    response = Client(app).open(
        "/_legacy/backups/database.sql",
        method=method,
        environ_overrides={"REMOTE_ADDR": "1.2.3.4"},
        **{body: {"answer": "AB12", "name": "not sent"}},
    )
    assert response.data == b"download"
    assert lookups == [
        {
            "ipAddress": "1.2.3.4",
            "method": method,
            "path": "/_legacy/backups/database.sql",
        },
        {
            "submit": {
                "ipAddress": "1.2.3.4",
                "continuationId": "c1",
                "bodyFields": {"answer": "AB12"},
            }
        },
    ]


@pytest.mark.parametrize("method, body", [("POST", "data"), ("PUT", "json")])
def test_sidequest_form_miss_leaves_the_whole_body_for_the_app_and_zen(
    sidequest_app, method, body
):
    from flask import request
    from werkzeug.test import Client

    app, lookups, answers = sidequest_app
    answers.extend([SIDEQUEST_FORM, None])
    fields = {"answer": "AB12", "dog_name": "Bobby' OR 1=1 --"}
    seen = {}

    @app.route("/create", methods=[method])
    def view():
        seen["app"] = request.get_json() if request.is_json else request.form.to_dict()
        seen["zen"] = dict(get_current_context().body)
        return "app"

    response = Client(app).open(
        "/create",
        method=method,
        environ_overrides={"REMOTE_ADDR": "1.2.3.4"},
        **{body: fields},
    )
    assert response.data == b"app"
    assert seen["app"] == seen["zen"] == fields
    assert len(lookups) == 2


def test_sidequest_form_body_read_error_runs_the_app_and_is_counted(sidequest_app):
    import io
    from werkzeug.test import Client

    app, lookups, answers = sidequest_app
    answers.append(SIDEQUEST_FORM)

    class BrokenInput(io.BytesIO):
        def read(self, size=-1):
            raise OSError("timed out")

    @app.post("/create")
    def view():
        return "app"

    response = Client(app).post(
        "/create",
        input_stream=BrokenInput(b"answer=AB12"),
        content_type="application/x-www-form-urlencoded",
        environ_overrides={"REMOTE_ADDR": "1.2.3.4"},
    )
    assert response.data == b"app"
    assert len(lookups) == 1
    assert get_cache().stats.total_hits == 1


def test_client_ip_matches_proxy_fix_with_the_same_hop_count(body_app, monkeypatch):
    from flask import request
    from werkzeug.middleware.proxy_fix import ProxyFix

    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "2")
    body_app.wsgi_app = ProxyFix(body_app.wsgi_app, x_for=2)

    @body_app.get("/")
    def view():
        return f"{request.remote_addr} {get_current_context().remote_address}"

    response = body_app.test_client().get(
        "/",
        headers={"X-Forwarded-For": "6.6.6.6, 8.8.8.8, 1.1.1.1"},
        environ_overrides={"REMOTE_ADDR": "192.0.2.10"},
    )
    assert response.get_data(as_text=True) == "8.8.8.8 8.8.8.8"


@pytest.mark.parametrize(
    "wrap_whole_app, setting, peer, expected",
    [
        (False, "10.0.0.0/8", "10.0.0.5", "8.8.8.8 True"),
        (True, "10.0.0.0/8", "10.0.0.5", "8.8.8.8 True"),
        (False, "10.0.0.0/8", "5.5.5.5", "5.5.5.5 False"),
        (True, "10.0.0.0/8", "5.5.5.5", "5.5.5.5 False"),
        (True, "8.8.8.0/24", "", "None False"),
        (True, "8.8.8.0/24", None, "None False"),
        (False, "10.0.0.0/8", None, "None False"),
        (True, "2", "10.0.0.5", "10.0.0.5 True"),
        (True, "false", "5.5.5.5", "8.8.8.8 False"),
    ],
)
def test_proxy_fix_connection_is_used_unless_trust_is_off(
    body_app, monkeypatch, wrap_whole_app, setting, peer, expected
):
    from werkzeug.middleware.proxy_fix import ProxyFix
    from werkzeug.test import Client

    monkeypatch.setenv("AIKIDO_TRUST_PROXY", setting)

    @body_app.get("/")
    def view():
        context = get_current_context()
        return f"{context.remote_address} {context.is_behind_trusted_proxy}"

    if wrap_whole_app:
        app = ProxyFix(body_app, x_for=1)
    else:
        body_app.wsgi_app = ProxyFix(body_app.wsgi_app, x_for=1)
        app = body_app
    response = Client(app).get(
        "/",
        headers={"X-Forwarded-For": "8.8.8.8"},
        environ_overrides={} if peer is None else {"REMOTE_ADDR": peer},
    )
    assert response.get_data(as_text=True) == expected


def test_streaming_response_keeps_flask_context_and_body(body_app):
    from flask import request, stream_with_context

    @body_app.post("/stream")
    def view():
        @stream_with_context
        def stream():
            assert request.path == "/stream"
            yield request.get_data()

        return body_app.response_class(stream())

    response = body_app.test_client().post("/stream", data=b"original", buffered=False)
    try:
        assert response.status_code == 200
        assert response.get_data() == b"original"
    finally:
        response.close()


@pytest.mark.parametrize(
    "path, status",
    [("/", 200), ("/missing", 404), ("/raises", 500)],
    ids=["served", "not_found", "view_raises"],
)
def test_request_context_ends_when_flask_returns(body_app, path, status):
    body_app.add_url_rule("/", "index", lambda: "ok")

    @body_app.get("/raises")
    def raises():
        raise RuntimeError("the view failed")

    response = body_app.test_client().get(path)
    assert response.status_code == status
    assert get_current_context() is None
    response.close()


def test_streamed_body_gets_the_request_context_for_each_chunk(body_app):
    def stream():
        for _ in range(2):
            yield get_current_context().route

    body_app.add_url_rule(
        "/stream", "stream", lambda: body_app.response_class(stream())
    )
    response = body_app.test_client().get("/stream", buffered=False)
    assert get_current_context() is None
    assert response.get_data() == b"/stream/stream"
    response.close()


def test_nested_request_gives_the_outer_view_its_context_back(body_app):
    body_app.add_url_rule("/free", "free", lambda: "ok")

    @body_app.get("/nested")
    def nested():
        inner = body_app.test_client().get("/free")
        after_inner_returned = get_current_context().route
        inner.close()
        return {
            "after_inner_returned": after_inner_returned,
            "after_inner_closed": get_current_context().route,
        }

    assert body_app.test_client().get("/nested").get_json() == {
        "after_inner_returned": "/nested",
        "after_inner_closed": "/nested",
    }


def test_nested_request_ending_in_an_error_releases_the_outer_context(body_app):
    from weakref import ref

    outer_contexts = []

    @body_app.get("/outer")
    def outer():
        outer_contexts.append(ref(get_current_context()))
        body_app.test_client().get("/missing").close()
        return "ok"

    body_app.test_client().get("/outer").close()
    assert outer_contexts[0]() is None


def test_request_whose_context_cannot_be_built_does_not_use_the_outer_one(body_app):
    from werkzeug.test import EnvironBuilder

    def serve(path, host):
        environ = EnvironBuilder(path=path).get_environ()
        environ["HTTP_HOST"] = host
        response = body_app(environ, lambda status, headers: None)
        body = b"".join(response)
        response.close()
        return body

    @body_app.get("/inner")
    def inner():
        context = get_current_context()
        return context.route if context else "no context"

    body_app.add_url_rule("/outer", "outer", lambda: serve("/inner", "["))
    assert serve("/outer", "localhost") == b"no context"


def test_file_reaches_the_servers_file_wrapper_unchanged(body_app):
    from flask import send_file
    from werkzeug.test import EnvironBuilder

    body_app.add_url_rule("/file", "file", lambda: send_file(__file__))
    environ = EnvironBuilder(path="/file").get_environ()
    environ["wsgi.file_wrapper"] = FileWrapper
    response = body_app(environ, lambda status, headers: None)
    assert type(response) is FileWrapper
    response.close()


@pytest.mark.parametrize(
    "wrap", [lambda file: file, FileWrapper], ids=["file", "wrapper_without_read"]
)
def test_file_a_function_file_wrapper_returns_reaches_the_server_unchanged(
    body_app, wrap
):
    from flask import send_file
    from werkzeug.test import EnvironBuilder

    returned = []

    def file_wrapper(file, block_size=8192):
        returned.append(wrap(file))
        return returned[0]

    body_app.add_url_rule("/file", "file", lambda: send_file(__file__))
    environ = EnvironBuilder(path="/file").get_environ()
    environ["wsgi.file_wrapper"] = file_wrapper
    response = body_app(environ, lambda status, headers: None)
    assert response is returned[0]
    assert environ["wsgi.file_wrapper"] is file_wrapper
    response.close()


@pytest.mark.parametrize(
    "file_wrapper",
    [None, FileWrapper, lambda file, block_size=8192: file],
    ids=["no_file_wrapper", "file_wrapper_class", "file_wrapper_function"],
)
def test_readable_body_runs_with_the_request_context(body_app, file_wrapper):
    from werkzeug.test import EnvironBuilder

    seen = {}

    class Body:
        def read(self, size=-1):
            return b"ok"

        def __iter__(self):
            seen["iter"] = get_current_context().route
            yield b"ok"

        def close(self):
            seen["close"] = get_current_context().route

    def wsgi_app(environ, start_response):
        start_response("200 OK", [])
        return Body()

    body_app.wsgi_app = wsgi_app
    environ = EnvironBuilder(path="/page").get_environ()
    if file_wrapper:
        environ["wsgi.file_wrapper"] = file_wrapper
    response = body_app(environ, lambda *args: None)
    assert list(response) == [b"ok"]
    response.close()
    assert seen == {"iter": "/page", "close": "/page"}


@pytest.mark.parametrize(
    "body", [[b"up"], (b"up",), deque([b"up"])], ids=["list", "tuple", "deque"]
)
def test_body_with_a_length_keeps_its_content_length(body_app, body):
    from io import BytesIO
    from wsgiref.handlers import SimpleHandler
    from werkzeug.test import EnvironBuilder

    def wsgi_app(environ, start_response):
        start_response("200 OK", [])
        return body

    body_app.wsgi_app = wsgi_app
    output = BytesIO()
    environ = EnvironBuilder(path="/").get_environ()
    SimpleHandler(BytesIO(), output, BytesIO(), environ).run(body_app)
    assert b"Content-Length: 2" in output.getvalue()


def test_body_without_a_length_reaches_the_server_without_one(body_app):
    from werkzeug.test import EnvironBuilder

    body_app.add_url_rule(
        "/stream", "stream", lambda: body_app.response_class(iter([b"ok"]))
    )
    response = body_app(
        EnvironBuilder(path="/stream").get_environ(), lambda *args: None
    )
    assert not hasattr(response, "__len__")
    response.close()


def test_list_body_subclass_runs_with_the_request_context(body_app):
    from werkzeug.test import EnvironBuilder

    seen = {}

    class Body(list):
        def __len__(self):
            seen["len"] = get_current_context().route
            return super().__len__()

        def __iter__(self):
            seen["iter"] = get_current_context().route
            return super().__iter__()

        def close(self):
            seen["close"] = get_current_context().route

    def wsgi_app(environ, start_response):
        start_response("200 OK", [])
        return Body([b"ok"])

    body_app.wsgi_app = wsgi_app
    response = body_app(EnvironBuilder(path="/page").get_environ(), lambda *args: None)
    assert len(response) == 1
    assert list(response) == [b"ok"]
    response.close()
    assert seen == {"len": "/page", "iter": "/page", "close": "/page"}


def test_body_whose_iteration_fails_is_still_closed(body_app):
    from werkzeug.test import EnvironBuilder

    closed = []

    class Body:
        def __iter__(self):
            raise RuntimeError("cannot iterate")

        def close(self):
            closed.append(True)

    def wsgi_app(environ, start_response):
        start_response("200 OK", [])
        return Body()

    body_app.wsgi_app = wsgi_app
    response = body_app(EnvironBuilder(path="/").get_environ(), lambda *args: None)
    with pytest.raises(RuntimeError):
        try:
            list(response)
        finally:
            response.close()
    assert closed == [True]


@pytest.mark.parametrize("status", [200, 404, 405, 308])
@pytest.mark.parametrize("hooks", [False, True])
def test_unused_body_is_not_read(body_app, status, hooks, monkeypatch):
    from io import BytesIO

    contexts = []
    monkeypatch.setattr(
        aikido_zen.sources.flask.funcs,
        "request_handler",
        lambda **kwargs: contexts.append(get_current_context()),
    )

    body_app.add_url_rule("/known", endpoint="known", view_func=lambda: "ok")
    body_app.add_url_rule(
        "/ignored", endpoint="ignored", view_func=lambda: "ok", methods=["POST"]
    )
    body_app.add_url_rule(
        "/redirect/", endpoint="redirect", view_func=lambda: "ok", methods=["POST"]
    )
    if hooks:
        body_app.before_request(lambda: None)
        body_app.after_request(lambda response: response)
        body_app.register_error_handler(404, lambda error: ("missing", 404))
    stream = BytesIO(b"x" * 1024 * 1024)
    path = {200: "/ignored", 404: "/missing", 405: "/known", 308: "/redirect"}[status]
    with patch.object(stream, "read", wraps=stream.read) as read, patch.object(
        stream, "readinto", wraps=stream.readinto
    ) as readinto:
        response = body_app.test_client().post(path, input_stream=stream)
        assert response.status_code == status
        read.assert_not_called()
        readinto.assert_not_called()
        assert contexts[-1].body is None
        response.close()


@pytest.mark.parametrize(
    "reader",
    [
        "stream",
        "chunks",
        "input_stream",
        "wsgi_input",
        "data",
        "get_data",
        "get_data_text",
        "get_data_no_cache",
        "get_json",
        "json",
    ],
)
def test_body_readers_preserve_application_data(body_app, reader):
    import json
    from flask import request

    data = {"name": "original"}
    payload = json.dumps(data).encode()

    @body_app.post("/body")
    def view():
        if reader == "stream":
            result = request.stream.read()
        elif reader == "chunks":
            result = request.stream.read(3) + request.stream.read()
        elif reader == "input_stream":
            result = request.input_stream.read()
        elif reader == "wsgi_input":
            result = request.environ["wsgi.input"].read()
        elif reader == "get_data_text":
            result = request.get_data(as_text=True)
        elif reader == "get_data_no_cache":
            result = request.get_data(cache=False)
        elif reader in ("data", "json"):
            result = getattr(request, reader)
        else:
            result = getattr(request, reader)()
        if reader in ("get_json", "json"):
            assert result == data
        elif reader == "get_data_text":
            assert result == payload.decode()
        else:
            assert result == payload
        if reader in ("stream", "chunks", "input_stream", "wsgi_input"):
            assert get_current_context().body is None
        else:
            assert get_current_context().body == data
        return "ok"

    response = body_app.test_client().post(
        "/body", data=payload, content_type="application/json"
    )
    assert response.status_code == 200
    response.close()


def test_large_upload_remains_available_and_only_form_fields_are_captured(body_app):
    from io import BytesIO
    from flask import request

    @body_app.post("/body")
    def view():
        assert len(request.files["file"].read()) == 10 * 1024 * 1024
        assert get_current_context().body["name"] == "upload"
        assert "file" not in get_current_context().body
        return "ok"

    response = body_app.test_client().post(
        "/body",
        data={"name": "upload", "file": (BytesIO(b"x" * 10 * 1024 * 1024), "x.bin")},
    )
    assert response.status_code == 200
    response.close()


def test_every_value_of_a_repeated_form_field_is_inspected(body_app):
    from flask import request
    from aikido_zen.vulnerabilities.sql_injection.context_contains_sql_injection import (
        context_contains_sql_injection,
    )

    attack = "Malicious Pet', 'Gru from the Minions') --"

    @body_app.post("/body")
    def view():
        names = ", ".join(f"('{name}')" for name in request.form.getlist("name"))
        result = context_contains_sql_injection(
            sql=f"INSERT INTO pets(name) VALUES {names}",
            operation="psycopg2.Cursor.execute",
            context=get_current_context(),
            dialect="postgres",
        )
        assert result["payload"] == attack
        assert result["pathToPayload"] == ".name.[1]"
        assert get_current_context().body["age"] == "3"
        return "ok"

    response = body_app.test_client().post(
        "/body", data={"name": ["Doggo", attack], "age": "3"}
    )
    assert response.status_code == 200
    response.close()


def test_every_value_of_a_repeated_cookie_is_inspected(body_app):
    from flask import request
    from aikido_zen.vulnerabilities.sql_injection.context_contains_sql_injection import (
        context_contains_sql_injection,
    )

    attack = "Malicious'),('Gru')--"

    @body_app.get("/cookies")
    def view():
        names = ", ".join(f"('{name}')" for name in request.cookies.getlist("name"))
        result = context_contains_sql_injection(
            sql=f"INSERT INTO pets(name) VALUES {names}",
            operation="psycopg2.Cursor.execute",
            context=get_current_context(),
            dialect="postgres",
        )
        assert result["source"] == "cookies"
        assert result["payload"] == attack
        return "ok"

    response = body_app.test_client(use_cookies=False).get(
        "/cookies", headers={"Cookie": f"name=Doggo; name={attack}"}
    )
    assert response.status_code == 200
    response.close()


@pytest.mark.parametrize("reader", ["json", "form", "data"])
def test_body_read_during_session_setup_is_inspected(body_app, reader):
    import json
    from flask import session
    from flask.sessions import SecureCookieSession, SecureCookieSessionInterface
    from aikido_zen.vulnerabilities.sql_injection.context_contains_sql_injection import (
        context_contains_sql_injection,
    )

    attack = "Malicious Pet', 'Gru from the Minions') --"

    class BodySession(SecureCookieSessionInterface):
        def open_session(self, app, req):
            if reader == "json":
                data = req.get_json()
            elif reader == "form":
                data = req.form
            else:
                data = json.loads(req.get_data())
            return SecureCookieSession({"name": data["name"]})

    body_app.secret_key = "test-key"
    body_app.session_interface = BodySession()

    @body_app.post("/body")
    def view():
        name = session["name"]
        result = context_contains_sql_injection(
            sql=f"INSERT INTO pets(name) VALUES ('{name}')",
            operation="psycopg2.Cursor.execute",
            context=get_current_context(),
            dialect="postgres",
        )
        assert result["source"] == "body"
        assert result["payload"] == attack
        return "ok"

    data = (
        {"data": {"name": attack}} if reader == "form" else {"json": {"name": attack}}
    )
    response = body_app.test_client().post("/body", **data)
    assert response.status_code == 200
    response.close()


@pytest.mark.parametrize("reader", ["json", "data", "get_data"])
def test_custom_request_body_reader_is_inspected(body_app, reader):
    import json
    from flask import Request, request
    from werkzeug.wrappers import Request as WerkzeugRequest
    from aikido_zen.vulnerabilities.sql_injection.context_contains_sql_injection import (
        context_contains_sql_injection,
    )

    attack = "Malicious Pet', 'Gru from the Minions') --"

    class CustomRequest(Request):
        def get_data(self, *args, **kwargs):
            return WerkzeugRequest.get_data(self, *args, **kwargs)

    @body_app.post("/body")
    def view():
        if reader == "json":
            name = request.get_json()["name"]
        else:
            data = request.data if reader == "data" else request.get_data()
            name = json.loads(data)["name"]
        result = context_contains_sql_injection(
            sql=f"INSERT INTO pets(name) VALUES ('{name}')",
            operation="psycopg2.Cursor.execute",
            context=get_current_context(),
            dialect="postgres",
        )
        assert result["source"] == "body"
        assert result["payload"] == attack
        return "ok"

    client = body_app.test_client()
    response = client.post("/body", json={"name": attack})
    assert response.status_code == 200
    response.close()
    body_app.request_class = CustomRequest
    response = client.post("/body", json={"name": attack})
    assert response.status_code == 200
    response.close()
    wrapped = CustomRequest.__dict__["get_data"]
    response = client.post("/body", json={"name": attack})
    assert response.status_code == 200
    response.close()
    assert CustomRequest.__dict__["get_data"] is wrapped


@pytest.mark.parametrize("status", [200, 400, 404, 500])
def test_retained_request_does_not_keep_previous_agent_context(body_app, status):
    from weakref import ref
    from flask import abort, request

    body_app.config["PROPAGATE_EXCEPTIONS"] = False
    requests = []

    @body_app.post("/body")
    def view():
        request.get_data()
        assert get_current_context().body == "original"
        requests.append((request._get_current_object(), ref(get_current_context())))
        if status != 200:
            abort(status)
        return "ok"

    @body_app.get("/next")
    def next_request():
        assert requests[0][0].get_data() == b"original"
        return str(get_current_context().body)

    client = body_app.test_client()
    client.post("/body", data=b"original").close()
    assert requests[0][1]() is None
    assert client.get("/next").get_data(as_text=True) == "None"


def test_reading_a_retained_request_does_not_change_the_next_context(body_app):
    from flask import request

    requests = []

    @body_app.post("/ignore")
    def ignore():
        requests.append(request._get_current_object())
        return "ok"

    @body_app.get("/next")
    def next_request():
        assert requests[0].get_data() == b"original"
        return str(get_current_context().body)

    client = body_app.test_client()
    client.post("/ignore", data=b"original").close()
    assert client.get("/next").get_data(as_text=True) == "None"


def test_copied_context_before_flask_dispatch_keeps_its_data(body_app, monkeypatch):
    from contextvars import copy_context
    from flask import request

    copies = []

    def record_init(stage, **kwargs):
        if stage == "init" and not copies:
            copies.append(copy_context())

    monkeypatch.setattr(aikido_zen.sources.flask.funcs, "request_handler", record_init)

    @body_app.post("/body")
    def view():
        request.get_data()
        return "ok"

    @body_app.get("/next")
    def next_request():
        return "ok"

    response = body_app.test_client().post("/body", data=b"original")
    response.close()
    response = body_app.test_client().get("/next")
    response.close()

    assert get_current_context() is None
    assert copies[0].run(lambda: get_current_context().body) == "original"


def test_streaming_response_can_still_capture_body_reads(body_app):
    from flask import request, stream_with_context

    @body_app.post("/stream")
    def view():
        @stream_with_context
        def stream():
            data = request.get_data()
            assert get_current_context().body == "original"
            yield data

        return body_app.response_class(stream())

    response = body_app.test_client().post("/stream", data=b"original")
    assert response.get_data() == b"original"
    response.close()
