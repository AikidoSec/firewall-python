"""Exports try_sidequest, try_sidequest_async, try_sidequest_asgi and send_decoy"""

import asyncio
import base64
import concurrent.futures
import json
import os
import re
import threading
import time
from collections import namedtuple
from urllib.parse import parse_qsl
from wsgiref.util import is_hop_by_hop

import aikido_zen.background_process.requests as requests
from aikido_zen.context.asgi.get_raw_path import get_raw_path
from aikido_zen.context.asgi.read_form_body import FormBody
from aikido_zen.helpers.is_protection_forced_off_cached import (
    is_protection_forced_off_cached,
)
from aikido_zen.helpers.logging import logger
from aikido_zen.helpers.token import get_token_from_env
from aikido_zen.helpers.urls.get_api_url import get_api_url
from .request_handler import outer_request_state

Decoy = namedtuple("Decoy", ["status", "headers", "body"])

# Content-Length is set from the decoded body, no trailer is sent, and decoys are never cached.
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


def try_sidequest(context, raw_path, read_body):
    """
    Returns a decoy for a request from a Sidequest IP, or None to run the app as usual.
    `context` has `sidequest_settings`, and `raw_path` is the path as the client sent it,
    without the query string. A HEAD decoy keeps its body, like the app's own responses, so
    that the server drops it the same way and still sends the real Content-Length.
    `read_body(max_bytes)` returns the media type and body of a possible form, or None. It
    is only called when Aikido answers with a form, and only the fields it asks for are sent.
    """
    decoy_request = decoy_request_for(context, raw_path)
    if decoy_request is None:
        return None
    try:
        return parse_decoy(
            fetch_decoy(decoy_request, read_body, context.sidequest_settings)
        )
    except Exception as e:
        logger.debug("Failed to serve Sidequest decoy: %s", type(e).__name__)
        return None


async def try_sidequest_async(context, raw_path, read_body):
    """try_sidequest for an app on an asyncio loop, where `read_body` is a coroutine function"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        # Starlette and Quart also run on Trio, which has no asyncio loop to wait on.
        return None
    decoy_request = decoy_request_for(context, raw_path)
    if decoy_request is None:
        return None
    try:
        return parse_decoy(
            await fetch_decoy_async(
                decoy_request, read_body, context.sidequest_settings
            )
        )
    except Exception as e:
        logger.debug("Failed to serve Sidequest decoy: %s", type(e).__name__)
        return None


def decoy_request_for(context, raw_path):
    """Returns what Aikido gets to look up the request, or None when the request has no lookup"""
    if not raw_path:
        return None
    if is_protection_forced_off_cached(context):
        return None
    # An app mounted in a Starlette app sees the same request, which already had its lookup.
    outer_request = outer_request_state.get()
    if outer_request is not None:
        if outer_request.get("tried_sidequest"):
            return None
        outer_request["tried_sidequest"] = True
    return {
        "ipAddress": context.remote_address,
        "method": context.method,
        "path": raw_path,
    }


async def try_sidequest_asgi(context, scope, receive):
    """try_sidequest_async for an ASGI app. Returns the decoy or None, and the app's receive."""
    form_body = FormBody(scope, receive)
    decoy = await try_sidequest_async(context, get_raw_path(scope), form_body.read)
    return decoy, form_body.receive


async def send_decoy(send, decoy):
    headers = [
        (name.lower().encode("latin-1"), value.encode("latin-1"))
        for name, value in decoy.headers
    ]
    await send(
        {"type": "http.response.start", "status": decoy.status, "headers": headers}
    )
    await send({"type": "http.response.body", "body": decoy.body, "more_body": False})


def fetch_decoy(decoy_request, read_body, settings):
    """Returns Aikido's answer, or None when it doesn't arrive in time"""
    token = get_token_from_env()
    if not token:
        return None
    if not inflight_requests.start(settings["maxInflightRequests"]):
        return None

    deadline = time.monotonic() + settings["responseTimeoutMs"] / 1000
    call = start_call(token, deadline, "response", decoy_request)
    try:
        answer = wait_for_answer(call, deadline)
        form = parse_form(answer)
        if not form:
            return answer
        # Aikido only answers with a form on its own routes, so no app route waits on this read.
        form_body = read_body(settings["maxBodySizeBytes"])
        submission = submission_for(decoy_request, form, form_body)
        if submission is None:
            return None
        call = start_call(token, deadline, "submit", submission)
        return wait_for_answer(call, deadline)
    finally:
        # Only the last call can still run. It holds the slot until it ends, even past the deadline.
        call.add_done_callback(lambda _: inflight_requests.finish())


