"""
This will check the context of the request for SQL Injections
"""

from weakref import WeakKeyDictionary
from aikido_zen.context import UINPUT_SOURCES as SOURCES
from aikido_zen.helpers.extract_strings_from_user_input import (
    extract_strings_from_user_input_cached,
)
from aikido_zen.vulnerabilities.sql_injection import detect_sql_injection


candidates_per_request = WeakKeyDictionary()


def context_contains_sql_injection(sql, operation, context, dialect):
    """
    This will check the context of the request for SQL Injections
    """
    if not isinstance(sql, str):
        # Only supports SQL queries that are strings, return otherwise.
        return {}
    query_l = sql.lower()
    for user_input, path, source in get_candidates(context):
        # lower() never makes text shorter, so a longer input can't be in the query.
        if len(user_input.strip()) > len(query_l):
            continue
        if user_input.lower().strip() not in query_l:
            continue
        if detect_sql_injection(sql, user_input, dialect):
            return {
                "operation": operation,
                "kind": "sql_injection",
                "source": source,
                "pathToPayload": path,
                "metadata": {
                    "sql": sql,
                    "dialect": dialect,
                },
                "payload": user_input,
            }
    return {}


def get_candidates(context):
    """
    Iterates over all sources and generates array :
    [(userinput, path, source), ...] without the inputs that can't be an injection
    """
    per_source = candidates_per_request.setdefault(context, {})
    candidates = []
    for source in SOURCES:
        if hasattr(context, source):
            candidates.extend(get_source_candidates(context, source, per_source))
    return candidates


def get_source_candidates(context, source, per_source):
    """
    A request can run many queries against thousands of input strings, so the list is
    built once per extraction result instead of once per query.
    """
    user_inputs = extract_strings_from_user_input_cached(
        getattr(context, source), source
    )
    cached = per_source.get(source)
    if cached is not None and cached[0] is user_inputs:
        return cached[1]
    candidates = []
    for user_input, path in user_inputs.items():
        if not isinstance(user_input, str):
            continue
        # should_return_early skips ASCII letters, digits and underscores in every
        # query. Non-ASCII letters can change when lowercased, so they stay. The "_"
        # test runs first so that replace() doesn't scan long text.
        if user_input.isascii() and user_input.isalnum():
            continue
        if (
            "_" in user_input
            and user_input.isascii()
            and user_input.replace("_", "").isalnum()
        ):
            continue
        candidates.append((user_input, path, source))
    per_source[source] = (user_inputs, candidates)
    return candidates
