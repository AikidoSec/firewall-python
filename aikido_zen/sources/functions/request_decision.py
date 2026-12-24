"""Exports decide_wsgi and decide_asgi"""

from functools import partial

from aikido_zen.context.asgi.get_raw_path import get_raw_path as get_asgi_raw_path
from aikido_zen.context.asgi.read_form_body import FormBody
from aikido_zen.context.wsgi.get_raw_path import get_raw_path
from aikido_zen.context.wsgi.read_form_body import read_form_body
import aikido_zen.sources.functions.request_handler as funcs
from .sidequest import try_sidequest, try_sidequest_async


def decide_wsgi(context, environ, read_body=None):
    """
    Checks a request before the app. Returns a Decoy to serve, a (message, status) block, or
    None to run the app. `read_body` reads a Sidequest form, by default from the environ.
    """
    blocked = funcs.request_handler(stage="pre_response")
    if blocked is not None:
        return blocked
    if context and context.sidequest_settings:
        read_body = read_body or partial(read_form_body, environ)
        decoy = try_sidequest(context, get_raw_path(environ), read_body)
        if decoy is not None:
            return decoy
    # "init" counts the request. Blocks and decoys aren't app requests, so they return before it.
    funcs.request_handler(stage="init")
    return None


async def decide_asgi(context, scope, receive=None, read_body=None):
    """
    decide_wsgi for an ASGI app, which by default reads a Sidequest form from `receive`.
    Also returns the receive that the app reads its body from.
    """
    blocked = funcs.request_handler(stage="pre_response")
    if blocked is not None:
        return blocked, receive
    if context and context.sidequest_settings:
        if read_body is None:
            form_body = FormBody(scope, receive)
            read_body, receive = form_body.read, form_body.receive
        decoy = await try_sidequest_async(context, get_asgi_raw_path(scope), read_body)
        if decoy is not None:
            return decoy, receive
    funcs.request_handler(stage="init")
    return None, receive
