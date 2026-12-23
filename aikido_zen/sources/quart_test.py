import pytest
from unittest.mock import AsyncMock, MagicMock

from werkzeug.datastructures import MultiDict

import aikido_zen.test_utils as test_utils
from aikido_zen.context.parse_cookies import parse_cookies
from aikido_zen.context import current_context
from aikido_zen.vulnerabilities.sql_injection.context_contains_sql_injection import (
    context_contains_sql_injection,
)
from .quart import _handle_request_before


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
