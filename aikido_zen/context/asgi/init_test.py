import pytest
from urllib.parse import parse_qs
from aikido_zen.context import Context as ZenContext
from aikido_zen.context.asgi import REQUEST_KEYS, set_asgi_attributes_on_context
from aikido_zen.test_utils import RecordingDict
from aikido_zen.vulnerabilities.sql_injection.context_contains_sql_injection import (
    context_contains_sql_injection,
)


class Context:
    def __init__(self):
        self.headers = None
        self.cookies = None
        self.method = None
        self.url = None
        self.query = None
        self.remote_address = None


# Scope 1 :
TEST_ASGI_SCOPE_1 = {
    "method": "PUT",
    "headers": [(b"COOKIE", b"a=b; c=d"), (b"header1_test-2", b"testValue2198&")],
    "query_string": b"a=b&b=d",
    "client": ["1.1.1.1"],
    "server": ["192.168.0.1", 443],
    "scheme": "https",
    "root_path": "192.168.0.1",
    "path": "192.168.0.1/a/b/c/d",
}


@pytest.mark.parametrize("custom_header", [None, "X-Client-IP"])
def test_client_ip_reads_every_field_from_the_right(monkeypatch, custom_header):
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "true")
    monkeypatch.delenv("AIKIDO_CLIENT_IP_HEADER", raising=False)
    if custom_header:
        monkeypatch.setenv("AIKIDO_CLIENT_IP_HEADER", custom_header)
    field = (custom_header or "X-Forwarded-For").encode("ascii")
    headers = [
        (field.lower(), b"6.6.6.6, 8.8.8.8"),
        (b"other-header", b"7.7.7.7"),
        (field.upper(), b"10.0.0.2"),
    ]
    scope = dict(TEST_ASGI_SCOPE_1, headers=iter(headers))
    context = Context()
    set_asgi_attributes_on_context(context, scope)
    assert context.remote_address == "8.8.8.8"


def test_client_ip_ignores_a_field_with_underscores(monkeypatch):
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "true")
    monkeypatch.delenv("AIKIDO_CLIENT_IP_HEADER", raising=False)
    headers = [(b"x-forwarded-for", b"8.8.8.8"), (b"x_forwarded_for", b"6.6.6.6")]
    scope = dict(TEST_ASGI_SCOPE_1, headers=headers)
    context = Context()
    set_asgi_attributes_on_context(context, scope)
    assert context.remote_address == "8.8.8.8"


def test_hop_count_reads_every_field_once(monkeypatch):
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "3")
    monkeypatch.delenv("AIKIDO_CLIENT_IP_HEADER", raising=False)
    headers = [
        (b"x-forwarded-for", b"192.0.2.9"),
        (b"x-forwarded-for", "café, 192.0.2.1".encode("utf-8")),
    ]
    scope = dict(TEST_ASGI_SCOPE_1, headers=headers)
    context = Context()
    set_asgi_attributes_on_context(context, scope)
    assert context.remote_address == "192.0.2.9"


@pytest.mark.parametrize(
    "setting, client_ip, trusted",
    [("1.1.1.0/24", "8.8.8.8", True), ("9.9.9.0/24", "1.1.1.1", False)],
)
def test_proxy_ranges_trust_only_a_listed_connection(
    monkeypatch, setting, client_ip, trusted
):
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", setting)
    monkeypatch.delenv("AIKIDO_CLIENT_IP_HEADER", raising=False)
    scope = dict(TEST_ASGI_SCOPE_1, headers=[(b"x-forwarded-for", b"8.8.8.8")])
    context = Context()
    set_asgi_attributes_on_context(context, scope)
    assert context.remote_address == client_ip
    assert context.is_behind_trusted_proxy == trusted


@pytest.mark.parametrize(
    "scope",
    [
        dict(TEST_ASGI_SCOPE_1, client=None),
        {k: v for k, v in TEST_ASGI_SCOPE_1.items() if k != "client"},
    ],
    ids=["client is None", "no client key"],
)
def test_proxy_ranges_do_not_trust_an_unknown_client(monkeypatch, scope):
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "10.0.0.0/8")
    monkeypatch.delenv("AIKIDO_CLIENT_IP_HEADER", raising=False)
    scope = dict(scope, headers=[(b"x-forwarded-for", b"8.8.8.8")])
    context = Context()
    set_asgi_attributes_on_context(context, scope)
    assert context.remote_address is None
    assert context.is_behind_trusted_proxy is False


