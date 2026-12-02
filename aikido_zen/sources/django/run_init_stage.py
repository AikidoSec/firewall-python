"""Exports set_request_context and run_init_stage functions"""

from weakref import ref

from aikido_zen.context import Context, current_context
from aikido_zen.helpers.logging import logger
from .extract_body import extract_body_from_django_request
from .extract_cookies import extract_cookies_from_django_request
from ..functions.request_handler import request_handler


def set_request_context(request):
    try:
        context = _create_context(request)
        if context is not None:
            # Old requests may outlive their response; avoid retaining our captured data.
            setattr(request, "_aikido_zen_context", ref(context))
            context.set_as_current_context()
            return
    except Exception as e:
        logger.debug("Exception occurred in set_request_context (Django): %s", e)
    # Otherwise the middleware would run with the previous request's context.
    current_context.set(None)


def run_init_stage(request):
    """Parse the body, run "init" stage with request_handler"""
    body = extract_body_from_django_request(request)

    # In a separate try-catch we set the context :
    try:
        context_ref = request.__dict__.get("_aikido_zen_context")
        context = context_ref() if context_ref is not None else None
        if context is None:
            context = _create_context(request)
        if context is None:
            return
        context.set_body(body)
        context.set_as_current_context()

        # Init stage needs to be run with context already set :
        request_handler(stage="init")
    except Exception as e:
        logger.debug("Exception occurred in run_init_stage function (Django): %s", e)


def _create_context(request):
    if getattr(request, "scope", None) is not None:
        context = Context(req=request.scope, source="django_async")
    elif getattr(request, "META", None) is not None:
        context = Context(req=request.META, source="django")
    else:
        return None
    context.set_cookies(extract_cookies_from_django_request(request))
    return context
