"""Exports try_sidequest, which asks Aikido for a decoy for a Sidequest IP"""

import base64
import json
import os
import re
import threading
import time
from collections import namedtuple
from urllib.parse import parse_qsl
from wsgiref.util import is_hop_by_hop

import aikido_zen.background_process.requests as requests
from aikido_zen.helpers.is_protection_forced_off_cached import (
    is_protection_forced_off_cached,
)
from aikido_zen.helpers.logging import logger
from aikido_zen.helpers.token import get_token_from_env
from aikido_zen.helpers.urls.get_api_url import get_api_url

Decoy = namedtuple("Decoy", ["status", "headers", "body"])

# The server frames the body it sends itself, and decoys are never cached.
DROPPED_HEADERS = {"content-length", "trailer", "cache-control"}
HEADER_NAME = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")
INVALID_HEADER_VALUE = re.compile(r"[^\t\x20-\x7e\x80-\xff]")
MAX_SAFE_INTEGER = 2**53 - 1


class InflightRequests:
    """Counts the decoy requests of this process that haven't finished, also the timed-out ones"""

    def __init__(self):
        self.reset()

    def reset(self):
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
if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=inflight_requests.reset)


def try_sidequest(context, raw_path, read_body=None):
    """
    Returns a decoy for a request from a Sidequest IP, or None to run the app as usual.
    `context` has `sidequest_settings`, and `raw_path` is the path as the client sent it,
    without the query string. A HEAD decoy keeps its body, like the app's own responses, so
    that the server drops it the same way and still sends the real Content-Length.
    `read_body(max_bytes)` returns the media type and body of a possible form, or None. It
    is only called when Aikido answers with a form, and only the fields it asks for are sent.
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
    try:
        return parse_decoy(
            fetch_decoy(decoy_request, read_body, context.sidequest_settings)
        )
    except Exception as e:
        logger.debug("Failed to serve Sidequest decoy: %s", type(e).__name__)
        return None


def fetch_decoy(decoy_request, read_body, settings):
    """Returns Aikido's answer, or None when it doesn't arrive in time"""
    token = get_token_from_env()
    if not token:
        return None
    if not inflight_requests.start(settings["maxInflightRequests"]):
        return None

    attempt = Attempt(token, time.monotonic() + settings["responseTimeoutMs"] / 1000)
    try:
        answer = attempt.call("response", decoy_request)
        form = parse_form(answer)
        if not form or not read_body:
            return answer
        # Reading waits until the client sends the body it announced, which an app route that
        # never reads its body doesn't do. Aikido only answers with a form on its own routes.
        form_body = read_body(settings["maxBodySizeBytes"])
        if not form_body:
            return None
        fields = extract_form_fields(form_body, form["bodyFields"])
        if fields is None:
            return None
        submission = {
            "ipAddress": decoy_request["ipAddress"],
            "continuationId": form["continuationId"],
            "bodyFields": fields,
        }
        return attempt.call("submit", submission)
    finally:
        attempt.end()


class Attempt:
    """
    A decoy lookup and its form submit, which share one deadline and one in-flight slot. The
    slot is freed when the request and every call it started have ended, so that a call that
    runs past the deadline still counts against the limit.
    """

    def __init__(self, token, deadline):
        self.token = token
        self.deadline = deadline
        self.users = 1
        self.lock = threading.Lock()

    def call(self, route, payload):
        """Returns Aikido's answer when it arrives before the deadline, or None"""
        timeout = self.deadline - time.monotonic()
        if timeout <= 0:
            return None
        result = {}

        def run():
            try:
                res = requests.post(
                    get_api_url() + "api/runtime/sidequest/" + route,
                    json=payload,
                    headers={"Authorization": str(self.token)},
                    timeout=timeout,
                )
                if res.status_code == 200:
                    result["data"] = res.json()
            except Exception as e:
                logger.debug("Failed to fetch Sidequest decoy: %s", type(e).__name__)
            finally:
                self.end()

        with self.lock:
            self.users += 1
        # A thread gives one deadline for the whole call, DNS included, which a socket timeout doesn't.
        thread = threading.Thread(target=run, daemon=True)
        try:
            thread.start()
        except RuntimeError:
            self.end()
            return None
        thread.join(self.deadline - time.monotonic())
        return result.get("data") if time.monotonic() <= self.deadline else None

    def end(self):
        with self.lock:
            self.users -= 1
            if self.users:
                return
        inflight_requests.finish()


def parse_form(data):
    """Returns Aikido's form answer when it is valid, or None"""
    if not isinstance(data, dict) or data.get("kind") != "form":
        return None
    continuation_id = data.get("continuationId")
    if not isinstance(continuation_id, str) or not continuation_id:
        return None
    body_fields = data.get("bodyFields")
    if not isinstance(body_fields, list) or not all(
        isinstance(name, str) for name in body_fields
    ):
        return None
    return data


def extract_form_fields(form_body, allowed_fields):
    """Returns the allowed fields of a URL-encoded or JSON body, or None when it can't be used"""
    media_type, body = form_body
    if media_type == "application/json":
        return extract_json_fields(body, allowed_fields)
    try:
        pairs = parse_qsl(body.decode("utf-8"), keep_blank_values=True, errors="strict")
    except UnicodeDecodeError:
        return None
    fields = dict(pairs)
    # The app could read another value of a repeated field than the one that would be sent.
    if len(fields) != len(pairs):
        return None
    return {name: fields[name] for name in allowed_fields if name in fields}


def extract_json_fields(body, allowed_fields):
    try:
        # Python accepts NaN and Infinity, which aren't JSON, so such a body falls through.
        data = json.loads(body, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    return {
        name: data[name] for name in allowed_fields if is_form_value(data.get(name))
    }


def reject_constant(name):
    raise ValueError(name)


def is_form_value(value):
    # Integers outside this range don't keep their exact value as an IEEE 754 double. Every
    # float outside it is an integer or infinite, so one comparison covers floats too.
    return isinstance(value, (str, bool)) or (
        isinstance(value, (int, float)) and abs(value) <= MAX_SAFE_INTEGER
    )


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
    except ValueError:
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
    if not isinstance(name, str) or not isinstance(value, str):
        return False
    return bool(HEADER_NAME.fullmatch(name)) and not INVALID_HEADER_VALUE.search(value)
