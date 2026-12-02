"""Exports set_request_context and run_init_stage functions"""

from weakref import ref

from aikido_zen.context import Context, current_context
from aikido_zen.helpers.get_ip_from_request import get_ip_header_name
from aikido_zen.helpers.logging import logger
from .extract_body import extract_body_from_django_request
from .extract_cookies import extract_cookies_from_django_request
from ..functions.request_handler import request_handler


def set_request_context(request):
    try:
        context = _create_context(request)
        if context is not None:
            # Old requests may outlive their response; avoid retaining our captured data.
            setattr(
                request,
                "_aikido_zen_context",
                (ref(context), _request_values(request)),
            )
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
        context = _get_request_context(request)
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


def _get_request_context(request):
    stored = request.__dict__.get("_aikido_zen_context")
    if stored is None:
        return None
    context = stored[0]()
    # A middleware can set the client IP or rewrite the path after the context was
    # created, and the route and IP checks after the middleware must see that.
    if context is not None and _request_values(request) != stored[1]:
        scope = getattr(request, "scope", None)
        context.set_request(request.META if scope is None else scope)
        context.set_cookies(extract_cookies_from_django_request(request))
        context.parsed_userinput = {}
        context.protection_forced_off = None
    return context


def _request_values(request):
    # The method, URL and client IP of the context come from these values.
    scope = getattr(request, "scope", None)
    if scope is not None:
        return (
            scope.get("method"),
            scope.get("root_path"),
            scope.get("path"),
            scope.get("query_string"),
            scope.get("client"),
            # A copy, because a middleware can change the list in place.
            list(scope.get("headers") or ()),
        )
    meta = request.META
    return (
        meta.get("REQUEST_METHOD"),
        meta.get("SCRIPT_NAME"),
        meta.get("PATH_INFO"),
        meta.get("QUERY_STRING"),
        meta.get("REMOTE_ADDR"),
        meta.get("HTTP_HOST"),
        meta.get("HTTP_" + get_ip_header_name().upper().replace("-", "_")),
    )
