"""`Django` source module"""

from aikido_zen.context import current_context
from ..functions.request_handler import request_handler
from .run_init_stage import run_init_stage
from .pre_response_middleware import (
    pre_response_middleware,
    pre_response_middleware_async,
)
from ...helpers.get_argument import get_argument
from ...sinks import on_import, patch_function, before, after, before_async, after_async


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


def _end_request_context(sender, **kwargs):
    # Only the handlers set the sender. Closing another response in a view must not end the request.
    if sender is not None:
        current_context.set(None)


@on_import("django.core.handlers.base", "django")
def patch(m):
    """
    Patch for _get_response (WSGI) and _get_response_async (ASGI)
    - before: Parse body, create context & add middleware to run before a response
    - after: Check response code to see if route should be analyzed
    - receiver: End the context when the response is closed (request_finished)
    # https://github.com/django/django/blob/5865ff5adcf64da03d306dc32b36e87ae6927c85/django/core/handlers/base.py#L174
    """
    patch_function(m, "BaseHandler._get_response", _get_response_before)
    patch_function(m, "BaseHandler._get_response", _get_response_after)
    patch_function(m, "BaseHandler._get_response_async", _get_response_async_before)
    patch_function(m, "BaseHandler._get_response_async", _get_response_async_after)

    from django.core.signals import request_finished

    request_finished.connect(
        _end_request_context, dispatch_uid="aikido_zen_end_request_context"
    )