async def fetch_decoy_async(decoy_request, read_body, settings):
    """
    fetch_decoy for an event loop, where the body read also ends at the deadline. The calls
    keep threads of their own, because the loop's executor has a fixed number of threads,
    which asyncio's DNS lookups also use, so calls there would wait past their deadline.
    """
    token = get_token_from_env()
    if not token:
        return None
    if not inflight_requests.start(settings["maxInflightRequests"]):
        return None

    deadline = time.monotonic() + settings["responseTimeoutMs"] / 1000
    call = start_call(token, deadline, "response", decoy_request)
    try:
        answer = await wait_for_answer_async(call, deadline)
        form = parse_form(answer)
        if not form:
            return answer
        form_body = await asyncio.wait_for(
            read_body(settings["maxBodySizeBytes"]), deadline - time.monotonic()
        )
        submission = submission_for(decoy_request, form, form_body)
        if submission is None:
            return None
        call = start_call(token, deadline, "submit", submission)
        return await wait_for_answer_async(call, deadline)
    finally:
        call.add_done_callback(lambda _: inflight_requests.finish())


def submission_for(decoy_request, form, form_body):
    """Returns what Aikido gets to check the form, or None when the body has no usable form"""
    if not form_body:
        return None
    fields = extract_form_fields(form_body, form["bodyFields"])
    if fields is None:
        return None
    return {
        "ipAddress": decoy_request["ipAddress"],
        "continuationId": form["continuationId"],
        "bodyFields": fields,
    }


def start_call(token, deadline, route, payload):
    """Posts to Aikido in a thread and returns a Future that resolves to its answer or None"""
    call = concurrent.futures.Future()

    def run():
        data = None
        try:
            # The thread can start late, so it measures the time left itself.
            timeout = deadline - time.monotonic()
            if timeout <= 0:
                return
            res = requests.post(
                get_api_url() + "api/runtime/sidequest/" + route,
                json=payload,
                headers={"Authorization": str(token)},
                timeout=timeout,
            )
            if res.status_code == 200:
                data = res.json()
        except Exception as e:
            logger.debug("Failed to fetch Sidequest decoy: %s", type(e).__name__)
        finally:
            call.set_result(data)

    # A thread gives one deadline for the whole call, DNS included, which a socket timeout doesn't.
    try:
        threading.Thread(target=run, daemon=True).start()
    except RuntimeError:
        call.set_result(None)
    return call


def wait_for_answer(call, deadline):
    try:
        data = call.result(deadline - time.monotonic())
    except concurrent.futures.TimeoutError:
        return None
    return data if time.monotonic() <= deadline else None


async def wait_for_answer_async(call, deadline):
    # asyncio.wait_for would cancel the call, which frees its slot while its thread still runs.
    await asyncio.wait([asyncio.wrap_future(call)], timeout=deadline - time.monotonic())
    return call.result() if call.done() and time.monotonic() <= deadline else None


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
    try:
        if media_type == "application/json":
            # Python accepts NaN and Infinity, which aren't JSON, so such a body falls through.
            fields = json.loads(body, parse_constant=reject_constant)
        else:
            pairs = parse_qsl(
                body.decode("utf-8"), keep_blank_values=True, errors="strict"
            )
            fields = dict(pairs)
            # The app could read another value of a repeated field than the one that would be sent.
            if len(fields) != len(pairs):
                return None
    except (ValueError, RecursionError):
        return None
    if not isinstance(fields, dict):
        return None
    return {
        name: fields[name] for name in allowed_fields if is_form_value(fields.get(name))
    }


def reject_constant(name):
    raise ValueError(name)


def is_form_value(value):
    # Every float beyond this range is an integer or infinite, so one comparison covers floats too.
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
    # RFC 9110 forbids Content-Length on a 204, and on a 304 it must match the 200 response.
    if status not in (204, 304):
        headers.append(("Content-Length", str(len(body))))
    return Decoy(status, headers, body)


def is_valid_header(name, value):
    if not isinstance(name, str) or not isinstance(value, str):
        return False
    return bool(HEADER_NAME.fullmatch(name)) and not INVALID_HEADER_VALUE.search(value)
