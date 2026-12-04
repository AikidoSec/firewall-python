import pytest
import pickle
import json
from aikido_zen.context import Context, get_current_context, current_context
from aikido_zen.vulnerabilities.sql_injection.context_contains_sql_injection import (
    context_contains_sql_injection,
)

LEVELS_TOO_DEEP_TO_PARSE = 1_000_000

basic_wsgi_req = {
    "REQUEST_METHOD": "GET",
    "HTTP_HEADER_1": "header 1 value",
    "HTTP_HEADER_2": "Header 2 value",
    "RANDOM_VALUE": "Random value",
    "HTTP_COOKIE": "sessionId=abc123xyz456;",
    "wsgi.url_scheme": "http",
    "HTTP_HOST": "localhost:8080",
    "PATH_INFO": "/hello",
    "QUERY_STRING": "user=JohnDoe&age=30&age=35",
    "CONTENT_TYPE": "application/json",
    "REMOTE_ADDR": "198.51.100.23",
    "HTTP_USER_AGENT": "Mozilla/5.0",
}

basic_asgi_scope = {
    "type": "http",
    "method": "GET",
    "headers": [],
    "query_string": b"",
    "client": ("1.1.1.1", 0),
    "server": ("localhost", 80),
    "scheme": "http",
    "path": "/",
}


@pytest.fixture(autouse=True)
def run_around_tests():
    yield
    # Make sure to reset context after every test so it does not
    # interfere with other tests
    current_context.set(None)


def test_get_current_context_no_context():
    # Test get_current_context() when no context is set
    assert get_current_context() is None


def test_wsgi_context_1():
    wsgi_request = {
        "REQUEST_METHOD": "POST",
        "HTTP_HEADER_1": "header 1 value",
        "HTTP_HEADER_2": "Header 2 value",
        "RANDOM_VALUE": "Random value",
        "HTTP_COOKIE": "sessionId=abc123xyz456;",
        "wsgi.url_scheme": "https",
        "HTTP_HOST": "example.com",
        "PATH_INFO": "/hello",
        "QUERY_STRING": "user=JohnDoe&age=30&age=35",
        "CONTENT_TYPE": "application/x-www-form-urlencoded",
        "REMOTE_ADDR": "198.51.100.23",
    }
    context = Context(req=wsgi_request, body=123, source="django")
    assert context.__dict__ == {
        "source": "django",
        "method": "POST",
        "headers": {
            "HEADER_1": ["header 1 value"],
            "HEADER_2": ["Header 2 value"],
            "COOKIE": ["sessionId=abc123xyz456;"],
            "HOST": ["example.com"],
            "CONTENT_TYPE": ["application/x-www-form-urlencoded"],
        },
        "cookies": {"sessionId": "abc123xyz456"},
        "url": "https://example.com/hello",
        "query": {"user": ["JohnDoe"], "age": ["30", "35"]},
        "body": 123,
        "route": "/hello",
        "subdomains": [],
        "user": None,
        "rate_limit_group": None,
        "remote_address": "198.51.100.23",
        "is_behind_trusted_proxy": True,
        "parsed_userinput": {},
        "xml": {},
        "outgoing_req_redirects": [],
        "executed_middleware": False,
        "tracked_events": 0,
        "tracked_events_limit_warning_logged": False,
        "route_params": [],
        "protection_forced_off": None,
        "request_values": {
            k: v for k, v in wsgi_request.items() if k != "RANDOM_VALUE"
        },
    }
    assert context.get_user_agent() is None