def test_asgi_scope_1():
    context1 = Context()
    set_asgi_attributes_on_context(context1, TEST_ASGI_SCOPE_1)
    assert context1.method == "PUT"
    assert context1.remote_address == "1.1.1.1"
    assert context1.query == {"a": ["b"], "b": ["d"]}
    assert context1.headers == {
        "COOKIE": ["a=b; c=d"],
        "HEADER1_TEST_2": ["testValue2198&"],
    }
    assert context1.cookies == {"a": "b", "c": "d"}
    assert context1.url == "https://192.168.0.1:443/a/b/c/d"


# Scope 2 :
TEST_ASGI_SCOPE_2 = {
    "method": "GET",
    "headers": [(b"COOKIE", b"x=y; z=w"), (b"header2_test-1", b"anotherValue")],
    "query_string": b"x=y&z=w",
    "client": ["2.2.2.2"],
    "server": ["192.168.0.2", 80],
    "scheme": "http",
    "root_path": "",
    "path": "/path/to/resource",
}


def test_asgi_scope_2():
    context2 = Context()
    set_asgi_attributes_on_context(context2, TEST_ASGI_SCOPE_2)
    assert context2.method == "GET"
    assert context2.remote_address == "2.2.2.2"
    assert context2.query == {"x": ["y"], "z": ["w"]}
    assert context2.headers == {
        "COOKIE": ["x=y; z=w"],
        "HEADER2_TEST_1": ["anotherValue"],
    }
    assert context2.cookies == {"x": "y", "z": "w"}
    assert context2.url == "http://192.168.0.2:80/path/to/resource"


# Scope 3 :
TEST_ASGI_SCOPE_3 = {
    "method": "POST",
    "headers": [(b"COOKIE", b"session=abc123"), (b"header3_test-3", b"postValue")],
    "query_string": b"key1=value1&key2=value2",
    "client": ["3.3.3.3"],
    "server": ["192.168.0.3", 8080],
    "scheme": "http",
    "root_path": "/api",
    "path": "/api/v1/resource",
}


def test_asgi_scope_3():
    context3 = Context()
    set_asgi_attributes_on_context(context3, TEST_ASGI_SCOPE_3)
    assert context3.method == "POST"
    assert context3.remote_address == "3.3.3.3"
    assert context3.query == {"key1": ["value1"], "key2": ["value2"]}
    assert context3.headers == {
        "COOKIE": ["session=abc123"],
        "HEADER3_TEST_3": ["postValue"],
    }
    assert context3.cookies == {"session": "abc123"}
    assert context3.url == "http://192.168.0.3:8080/v1/resource"


# Scope 4 :
TEST_ASGI_SCOPE_4 = {
    "method": "DELETE",
    "headers": [(b"header4_test-4", b"deleteValue")],
    "query_string": b"",
    "client": ["4.4.4.4"],
    "server": ["192.168.0.4", 443],
    "scheme": "https",
    "root_path": "/secure",
    "path": "/secure/resource/123",
}


def test_asgi_scope_4():
    context4 = Context()
    set_asgi_attributes_on_context(context4, TEST_ASGI_SCOPE_4)
    assert context4.method == "DELETE"
    assert context4.remote_address == "4.4.4.4"
    assert context4.query == {}
    assert context4.headers == {
        "HEADER4_TEST_4": ["deleteValue"],
    }
    assert context4.cookies == {}  # No cookies in this scope
    assert context4.url == "https://192.168.0.4:443/resource/123"


# Scope 4 :
TEST_ASGI_SCOPE_MULTIPLE_HEADER_VALUES = {
    "method": "DELETE",
    "headers": [
        (b"header-key", b"value1"),
        (b"header-key", b"value2"),
        (b"header-key", b"value3"),
    ],
    "query_string": b"",
    "client": ["4.4.4.4"],
    "server": ["192.168.0.4", 443],
    "scheme": "https",
    "root_path": "/secure",
    "path": "/secure/resource/123",
}


def test_asgi_scope_multiple_header_values():
    context4 = Context()
    set_asgi_attributes_on_context(context4, TEST_ASGI_SCOPE_MULTIPLE_HEADER_VALUES)
    assert context4.method == "DELETE"
    assert context4.remote_address == "4.4.4.4"
    assert context4.query == {}
    assert context4.headers == {
        "HEADER_KEY": ["value1", "value2", "value3"],
    }
    assert context4.cookies == {}  # No cookies in this scope
    assert context4.url == "https://192.168.0.4:443/resource/123"


