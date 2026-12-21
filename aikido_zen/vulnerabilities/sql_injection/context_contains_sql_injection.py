"""
This will check the context of the request for SQL Injections
"""

from itertools import filterfalse

from aikido_zen.helpers.extract_strings_from_context import extract_strings_per_source
from aikido_zen.vulnerabilities.sql_injection import detect_sql_injection


def context_contains_sql_injection(sql, operation, context, dialect):
    """
    This will check the context of the request for SQL Injections
    """
    if not isinstance(sql, str):
        # Only supports SQL queries that are strings, return otherwise.
        return {}
    query = sql.lower()
    query_length = len(query)
    for source, user_inputs in extract_strings_per_source(context):
        # Filtering IDs pays off in bulk. For a few fields, check length first
        # so a single long number isn't scanned for every query.
        inputs = user_inputs
        if len(user_inputs) >= 4:
            inputs = filterfalse(str.isdecimal, user_inputs)
        for user_input in inputs:
            value = user_input.strip()
            if len(value) > query_length or value.lower() not in query:
                continue
            if detect_sql_injection(sql, user_input, dialect):
                return {
                    "operation": operation,
                    "kind": "sql_injection",
                    "source": source,
                    "pathToPayload": user_inputs[user_input],
                    "metadata": {
                        "sql": sql,
                        "dialect": dialect,
                    },
                    "payload": user_input,
                }
    return {}