def test_wsgi_context_2():
    context = Context(req=basic_wsgi_req, body={"test": True}, source="flask")
    assert context.__dict__ == {
        "source": "flask",
        "method": "GET",
        "headers": {
            "HEADER_1": ["header 1 value"],
            "HEADER_2": ["Header 2 value"],
            "COOKIE": ["sessionId=abc123xyz456;"],
            "HOST": ["localhost:8080"],
            "CONTENT_TYPE": ["application/json"],
            "USER_AGENT": ["Mozilla/5.0"],
        },
        "cookies": {"sessionId": "abc123xyz456"},
        "url": "http://localhost:8080/hello",
        "query": {"user": ["JohnDoe"], "age": ["30", "35"]},
        "body": {"test": True},
        "route": "/hello",
        "subdomains": [],
        "user": None,
        "rate_limit_group": None,
        "remote_address": "198.51.100.23",
        "is_behind_trusted_proxy": True,
        "parsed_userinput": {},
        "xml": {},
        "outgoing_req_redirects": [],
        "executed_middleware": False,
        "tracked_events": 0,
        "tracked_events_limit_warning_logged": False,
        "route_params": [],
        "protection_forced_off": None,
        "request_values": {
            k: v for k, v in basic_wsgi_req.items() if k != "RANDOM_VALUE"
        },
    }
    assert context.get_user_agent() == "Mozilla/5.0"


def test_set_as_current_context(mocker):
    # Test set_as_current_context() method
    context = Context(req=basic_wsgi_req, body=12, source="flask")
    context.set_as_current_context()
    assert get_current_context() == context


def test_get_current_context_with_context(mocker):
    # Test get_current_context() when a context is set
    context = Context(req=basic_wsgi_req, body=456, source="flask")
    context.set_as_current_context()
    assert get_current_context() == context


def test_context_is_picklable(mocker):
    context = Context(req=basic_wsgi_req, body=123, source="flask")
    pickled_obj = pickle.dumps(context)
    unpickled_obj = pickle.loads(pickled_obj)
    assert unpickled_obj.source == "flask"
    assert unpickled_obj.method == "GET"
    assert unpickled_obj.remote_address == "198.51.100.23"
    assert unpickled_obj.url == "http://localhost:8080/hello"
    assert unpickled_obj.body == 123
    assert unpickled_obj.headers == {
        "HEADER_1": ["header 1 value"],
        "HEADER_2": ["Header 2 value"],
        "COOKIE": ["sessionId=abc123xyz456;"],
        "HOST": ["localhost:8080"],
        "CONTENT_TYPE": ["application/json"],
        "USER_AGENT": ["Mozilla/5.0"],
    }
    assert unpickled_obj.query == {"user": ["JohnDoe"], "age": ["30", "35"]}
    assert unpickled_obj.cookies == {"sessionId": "abc123xyz456"}
    assert unpickled_obj.is_behind_trusted_proxy is True


def test_context_pickled_without_trusted_proxy_flag_can_be_pickled_again():
    context = Context(req=basic_wsgi_req, body=123, source="flask")
    context_obj = context.__reduce__()[1][0]
    del context_obj["is_behind_trusted_proxy"]
    old_context = Context(context_obj=context_obj)
    unpickled_obj = pickle.loads(pickle.dumps(old_context))
    assert unpickled_obj.is_behind_trusted_proxy is False
    assert unpickled_obj.remote_address == "198.51.100.23"


def test_set_valid_dict():
    valid_body = {"key": "value"}
    context = Context(req=basic_wsgi_req, body=valid_body, source="flask")
    assert context.body == valid_body


def test_set_valid_list():
    valid_body = [1, 2, 3]
    context = Context(req=basic_wsgi_req, body=valid_body, source="flask")
    assert context.body == valid_body


def test_set_valid_string():
    valid_body = "This is a valid string"
    context = Context(req=basic_wsgi_req, body=valid_body, source="flask")
    assert context.body == valid_body


def test_set_empty_byte_string():
    invalid_body = b""
    context = Context(req=basic_wsgi_req, body=invalid_body, source="flask")
    assert context.body is None


def test_set_normal_byte_string():
    body = b"Hello World!"
    context = Context(req=basic_wsgi_req, body=body, source="flask")
    assert context.body == "Hello World!"


def test_set_byte_string_wrong_encoding():
    body = "hello world! 😊".encode("utf-16")  # UTF-16 bytes are not valid UTF-8
    context = Context(req=basic_wsgi_req, body=body, source="flask")
    # Invalid bytes are replaced with � so the body is still scannable.
    assert context.body == body.decode("utf-8", errors="replace")


def test_set_none():
    context = Context(req=basic_wsgi_req, body=None, source="flask")
    assert context.body is None


