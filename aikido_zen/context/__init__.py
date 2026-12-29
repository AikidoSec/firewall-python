"""
Provides all the functionality for contexts
"""

import contextvars
import json
from json import JSONDecodeError
from time import sleep
from typing import Dict
from urllib.parse import parse_qs

from aikido_zen.helpers.build_route_from_url import build_route_from_url
from aikido_zen.helpers.get_subdomains_from_url import get_subdomains_from_url
from aikido_zen.helpers.logging import logger
from .wsgi import set_wsgi_attributes_on_context
from .asgi import set_asgi_attributes_on_context
from .extract_route_params import extract_route_params
from ..helpers.headers import Headers

UINPUT_SOURCES = ["body", "cookies", "query", "headers", "xml", "route_params"]
current_context = contextvars.ContextVar("current_context", default=None)

WSGI_SOURCES = ["django", "flask", "odoo"]
ASGI_SOURCES = ["quart", "django_async", "starlette"]


def get_current_context():
    """Returns the current context"""
    try:
        return current_context.get()
    except Exception:
        return None


class UndecodedBody:
    """A raw body that becomes text the first time it is read"""

    def __init__(self, value):
        self.value = value

    def decode(self):
        # Another thread can decode or replace the body at the same time, so read the
        # value once and store the text here, not on the context.
        value = self.value
        if isinstance(value, bytes):
            self.value = value = value.decode("utf-8", errors="replace")
        return value


class Context:
    """
    A context object, it stores everything that is important
    for vulnerability detection
    """

    def __init__(self, context_obj=None, body=None, req=None, source=None):
        self.is_behind_trusted_proxy = False
        self.sidequest_settings = None
        self.counted = False
        if context_obj:
            logger.debug("Creating Context instance based on dict object.")
            for name, value in context_obj.items():
                setattr(self, name, value)
            return
        # Define emtpy variables/Properties :
        self.source = source
        self.user = None
        self.rate_limit_group = None
        self.parsed_userinput = {}
        self.xml = {}
        self.outgoing_req_redirects = []
        self.set_body(body)
        self.headers: Headers = Headers()
        self.cookies = {}
        self.query = {}
        self.set_request(req)

        self.executed_middleware = False
        self.tracked_events = 0
        self.tracked_events_limit_warning_logged = False

    def set_request(self, req):
        self.parsed_userinput.clear()
        self.protection_forced_off = None
        self.method = self.remote_address = self.url = None
        if self.source in WSGI_SOURCES:
            set_wsgi_attributes_on_context(self, req)
        elif self.source in ASGI_SOURCES:
            set_asgi_attributes_on_context(self, req)

        # Define variables using parsed request :
        self.route = build_route_from_url(self.url)
        self.route_params = extract_route_params(self.url)
        self.subdomains = get_subdomains_from_url(self.url)

    def __reduce__(self):
        return (
            self.__class__,
            (
                {
                    "method": self.method,
                    "remote_address": self.remote_address,
                    "is_behind_trusted_proxy": self.is_behind_trusted_proxy,
                    "url": self.url,
                    "body": self.body,
                    "headers": self.headers,
                    "query": self.query,
                    "cookies": self.cookies,
                    "source": self.source,
                    "route": self.route,
                    "subdomains": self.subdomains,
                    "user": self.user,
                    "rate_limit_group": self.rate_limit_group,
                    "xml": self.xml,
                    "outgoing_req_redirects": self.outgoing_req_redirects,
                    "executed_middleware": self.executed_middleware,
                    "route_params": self.route_params,
                },
                None,
                None,
            ),
        )

    def set_as_current_context(self):
        """
        Set the current context
        """
        current_context.set(self)

    def set_cookies(self, cookies):
        self.cookies = cookies

    def set_body(self, body):
        try:
            self.set_body_internal(body)
        except Exception as e:
            logger.debug("Exception occurred whilst setting body: %s", e)

    def set_body_internal(self, body):
        """Sets the body and checks if it's possibly JSON"""
        self.body = body
        if isinstance(self.body, (str, bytes)) and len(body) == 0:
            # Make sure that empty bodies like b"" don't get sent.
            self.body = None
        if isinstance(self.body, bytes):
            # json.loads on bytes uses surrogatepass internally, so try it first.
            # This handles bodies with surrogate/invalid bytes that would otherwise
            # cause decode("utf-8") to raise and leave the JSON unparsed.
            try:
                parsed_body = json.loads(self.body)
                if parsed_body:
                    self.body = parsed_body
                    return
            except (JSONDecodeError, ValueError, RecursionError):
                pass
            # Decoding a large binary body is slow, so a body that can't be JSON waits until it is read.
            if not self.body.lstrip().startswith((b"{", b"[", b'"')):
                self.body = UndecodedBody(self.body)
                return
            # Use errors="replace" so invalid bytes become � instead of raising.
            # A strict decode would let attackers bypass detection by prepending a
            # single invalid byte to any payload.
            self.body = self.body.decode("utf-8", errors="replace")
        if not isinstance(self.body, str):
            return
        if self.body.strip()[0] in ["{", "[", '"']:
            # Might be JSON, but might not have been parsed correctly by server because of wrong headers
            parsed_body = json.loads(self.body)
            if parsed_body:
                self.body = parsed_body

    @property
    def body(self):
        body = self._body
        return body.decode() if isinstance(body, UndecodedBody) else body

    @body.setter
    def body(self, body):
        self._body = body

    def get_body_without_decoding(self):
        return self._body

    def get_route_metadata(self):
        """Returns a route_metadata object"""
        return {
            "method": self.method,
            "route": self.route,
            "url": self.url,
        }

    def get_user_agent(self):
        return self.headers.get_header("USER_AGENT")

    def set_force_protection_off(self, value: bool):
        self.protection_forced_off = value
