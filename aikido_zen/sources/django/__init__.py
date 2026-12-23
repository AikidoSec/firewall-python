"""`Django` source module"""

from functools import partial
from aikido_zen.context import current_context
from aikido_zen.context.django import django_request_context
from ..functions.request_handler import request_handler
from ..functions.request_decision import decide_asgi, decide_wsgi
from ..functions.sidequest import Decoy
from .run_init_stage import run_init_stage
from .stream_context import keep_context_for_stream
from .pre_response_middleware import respond
from .extract_body import read_form_body, read_form_body_async
from ...helpers.get_argument import get_argument
from ...sinks import on_import, patch_function, before, before_async


@before
def _get_response_before(func, instance, args, kwargs):
    request = get_argument(args, kwargs, 0, "request")

    run_init_stage(request)


@before_async
async def _get_response_async_before(func, instance, args, kwargs):
    request = get_argument(args, kwargs, 0, "request")

    run_init_stage(request)


def _with_request_context(func, instance, args, kwargs):
    request = get_argument(args, kwargs, 0, "request")
    context = django_request_context(request)
    token = current_context.set(context)
    try:
        read_body = partial(read_form_body, request)
        decision = decide_wsgi(context, request.META, read_body)
        if isinstance(decision, Decoy):
            return respond(request, decision.body, decision.status, decision.headers)
        response = respond(request, *decision) if decision else func(*args, **kwargs)
        # A middleware can answer any path, for example with a redirect to HTTPS, so
        # only a request that matched a URL pattern adds a route.
        request_handler(
            stage="post_response",
            status_code=response.status_code,
            discover_route=request.resolver_match is not None,
        )
        keep_context_for_stream(response)
        return response
    finally:
        current_context.reset(token)


async def _with_request_context_async(func, instance, args, kwargs):
    request = get_argument(args, kwargs, 0, "request")
    context = django_request_context(request)
    token = current_context.set(context)
    try:
        read_body = partial(read_form_body_async, request)
        decision, _ = await decide_asgi(context, request.scope, read_body=read_body)
        if isinstance(decision, Decoy):
            return respond(request, decision.body, decision.status, decision.headers)
        response = (
            respond(request, *decision) if decision else await func(*args, **kwargs)
        )
        request_handler(
            stage="post_response",
            status_code=response.status_code,
            discover_route=request.resolver_match is not None,
        )
        keep_context_for_stream(response)
        return response
    finally:
        current_context.reset(token)


@on_import("django.core.handlers.base", "django")
def patch(m):
    """
    Patch for _get_response (WSGI) and _get_response_async (ASGI)
    - before: Read the body after the application has configured its upload handlers
    Patch for get_response (WSGI) and get_response_async (ASGI)
    - Block by IP and user agent before the middleware, which can answer a request itself
    - Answer a request from a Sidequest IP with a decoy, before the middleware
    - Scope the context to the middleware chain and the chunks of a streamed body
    - Check the response code of every response to see if the route should be analyzed
    # https://github.com/django/django/blob/5865ff5adcf64da03d306dc32b36e87ae6927c85/django/core/handlers/base.py#L174
    """
    patch_function(m, "BaseHandler._get_response", _get_response_before)
    patch_function(m, "BaseHandler._get_response_async", _get_response_async_before)
    patch_function(m, "BaseHandler.get_response", _with_request_context)
    patch_function(m, "BaseHandler.get_response_async", _with_request_context_async)
