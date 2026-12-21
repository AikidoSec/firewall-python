"""
This will check the context of the request for SQL Injections
"""

from aikido_zen.helpers.extract_strings_from_context import extract_strings_from_context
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
    for user_input, path, source in extract_strings_from_context(context):
        if not isinstance(user_input, str):
            continue
        if len(user_input) <= query_length and user_input.isdecimal():
            continue
        value = user_input.strip()
        if len(value) > query_length or value.lower() not in query:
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
