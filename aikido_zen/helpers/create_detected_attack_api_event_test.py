import pytest
from unittest.mock import MagicMock, patch
from .create_detected_attack_api_event import create_detected_attack_api_event
from aikido_zen.context import Context
import aikido_zen.test_utils as test_utils


def test_create_attack_event_with_long_payload():
    long_payload = "x" * 5000  # Create a payload longer than 4096 characters
    attack = {
        "payload": long_payload,
        "metadata": {"test": "1"},
    }

    event = create_detected_attack_api_event(
        attack=attack,
        context=test_utils.generate_context(),
        blocked=False,
        stack=None,
    )

    assert len(event["attack"]["payload"]) == 4096  # Ensure payload is truncated


def test_create_attack_event_with_long_metadata():
    long_metadata = "x" * 5000  # Create metadata longer than 4096 characters
    attack = {
        "payload": {},
        "metadata": {"test": long_metadata},
    }

    event = create_detected_attack_api_event(
        attack=attack,
        context=test_utils.generate_context(),
        blocked=False,
        stack=None,
    )

    assert event["attack"]["metadata"]["test"] == long_metadata[:4096]


@patch(
    "aikido_zen.helpers.create_detected_attack_api_event.get_unixtime_ms",
    return_value=111,
)
def test_create_attack_event_success(mock_time):
    attack = {
        "payload": {"key": "value"},
        "metadata": {},
    }

    event = create_detected_attack_api_event(
        attack=attack,
        context=test_utils.generate_context(),
        blocked=False,
        stack=None,
    )
    assert event == {
        "attack": {
            "blocked": False,
            "metadata": {},
            "payload": '{"key": "value"}',
            "stack": None,
            "user": None,
        },
        "request": {
            "ipAddress": "1.1.1.1",
            "method": "POST",
            "route": "/",
            "source": "flask",
            "url": "http://localhost:8080/",
            "userAgent": None,
        },
        "type": "detected_attack",
        "time": 111,
    }


def test_create_attack_event_with_blocked_and_stack():
    attack = {
        "payload": {"key": "value"},
        "metadata": {},
    }
    blocked = True
    stack = "sample stack trace"

    event = create_detected_attack_api_event(
        attack=attack,
        context=test_utils.generate_context(),
        blocked=blocked,
        stack=stack,
    )

    # Check that the attack dictionary has the blocked and stack fields set
    assert event["attack"]["blocked"] is True
    assert event["attack"]["stack"] == stack


def test_create_attack_event_request_data_and_attack_data():
    attack = {
        "payload": {"key": "value"},
        "metadata": {"test": "true"},
    }

    event = create_detected_attack_api_event(
        attack=attack,
        context=test_utils.generate_context(
            method="GET",
            url="http://localhost:8080/hello",
            ip="198.51.100.23",
            route="/hello",
            headers={"user-agent": "Mozilla/5.0"},
        ),
        blocked=False,
        stack=None,
    )

    # Verify the request attribute in the payload
    request_data = event["request"]

    assert request_data["method"] == "GET"
    assert request_data["url"] == "http://localhost:8080/hello"
    assert request_data["ipAddress"] == "198.51.100.23"
    assert not "body" in request_data
    assert not "headers" in request_data
    assert request_data["source"] == "flask"
    assert request_data["route"] == "/hello"
    assert request_data["userAgent"] == "Mozilla/5.0"

    attack_data = event["attack"]
    assert attack_data["blocked"] == False
    assert attack_data["metadata"] == {"test": "true"}
    assert attack_data["payload"] == '{"key": "value"}'
    assert attack_data["stack"] is None
    assert attack_data["user"] is None


def test_create_attack_event_with_user():
    attack = {
        "payload": {"key": "value"},
        "metadata": {},
    }

    event = create_detected_attack_api_event(
        attack=attack,
        context=test_utils.generate_context(user="test_user"),
        blocked=False,
        stack=None,
    )

    # Verify the user is included in the attack data
    assert event["attack"]["user"] == "test_user"


def test_create_attack_event_no_context_and_attack_data():
    attack = {
        "payload": {"key": "value"},
        "metadata": {"test": "true"},
    }

    event = create_detected_attack_api_event(
        attack=attack,
        context=None,
        blocked=False,
        stack=None,
    )

    # Verify the request attribute in the payload
    request_data = event["request"]
    attack_data = event["attack"]

    assert request_data is None
    assert attack_data["user"] is None

    assert attack_data["blocked"] == False
    assert attack_data["metadata"] == {"test": "true"}
    assert attack_data["payload"] == '{"key": "value"}'
    assert attack_data["stack"] is None


@pytest.mark.parametrize(
    "source, req",
    [
        (
            "flask",
            {
                "REQUEST_METHOD": "GET",
                "wsgi.url_scheme": "http",
                "HTTP_HOST": "localhost:8080",
                "PATH_INFO": "/read",
                "QUERY_STRING": "path=../secret",
            },
        ),
        (
            "starlette",
            {
                "method": "GET",
                "scheme": "http",
                "server": ("localhost", 8080),
                "path": "/read",
                "query_string": b"path=../secret",
                "headers": [],
            },
        ),
    ],
)
def test_url_in_the_event_has_the_query_string(source, req):
    event = create_detected_attack_api_event(
        attack={"payload": "../secret", "metadata": {}},
        context=Context(req=req, source=source),
        blocked=True,
        stack=None,
    )
    assert event["request"]["url"] == "http://localhost:8080/read?path=../secret"
    assert event["request"]["route"] == "/read"


@pytest.mark.parametrize(
    "path, query, reported",
    [
        ("/items?sort=asc", "page=1", "/items%3Fsort=asc?page=1"),
        ("/items", "sort=asc?page=1", "/items?sort=asc?page=1"),
        ("/items#1", "", "/items%231"),
        ("/items%3F1", "", "/items%253F1"),
    ],
)
def test_delimiters_in_the_decoded_path_are_escaped(path, query, reported):
    req = {
        "REQUEST_METHOD": "GET",
        "wsgi.url_scheme": "http",
        "HTTP_HOST": "localhost",
        "PATH_INFO": path,
        "QUERY_STRING": query,
    }
    event = create_detected_attack_api_event(
        attack={"payload": "x", "metadata": {}},
        context=Context(req=req, source="flask"),
        blocked=True,
        stack=None,
    )
    assert event["request"]["url"] == "http://localhost" + reported


@pytest.mark.parametrize(
    "path, query",
    [("/read", "x=" + "a" * 3000), ("/" + "a" * 3000, "")],
    ids=["long query", "long path"],
)
def test_long_url_is_cut(path, query):
    context = test_utils.generate_context(url="http://localhost" + path)
    context.query_string = query
    event = create_detected_attack_api_event(
        attack={"payload": "x", "metadata": {}},
        context=context,
        blocked=True,
        stack=None,
    )
    assert len(event["request"]["url"]) == 2048


def test_attack_is_reported_when_the_server_address_is_unknown():
    req = {
        "method": "GET",
        "scheme": "http",
        "server": None,
        "path": "/read",
        "query_string": b"path=../secret",
        "headers": [],
    }
    event = create_detected_attack_api_event(
        attack={"payload": "../secret", "metadata": {}},
        context=Context(req=req, source="starlette"),
        blocked=True,
        stack=None,
    )
    assert event["request"]["url"] is None
