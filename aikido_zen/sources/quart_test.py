import pytest
from unittest.mock import AsyncMock, MagicMock

from werkzeug.datastructures import MultiDict

import aikido_zen.test_utils as test_utils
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
def clean_cache():
    get_cache().reset()
    yield
    get_cache().reset()


@pytest.mark.asyncio
async def test_a_blocked_request_does_not_reach_the_app(clean_cache):
    get_cache().apply_firewall_lists(
        {"blockedIPAddresses": [{"description": "test", "ips": ["1.1.1.1"]}]}
    )
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "query_string": b"",
        "headers": [],
        "client": ("1.1.1.1", 0),
        "server": ("localhost", 80),
        "scheme": "http",
    }
    app, send = AsyncMock(), AsyncMock()

    await _call(app, None, (scope, None, send), {})

    app.assert_not_awaited()
    assert send.await_args_list[0].args[0]["status"] == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code, counted", [(200, 1), (404, 0)])
async def test_request_is_counted_after_the_response(clean_cache, status_code, counted):
    test_utils.generate_and_set_context(route="/create")
    handle_request = AsyncMock(return_value=MagicMock(status_code=status_code))

    await _handle_request_after(handle_request, None, (), {})

    assert get_cache().stats.total_hits == counted
