import pytest
from .context_contains_sql_injection import (
    candidates_per_request,
    context_contains_sql_injection,
    get_candidates,
)
from aikido_zen.context import current_context
import aikido_zen.test_utils as test_utils


@pytest.fixture(autouse=True)
def run_around_tests():
    yield
    current_context.set(None)


@pytest.mark.parametrize(
    "invalid_input",
    [
        None,
        123,  # Integer
        45.67,  # Float
        [],  # Empty list
        [1, 2, 3],  # List of integers
        {},  # Empty dictionary
        {"key": "value"},  # Dictionary
        set(),  # Empty set
        {1, 2, 3},  # Set of integers
        object(),  # Instance of a generic object
        lambda x: x,  # Lambda function
        (1, 2),  # Tuple
        b"bytes",  # Bytes
    ],
)
def test_doesnt_crash_with_invalid_sql(invalid_input):
    context = test_utils.generate_context(value=invalid_input)
    result = context_contains_sql_injection(
        sql=invalid_input,
        operation="mysqlclient.query",
        context=context,
        dialect="mysql",
    )
    assert result == {}


def test_builds_the_input_list_once_per_request():
    context = test_utils.generate_and_set_context(value=["1", "2", "1 OR 1=1"])
    sql = "SELECT * FROM users WHERE id = 1 OR 1=1"
    context_contains_sql_injection(sql, "mysqlclient.query", context, "mysql")
    body_list = candidates_per_request[context]["body"]

    for _ in range(3):
        result = context_contains_sql_injection(
            sql, "mysqlclient.query", context, "mysql"
        )
        assert result["payload"] == "1 OR 1=1"
        assert result["pathToPayload"] == ".key1.[2]"
    assert candidates_per_request[context]["body"] is body_list


def test_skips_ascii_words_numbers_and_underscores():
    context = test_utils.generate_and_set_context(
        value=["48213", "Pops", "user_id", "\u0130d", "1 OR 1=1"]
    )

    body_inputs = {c[0] for c in get_candidates(context) if c[2] == "body"}
    assert {"\u0130d", "1 OR 1=1"} <= body_inputs
    assert not {"48213", "Pops", "user_id", "key1"} & body_inputs


def test_checks_body_again_after_it_changes():
    context = test_utils.generate_and_set_context(value="safe")
    sql = "SELECT * FROM users WHERE id = 1 OR 1=1"
    assert (
        context_contains_sql_injection(sql, "mysqlclient.query", context, "mysql") == {}
    )

    context.set_body({"key1": "1 OR 1=1"})
    context.parsed_userinput.pop("body", None)

    result = context_contains_sql_injection(sql, "mysqlclient.query", context, "mysql")
    assert result["payload"] == "1 OR 1=1"


def test_checks_an_input_as_long_as_the_query():
    context = test_utils.generate_and_set_context(value="1 OR 1=1")

    result = context_contains_sql_injection(
        "1 OR 1=1", "mysqlclient.query", context, "mysql"
    )

    assert result["payload"] == "1 OR 1=1"
