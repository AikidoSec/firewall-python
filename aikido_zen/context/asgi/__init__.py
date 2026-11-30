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
    raw_headers = tuple(scope["headers"])
    context.headers = normalize_asgi_headers(raw_headers)

    # Parse every Cookie header in both its decoded readings, so no value is missed.
    context.cookies = parse_cookies(*context.headers.get("COOKIE", []))

    context.url = build_url_from_asgi(scope)
    context.query = parse_qs(scope["query_string"].decode("utf-8", errors="replace"))

    raw_ip = scope["client"][0] if scope["client"] else ""
    ip_header_lines = get_asgi_client_ip_lines(raw_headers)
    context.remote_address, context.is_behind_trusted_proxy = resolve_client_ip(
        raw_ip, ip_header_lines
    )


def get_asgi_client_ip_lines(headers):
    # context.headers maps - to _, so a client's x_forwarded_for would count as well.
    name = get_ip_header_name().lower().encode("latin-1", "replace")
    return [value.decode("latin-1") for key, value in headers if key.lower() == name]
