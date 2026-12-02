"""`Django` source module"""

from aikido_zen.context import current_context
from ..functions.request_handler import request_handler
from .run_init_stage import run_init_stage, set_request_context
from .stream_context import keep_context_for_stream
from .pre_response_middleware import (
    pre_response_middleware,
    pre_response_middleware_async,
)
from ...helpers.get_argument import get_argument
from ...sinks import on_import, patch_function, before, after, before_async, after_async


@before
def _get_response_start(func, instance, args, kwargs):
    set_request_context(get_argument(args, kwargs, 0, "request"))


@before_async
async def _get_response_async_start(func, instance, args, kwargs):
    set_request_context(get_argument(args, kwargs, 0, "request"))


@before
def _get_response_before(func, instance, args, kwargs):
    request = get_argument(args, kwargs, 0, "request")

    run_init_stage(request)

    if pre_response_middleware not in getattr(instance, "_view_middleware"):
        # The rate limiting middleware needs to be last in the chain.
        # pylint:disable=protected-access
        instance._view_middleware += [pre_response_middleware]


@after
def _get_response_after(func, instance, args, kwargs, return_value):
    if hasattr(return_value, "status_code"):
        request_handler(stage="post_response", status_code=return_value.status_code)


@before_async
async def _get_response_async_before(func, instance, args, kwargs):
    request = get_argument(args, kwargs, 0, "request")

    run_init_stage(request)

    if pre_response_middleware_async not in getattr(instance, "_view_middleware"):
        # pylint:disable=protected-access
        instance._view_middleware += [pre_response_middleware_async]


@after_async
async def _get_response_async_after(func, instance, args, kwargs, return_value):
    if hasattr(return_value, "status_code"):
        request_handler(stage="post_response", status_code=return_value.status_code)


def _end_request_context(func, instance, args, kwargs):
    # The request ends here. A nested request puts the outer request's context back.
    previous = current_context.get()
    try:
        response = func(*args, **kwargs)
        keep_context_for_stream(response)
        return response
    finally:
        current_context.set(previous)


async def _end_request_context_async(func, instance, args, kwargs):
    previous = current_context.get()
    try:
        response = await func(*args, **kwargs)
        keep_context_for_stream(response)
        return response
    finally:
        current_context.set(previous)


@on_import("django.core.handlers.base", "django")
def patch(m):
    """
    Patch for get_response (WSGI) and get_response_async (ASGI)
    - before: Create context, before the middleware chain runs
    Patch for _get_response (WSGI) and _get_response_async (ASGI)
    - before: Parse body, run init stage & add middleware to run before a response
    - after: Check response code to see if route should be analyzed
    Patch for get_response (WSGI) and get_response_async (ASGI)
    - End the context when it returns, keep it for the chunks of a streamed body
    # https://github.com/django/django/blob/5865ff5adcf64da03d306dc32b36e87ae6927c85/django/core/handlers/base.py#L174
    """
    patch_function(m, "BaseHandler.get_response", _get_response_start)
    patch_function(m, "BaseHandler.get_response_async", _get_response_async_start)
    patch_function(m, "BaseHandler._get_response", _get_response_before)
    patch_function(m, "BaseHandler._get_response", _get_response_after)
    patch_function(m, "BaseHandler._get_response_async", _get_response_async_before)
    patch_function(m, "BaseHandler._get_response_async", _get_response_async_after)
    patch_function(m, "BaseHandler.get_response", _end_request_context)
    patch_function(m, "BaseHandler.get_response_async", _end_request_context_async)
