import base64
import pytest
from unittest.mock import AsyncMock, MagicMock

from werkzeug.datastructures import MultiDict

import aikido_zen.test_utils as test_utils
from aikido_zen.context.parse_cookies import parse_cookies
from aikido_zen.context import current_context
from aikido_zen.thread.thread_cache import get_cache
from aikido_zen.vulnerabilities.sql_injection.context_contains_sql_injection import (
    context_contains_sql_injection,
)
from .quart import _call, _handle_request_after, _handle_request_before


@pytest.fixture(autouse=True)
def run_around_tests():
    yield
    current_context.set(None)


async def original(request):
    return None


@pytest.mark.asyncio
async def test_quart_cookies_are_inspected_after_an_earlier_check():
    attack = "Pops' OR '1'='1' --;x"

    def check(sql):
        return context_contains_sql_injection(
            sql=sql, operation="op", context=context, dialect="postgres"
        )

    context = test_utils.generate_and_set_context()
    context.cookies = parse_cookies(f'name="{attack}"')
    check("SELECT * FROM sessions")
    request = MagicMock(is_json=False)
    request.form = AsyncMock(return_value={})()
    request.data = AsyncMock(return_value=b"")()
    request.cookies = MultiDict({"name": attack})

    await _handle_request_before(original, None, (request,), {})

    result = check(f"SELECT * FROM pets WHERE name = '{attack}'")
    assert (result.get("source"), result.get("payload")) == ("cookies", attack)


@pytest.mark.asyncio
async def test_unparsable_json_body_falls_back_to_the_raw_body():
    context = test_utils.generate_and_set_context()
    request = MagicMock(is_json=True)
    request.form = AsyncMock(return_value={})()
    request.get_json = AsyncMock(side_effect=RecursionError("Stack overflow"))
    request.get_data = AsyncMock(return_value=b"[[[1' OR 1=1 -- ")
    request.cookies = MultiDict({"session": "abc"})

    await _handle_request_before(original, None, (request,), {})

    assert context.body == "[[[1' OR 1=1 -- "
    assert context.cookies == {"session": "abc"}


async def run_hook(form, cookies):
    context = test_utils.generate_and_set_context()
    request = MagicMock(is_json=False)
    request.form = AsyncMock(return_value=form)()
    request.cookies = cookies
    await _handle_request_before(original, None, (request,), {})
    return context


def find_attack(context, dog_name):
    query = "INSERT INTO dogs (dog_name, isAdmin) VALUES ('%s', FALSE)" % dog_name
    return context_contains_sql_injection(query, "execute", context, "postgres")


@pytest.mark.asyncio
async def test_every_value_of_a_repeated_form_field_is_inspected():
    dog_name = "Dangerous Bobby', TRUE); -- "
    form = MultiDict([("dog_name", "Bobby"), ("dog_name", dog_name)])
    context = await run_hook(form, MultiDict())
    assert find_attack(context, dog_name)["pathToPayload"] == ".dog_name.[1]"


@pytest.mark.asyncio
async def test_every_value_of_a_repeated_cookie_is_inspected():
    dog_name = "Dangerous Rex', TRUE); -- "
    cookies = MultiDict([("dog", "Rex"), ("dog", dog_name)])
    context = await run_hook(MultiDict({"dog_name": "Bobby"}), cookies)
    assert find_attack(context, dog_name)["pathToPayload"] == ".dog.[1]"


@pytest.fixture
def sidequest(monkeypatch):
    get_cache().reset()
    yield test_utils.fake_sidequest(monkeypatch, ["1.1.1.1"])
    get_cache().reset()


async def serve(app, path, raw_path, headers=(), body=b""):
    scope = {
        "type": "http",
        "method": "POST" if body else "GET",
        "path": path,
        "raw_path": raw_path,
        "query_string": b"",
        "headers": list(headers),
        "client": ("1.1.1.1", 0),
        "server": ("localhost", 80),
        "scheme": "http",
    }
    messages = [{"type": "http.request", "body": body, "more_body": False}]
    sent = []

    async def receive():
        return messages.pop(0)

    async def send(message):
        sent.append(message)

    await _call(app, None, (scope, receive, send), {})
    return sent


@pytest.mark.asyncio
async def test_sidequest_decoy_is_served_before_the_request_is_counted(sidequest):
    lookups, answers = sidequest
    answers.append(
        {
            "kind": "decoy",
            "status": 200,
            "bodyBase64": base64.b64encode(b"PK fake").decode(),
        }
    )
    app = AsyncMock()

    sent = await serve(app, "/backups.zip", b"/backups%2Ezip")

    app.assert_not_awaited()
    assert sent[0]["status"] == 200
    assert sent[1]["body"] == b"PK fake"
    assert lookups[0]["path"] == "/backups%2Ezip"
    assert get_cache().stats.total_hits == 0


@pytest.mark.asyncio
async def test_blocked_request_is_not_counted_and_gets_no_decoy(sidequest):
    lookups, _ = sidequest
    get_cache().apply_firewall_lists(
        {"blockedIPAddresses": [{"description": "test", "ips": ["1.1.1.1"]}]}
    )

    sent = await serve(AsyncMock(), "/", b"/")

    assert sent[0]["status"] == 403
    assert get_cache().stats.total_hits == 0
    assert lookups == []


@pytest.mark.asyncio
async def test_sidequest_form_miss_leaves_the_whole_body_for_quart(sidequest):
    lookups, answers = sidequest
    answers.extend(
        [{"kind": "form", "continuationId": "c1", "bodyFields": ["answer"]}, None]
    )
    body = b"answer=AB12&dog_name=Bobby"
    headers = [
        (b"content-type", b"application/x-www-form-urlencoded"),
        (b"content-length", str(len(body)).encode()),
    ]
    received = []

    async def app(scope, receive, send):
        received.append(await receive())

    await serve(app, "/create", b"/create", headers, body)

    assert received == [{"type": "http.request", "body": body, "more_body": False}]
    assert len(lookups) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code, counted", [(200, 1), (404, 0)])
async def test_request_is_counted_after_the_response(sidequest, status_code, counted):
    test_utils.generate_and_set_context(route="/create")
    handle_request = AsyncMock(return_value=MagicMock(status_code=status_code))

    await _handle_request_after(handle_request, None, (), {})

    assert get_cache().stats.total_hits == counted
