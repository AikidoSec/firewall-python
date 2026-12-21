import pytest
from .context_contains_sql_injection import context_contains_sql_injection
from . import detect_sql_injection
import aikido_zen.test_utils as test_utils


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


def test_checks_only_inputs_that_are_in_the_query(monkeypatch):
    checked = []

    def record(sql, user_input, dialect):
        checked.append(user_input)
        return detect_sql_injection(sql, user_input, dialect)

    monkeypatch.setattr(
        "aikido_zen.vulnerabilities.sql_injection.context_contains_sql_injection.detect_sql_injection",
        record,
    )
    context = test_utils.generate_context(value=["safe", "123", "1 OR 1=1"])

    result = context_contains_sql_injection(
        "SELECT * FROM users WHERE id = 1 or 1=1 LIMIT 123",
        "mysqlclient.query",
        context,
        "mysql",
    )

    assert result["payload"] == "1 OR 1=1"
    assert result["pathToPayload"] == ".key1.[2]"
    assert checked == ["1 OR 1=1"]


def test_checks_an_input_as_long_as_the_query():
    context = test_utils.generate_context(value="1 OR 1=1")

    result = context_contains_sql_injection(
        "1 OR 1=1", "mysqlclient.query", context, "mysql"
    )

    assert result["payload"] == "1 OR 1=1"


def test_checks_padded_input_after_numeric_ids():
    payload = " " * 100 + "1 OR 1=1"
    context = test_utils.generate_context(value=["123", "456", payload])

    result = context_contains_sql_injection(
        "SELECT * FROM users WHERE id = 1 OR 1=1", "mysqlclient.query", context, "mysql"
    )

    assert result["payload"] == payload
    assert result["pathToPayload"] == ".key1.[2]"


def test_checks_inputs_after_a_non_string_key():
    context = test_utils.generate_context(value={1: 0, "name": "1 OR 1=1"})

    result = context_contains_sql_injection(
        "SELECT * FROM users WHERE id = 1 OR 1=1", "mysqlclient.query", context, "mysql"
    )

    assert result["pathToPayload"] == ".key1.name"
