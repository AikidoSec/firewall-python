from aikido_zen.context import Context
from aikido_zen.helpers.extract_strings_from_user_input import (
    extract_strings_from_user_input_cached,
)

keywords = {
    "SELECT (CASE WHEN",
    "SELECT COUNT(",
    "SLEEP(",
    "WAITFOR DELAY",
    "SELECT LIKE(CHAR(",
    "INFORMATION_SCHEMA.COLUMNS",
    "INFORMATION_SCHEMA.TABLES",
    "MD5(",
    "DBMS_PIPE.RECEIVE_MESSAGE",
    "SYSIBM.SYSTABLES",
    "RANDOMBLOB(",
    "SELECT * FROM",
    "1'='1",
    "PG_SLEEP(",
    "UNION ALL SELECT",
    "../",
}


def query_params_contain_dangerous_strings(context: Context) -> bool:
    """
    Check the query and the path for some common SQL or path traversal patterns.
    """
    path = (context.url or "").partition("://")[2].partition("/")[2]

    for s in [path, *extract_strings_from_user_input_cached(context.query, "query")]:
        # skipping strings that don't match the length, we chose to start with 5 since the
        # smaller inputs like `../` and `MD5(` are usually followed with more data.
        if len(s) < 5 or len(s) > 1000:
            continue

        s_upper = s.upper()
        for keyword in keywords:
            if keyword in s_upper:
                return True
    return False