# Scope with invalid UTF-8 in a header and in the raw query string :
TEST_ASGI_SCOPE_INVALID_UTF8 = {
    "method": "GET",
    "headers": [
        (b"COOKIE", b"session=abc123"),
        (b"x-custom-header", b"\xff' OR 1=1 --"),
    ],
    "query_string": b"q=\xff' OR 1=1 --&b=d",
    "client": ["5.5.5.5"],
    "server": ["192.168.0.5", 80],
    "scheme": "http",
    "root_path": "",
    "path": "/search",
}


def test_asgi_scope_invalid_utf8():
    context5 = Context()
    set_asgi_attributes_on_context(context5, TEST_ASGI_SCOPE_INVALID_UTF8)
    assert context5.method == "GET"
    assert context5.remote_address == "5.5.5.5"
    assert context5.query == {"q": ["\ufffd' OR 1=1 --"], "b": ["d"]}
    assert context5.headers == {
        "COOKIE": ["session=abc123"],
        "X_CUSTOM_HEADER": ["\xff' OR 1=1 --"],
    }
    assert context5.cookies == {"session": "abc123"}
    assert context5.url == "http://192.168.0.5:80/search"


def test_sql_injection_in_a_cookie_next_to_a_rejected_cookie_is_detected():
    payload = "1' OR '1'='1"
    scope = {
        "type": "http",
        "method": "GET",
        "headers": [(b"cookie", f"id={payload}; ,2=2".encode())],
        "query_string": b"",
        "client": ["6.6.6.6"],
        "server": ["192.168.0.6", 80],
        "scheme": "http",
        "root_path": "",
        "path": "/users",
    }
    context = ZenContext(req=scope, source="starlette")
    query = f"SELECT * FROM users WHERE id = '{payload}'"
    assert context.cookies == {"id": payload, ",2": "2"}
    assert context_contains_sql_injection(query, "select", context, "sqlite")


def test_sql_injection_in_an_earlier_cookie_header_is_detected():
    payload = "1' OR '1'='1"
    scope = {
        "type": "http",
        "method": "GET",
        "headers": [
            (b"cookie", f"id={payload}".encode()),
            (b"cookie", b"sid=abc"),
        ],
        "query_string": b"",
        "client": ["6.6.6.6"],
        "server": ["192.168.0.6", 80],
        "scheme": "http",
        "root_path": "",
        "path": "/users",
    }
    context = ZenContext(req=scope, source="starlette")
    query = f"SELECT * FROM users WHERE id = '{payload}'"
    assert context.cookies == {"id": payload, "sid": "abc"}
    assert context_contains_sql_injection(query, "select", context, "sqlite")


@pytest.mark.parametrize(
    "cookie_headers, app_value",
    [
        ([b"id=1' OR '1'='1; id=1"], "1' OR '1'='1"),
        ([b"id=1; id=1' OR '1'='1"], "1' OR '1'='1"),
        ([b"id=1' OR '1'='1", b"id=1"], "1' OR '1'='1"),
        ([b"id=1", b"id=1' OR '1'='1"], "1' OR '1'='1"),
        (["id=café' OR '1'='1".encode()], "café' OR '1'='1"),
        (["id=café' OR '1'='1".encode()], "cafÃ©' OR '1'='1"),
    ],
)
def test_sql_injection_in_any_cookie_value_the_app_can_read_is_detected(
    cookie_headers, app_value
):
    scope = {
        "type": "http",
        "method": "GET",
        "headers": [(b"cookie", value) for value in cookie_headers],
        "query_string": b"",
        "client": ["6.6.6.6"],
        "server": ["192.168.0.6", 80],
        "scheme": "http",
        "root_path": "",
        "path": "/users",
    }
    context = ZenContext(req=scope, source="starlette")
    query = f"SELECT * FROM users WHERE id = '{app_value}'"
    assert context_contains_sql_injection(query, "select", context, "sqlite")
    assert not context_contains_sql_injection(
        "SELECT * FROM users WHERE id = '1'", "select", context, "sqlite"
    )


def test_valid_utf8_query_matches_strict_decode():
    raw = "q=café' OR 1=1 --&b=d".encode("utf-8")
    scope = {
        "method": "GET",
        "headers": [],
        "query_string": raw,
        "client": ["5.5.5.5"],
        "server": ["192.168.0.5", 80],
        "scheme": "http",
        "root_path": "",
        "path": "/search",
    }
    context = Context()
    set_asgi_attributes_on_context(context, scope)
    assert context.query == parse_qs(raw.decode("utf-8"))


def test_request_keys_cover_every_key_the_parser_reads():
    scope = RecordingDict(TEST_ASGI_SCOPE_1)
    set_asgi_attributes_on_context(Context(), scope)
    assert scope.read <= REQUEST_KEYS
