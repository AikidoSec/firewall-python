"""Exports set_wsgi_attributes_on_context"""

from urllib.parse import parse_qs
from aikido_zen.helpers.get_ip_from_request import get_ip_from_request
from aikido_zen.helpers.logging import logger
from .extract_wsgi_headers import extract_wsgi_headers
from .build_url_from_wsgi import build_url_from_wsgi
from ..parse_cookies import parse_cookies


def set_wsgi_attributes_on_context(context, environ):
    """
    This extracts WSGI attributes, described in :
    https://peps.python.org/pep-3333/#environ-variables
    """
    logger.debug("Setting wsgi attributes")

    context.method = environ["REQUEST_METHOD"]
    context.headers = extract_wsgi_headers(environ)
    if context.headers.get_header("COOKIE"):
        context.cookies = parse_cookies(context.headers.get_header("COOKIE"))
    else:
        context.cookies = {}
    context.url = build_url_from_wsgi(environ)
    context.query_string = environ["QUERY_STRING"]
    context.query = parse_qs(context.query_string)
    connection_address = (
        environ.get("werkzeug.proxy_fix.orig", environ).get("REMOTE_ADDR") or ""
    )
    context.remote_address, context.is_behind_trusted_proxy = get_ip_from_request(
        environ.get("REMOTE_ADDR"), context.headers, connection_address
    )

    # Content type is generally not included as a header, do include this as a header to simplify :
    if "CONTENT_TYPE" in environ:
        context.headers.store_header("CONTENT_TYPE", environ["CONTENT_TYPE"])