def test_set_valid_nested_json_string():
    context = Context(req=basic_wsgi_req, body=None, source="flask")
    context.set_body('{"key": {"nested_key": "nested_value"}}')
    assert context.body == {"key": {"nested_key": "nested_value"}}


def test_set_invalid_json_with_unmatched_quotes():
    context = Context(req=basic_wsgi_req, body=None, source="flask")

    context.set_body('{"key": "value\'s}')
    assert context.body == '{"key": "value\'s}'  # Should remain as string


def test_set_valid_json_with_array():
    context = Context(req=basic_wsgi_req, body=None, source="flask")

    context.set_body('{"key": [1, 2, 3]}')
    assert context.body == {"key": [1, 2, 3]}


def test_set_valid_json_with_spaces():
    context = Context(req=basic_wsgi_req, body=None, source="flask")

    context.set_body('               {"key": [1, 2, 3]}         ')
    assert context.body == {"key": [1, 2, 3]}


def test_valid_json_string_with_newlines():
    context = Context(req=basic_wsgi_req, body=None, source="flask")

    context.set_body('\r\n\r\n"hello"\r\n\r\n')
    assert context.body == "hello"


def test_valid_json_string_with_spaces():
    context = Context(req=basic_wsgi_req, body=None, source="flask")

    context.set_body('"                    hello              "')
    assert context.body == "                    hello              "


def test_set_valid_json_with_newlines():
    context = Context(req=basic_wsgi_req, body=None, source="flask")

    context.set_body('\r\n\r\n{"key": [1, 2, 3]}\r\n\r\n')
    assert context.body == {"key": [1, 2, 3]}


def test_set_valid_json_with_spaces_and_array():
    context = Context(req=basic_wsgi_req, body=None, source="flask")

    context.set_body("               [1, 2, 3]         ")
    assert context.body == [1, 2, 3]
    context.set_body("               (1, 2, 3)         ")
    assert context.body == "               (1, 2, 3)         "


def test_set_valid_json_with_spaces_and_array_bytes():
    context = Context(req=basic_wsgi_req, body=None, source="flask")

    context.set_body(b"               [1, 2, 3]         ")
    assert context.body == [1, 2, 3]
    context.set_body(b"               (1, 2, 3)         ")
    assert context.body == "               (1, 2, 3)         "


def test_set_valid_json_with_complex_array():
    context = Context(req=basic_wsgi_req, body=None, source="flask")

    context.set_body(
        '               [{"hello": "world", "one": 123}, 2, "hiya"]         '
    )
    assert context.body == [{"hello": "world", "one": 123}, 2, "hiya"]


def test_set_valid_json_with_complex_array_bytes():
    context = Context(req=basic_wsgi_req, body=None, source="flask")

    context.set_body(
        b'               [{"hello": "world", "one": 123}, 2, "hiya"]         '
    )
    assert context.body == [{"hello": "world", "one": 123}, 2, "hiya"]


def test_empty_string_becomes_none():
    context = Context(req=basic_wsgi_req, body=None, source="flask")

    context.set_body("")
    assert context.body is None


def test_set_valid_json_with_special_characters():
    context = Context(req=basic_wsgi_req, body=None, source="flask")
    context.set_body('{"key": "value with special characters !@#$%^&*()"}')
    assert context.body == {"key": "value with special characters !@#$%^&*()"}


def test_set_valid_json_with_special_characters_bytes():
    context = Context(req=basic_wsgi_req, body=None, source="flask")
    context.set_body(b'{"key": "value with special characters !@#$%^&*()"}')
    assert context.body == {"key": "value with special characters !@#$%^&*()"}


def test_set_protection_forced_off():
    context = Context(req=basic_wsgi_req, body=None, source="flask")
    context.set_force_protection_off(True)
    assert context.protection_forced_off is True
    context.set_force_protection_off(False)
    assert context.protection_forced_off is False
    context.set_force_protection_off(None)
    assert context.protection_forced_off is None


def test_set_bytes_with_invalid_utf8_prefix():
    # Regression: AIKIDO-5RDTZW1V — a single invalid UTF-8 byte (e.g. \xff) prepended
    # to a path traversal payload must not bypass detection.  The body must be decoded
    # with errors="replace" so the traversal string remains visible to sinks.
    body = b"\xff/../../../../../etc/passwd"
    context = Context(req=basic_wsgi_req, body=body, source="flask")
    assert isinstance(context.body, str)
    assert "/../../../../../etc/passwd" in context.body


