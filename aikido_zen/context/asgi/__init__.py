"""Exports set_asgi_attributes_on_context"""

from urllib.parse import parse_qs
from aikido_zen.helpers.get_ip_from_request import get_ip_header_name, resolve_client_ip
from aikido_zen.helpers.logging import logger
from ..parse_cookies import parse_cookies
from .normalize_asgi_headers import normalize_asgi_headers
from .build_url_from_asgi import build_url_from_asgi

# set_asgi_attributes_on_context reads these keys.
REQUEST_KEYS = {
    "method",
    "headers",
    "query_string",
    "client",
    "scheme",
    "server",
    "root_path",
    "path",
}


def asgi_request_values(scope):
    """Returns the values set_asgi_attributes_on_context reads from the scope"""
    # Tuples, so that a list a middleware changes in place counts as a change,
    # and a list it replaces with an equal tuple does not.
    values = {
        key: tuple(value) if isinstance(value, list) else value
        for key, value in scope.items()
        if key in REQUEST_KEYS and key != "headers"
    }
    values["headers"] = [tuple(pair) for pair in scope.get("headers", ())]
    return values


def set_asgi_attributes_on_context(context, scope):
    """
    This extracts ASGI Scope attributes, described in:
    https://asgi.readthedocs.io/en/latest/specs/www.html#http-connection-scope
    """
    logger.debug("Setting ASGI attributes")
    context.method = scope["method"]
    ip_header_name = get_ip_header_name().lower().encode("latin-1", "replace")
    context.headers, ip_header_lines = normalize_asgi_headers(
        scope["headers"], ip_header_name
    )

    # Parse every Cookie header in both its decoded readings, so no value is missed.
    context.cookies = parse_cookies(*context.headers.get("COOKIE", []))

    context.url = build_url_from_asgi(scope)
    context.query = parse_qs(scope["query_string"].decode("utf-8", errors="replace"))

    raw_ip = scope["client"][0] if scope.get("client") else ""
    context.remote_address, context.is_behind_trusted_proxy = resolve_client_ip(
        raw_ip, ip_header_lines
    )
