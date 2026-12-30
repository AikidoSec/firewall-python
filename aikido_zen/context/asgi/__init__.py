"""Exports set_asgi_attributes_on_context"""

from urllib.parse import parse_qs
from aikido_zen.helpers.get_ip_from_request import get_ip_header_name, resolve_client_ip
from aikido_zen.helpers.logging import logger
from ..parse_cookies import parse_cookies
from .normalize_asgi_headers import normalize_asgi_headers
from .build_url_from_asgi import build_url_from_asgi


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
    context.query_string = scope["query_string"].decode("utf-8", errors="replace")
    context.query = parse_qs(context.query_string)

    raw_ip = scope["client"][0] if scope.get("client") else ""
    context.remote_address, context.is_behind_trusted_proxy = resolve_client_ip(
        raw_ip, ip_header_lines
    )