def test_set_bytes_json_with_surrogate_bytes():
    # Regression: AIKIDO-B3YABOSP — surrogate bytes embedded in a JSON body must not
    # bypass detection.  json.loads(bytes) uses surrogatepass internally, so the dict
    # is parsed and the attack payload (e.g. {"$regex": ".*"}) is visible.
    body = b'{"username": {"$regex": ".*"}, "bypass": "\xed\xa0\x80"}'
    context = Context(req=basic_wsgi_req, body=body, source="flask")
    assert isinstance(context.body, dict)
    assert context.body.get("username") == {"$regex": ".*"}


@pytest.mark.parametrize("opening", [b"[", b'{"a":'], ids=["list", "object"])
def test_set_bytes_with_json_prefix_too_deep_to_parse(opening):
    body = opening * LEVELS_TOO_DEEP_TO_PARSE + b"1' OR 1=1 -- "
    context = Context(req=basic_wsgi_req, body=body, source="flask")
    assert isinstance(context.body, str)
    assert context.body.endswith("1' OR 1=1 -- ")


def test_update_request_reads_a_changed_value_again():
    environ = dict(basic_wsgi_req)
    context = Context(req=environ, source="flask")
    context.user = {"id": "1"}
    context.parsed_userinput = {"query": "cached"}
    environ["REMOTE_ADDR"] = "9.9.9.9"
    environ["HTTP_USER_AGENT"] = "rewritten"
    context.update_request(environ)
    assert context.remote_address == "9.9.9.9"
    assert context.get_user_agent() == "rewritten"
    assert context.user == {"id": "1"}
    assert context.parsed_userinput == {}


@pytest.mark.parametrize(
    "source, req, change",
    [
        ("flask", basic_wsgi_req, {"RANDOM_VALUE": "changed", "CSRF_COOKIE": "secret"}),
        ("starlette", basic_asgi_scope, {"app": "set by Starlette"}),
        (
            "starlette",
            dict(basic_asgi_scope, headers=[[b"user-agent", b"ua"]]),
            {"headers": [(b"user-agent", b"ua")]},
        ),
    ],
)
def test_update_request_ignores_keys_the_parser_does_not_read(source, req, change):
    req = dict(req)
    context = Context(req=req, source=source)
    context.parsed_userinput = {"query": "cached"}
    req.update(change)
    context.update_request(req)
    assert context.parsed_userinput == {"query": "cached"}


def test_update_request_reads_asgi_headers_changed_in_place():
    scope = dict(basic_asgi_scope, headers=[])
    context = Context(req=scope, source="starlette")
    scope["headers"].append((b"user-agent", b"new"))
    context.update_request(scope)
    assert context.get_user_agent() == "new"


def test_update_request_reads_an_asgi_header_list_pair_changed_in_place():
    scope = dict(basic_asgi_scope, headers=[[b"user-agent", b"old"]])
    context = Context(req=scope, source="starlette")
    scope["headers"][0][1] = b"new"
    context.update_request(scope)
    assert context.get_user_agent() == "new"


def test_update_request_reads_an_asgi_client_list_changed_in_place():
    scope = dict(basic_asgi_scope, client=["1.1.1.1", 0])
    context = Context(req=scope, source="starlette")
    scope["client"][0] = "9.9.9.9"
    context.update_request(scope)
    assert context.remote_address == "9.9.9.9"


@pytest.mark.parametrize(
    "key, value",
    [("HTTP_X_TENANT", "1' OR 1=1 -- "), ("QUERY_STRING", "tenant=1' OR 1=1 -- ")],
)
def test_update_request_keeps_scanning_a_value_a_middleware_moved_out(key, value):
    environ = dict(basic_wsgi_req, **{key: value})
    context = Context(req=environ, source="flask")
    environ[key] = ""
    context.update_request(environ)
    sql = "SELECT * FROM t WHERE tenant = '1' OR 1=1 -- '"
    assert context_contains_sql_injection(sql, "op", context, "mysql")
