"""Mainly exports normalize_asgi_headers"""

from typing import List, Tuple

from aikido_zen.helpers.headers import Headers


def normalize_asgi_headers(
    headers, ip_header_name: bytes = b""
) -> Tuple[Headers, List[str]]:
    """
    Normalizes headers provided by ASGI :
    Decodes them, uppercase and underscore keys
    Also returns the client IP header lines, matched by raw name, not x_forwarded_for.
    """
    result = Headers()
    ip_header_lines = []
    for k, v in headers:
        values = decoded_header_values(v)
        result.store_headers(k.decode("latin-1"), values)
        if k.lower() == ip_header_name:
            ip_header_lines.append(values[-1])
    return result, ip_header_lines


def decoded_header_values(raw):
    """
    latin-1 stays last because get_header returns the last value.
    The UTF-8 value is included because an app may decode the header
    again before a sink.
    """
    as_framework = raw.decode("latin-1")
    try:
        as_utf8 = raw.decode("utf-8")
    except UnicodeDecodeError:
        return [as_framework]
    if as_utf8 == as_framework:
        return [as_framework]
    return [as_utf8, as_framework]
