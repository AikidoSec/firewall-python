"""Exports try_sidequest, which asks Aikido for a decoy for a Sidequest IP"""

import base64
import binascii
import re
import threading
from collections import namedtuple
from wsgiref.util import is_hop_by_hop

import aikido_zen.background_process.requests as requests
from aikido_zen.helpers.is_protection_forced_off_cached import (
    is_protection_forced_off_cached,
)
from aikido_zen.helpers.logging import logger
from aikido_zen.helpers.token import get_token_from_env
from aikido_zen.helpers.urls.get_api_url import get_api_url
from aikido_zen.thread.thread_cache import get_cache

Decoy = namedtuple("Decoy", ["status", "headers", "body"])

# The server frames the body it sends itself, and decoys are never cached.
DROPPED_HEADERS = {"content-length", "trailer", "cache-control"}
HEADER_NAME = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")
INVALID_HEADER_VALUE = re.compile(r"[^\t\x20-\x7e\x80-\xff]")


class InflightRequests:
    """Counts the decoy requests of this process that haven't finished, also the timed-out ones"""

    def __init__(self):
        self.count = 0
        self.lock = threading.Lock()

    def start(self, limit):
        with self.lock:
            if self.count >= limit:
                return False
            self.count += 1
            return True

    def finish(self):
        with self.lock:
            self.count -= 1


inflight_requests = InflightRequests()


def try_sidequest(context, raw_path):
    """
    Returns a decoy for a request from a Sidequest IP, or None to run the app as usual.
    `context` has `sidequest_settings`, and `raw_path` is the path as the client sent it,
    without the query string. A HEAD decoy keeps its body, like the app's own responses, so
    that the server drops it the same way and still sends the real Content-Length.
    """
    if not raw_path:
        return None
    if is_protection_forced_off_cached(context):
        return None

    decoy_request = {
        "ipAddress": context.remote_address,
        "method": context.method,
        "path": raw_path,
    }
    decoy = parse_decoy(fetch_decoy(decoy_request, context.sidequest_settings))
    if decoy is None:
        return None

    # Decoys don't count as app requests, but the hit was counted when the request came in.
    cache = get_cache()
    if cache:
        cache.stats.decrement_total_hits()
    return decoy


def fetch_decoy(decoy_request, settings):
    """Returns Aikido's answer, or None when it doesn't arrive in time"""
    token = get_token_from_env()
    if not token:
        return None
    if not inflight_requests.start(settings["maxInflightRequests"]):
        return None

    result = {}
    timeout = settings["responseTimeoutMs"] / 1000

    def run():
        try:
            res = requests.post(
                get_api_url() + "api/runtime/sidequest/response",
                json=decoy_request,
                headers={"Authorization": str(token)},
                timeout=timeout,
            )
            if res.status_code == 200:
                result["data"] = res.json()
        except Exception as e:
            logger.debug("Failed to fetch Sidequest decoy: %s", type(e).__name__)
        finally:
            inflight_requests.finish()

    # A thread gives one deadline for the whole call, DNS included, which a socket timeout doesn't.
    thread = threading.Thread(target=run, daemon=True)
    try:
        thread.start()
    except RuntimeError:
        inflight_requests.finish()
        return None
    thread.join(timeout)
    return result.get("data")


def parse_decoy(data):
    """Returns the decoy with the headers to send, or None when it isn't a valid decoy"""
    if not isinstance(data, dict) or data.get("kind") != "decoy":
        return None
    status = data.get("status")
    if not isinstance(status, int) or isinstance(status, bool):
        return None
    if not 200 <= status <= 599:
        return None

    body_base64 = data.get("bodyBase64")
    if body_base64 is not None and not isinstance(body_base64, str):
        return None
    if body_base64 and status in (204, 205, 304):
        return None
    try:
        body = base64.b64decode(body_base64 or "", validate=True)
    except binascii.Error:
        return None

    headers = data.get("headers")
    if headers is None:
        headers = {}
    if not isinstance(headers, dict) or not all(
        is_valid_header(name, value) for name, value in headers.items()
    ):
        return None
    # WSGI servers fail the whole response on a hop-by-hop header (PEP 3333).
    headers = [
        (name, value)
        for name, value in headers.items()
        if name.lower() not in DROPPED_HEADERS and not is_hop_by_hop(name)
    ]
    headers.append(("Cache-Control", "no-store"))
    return Decoy(status, headers, body)


def is_valid_header(name, value):
    return (
        isinstance(name, str)
        and isinstance(value, str)
        and HEADER_NAME.fullmatch(name) is not None
        and INVALID_HEADER_VALUE.search(value) is None
    )
