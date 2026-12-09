"""Exports set_request_context and run_init_stage functions"""

from weakref import ref

from aikido_zen.context import Context, current_context
from aikido_zen.context.wsgi import wsgi_request_values
from aikido_zen.helpers.logging import logger
from .extract_body import extract_body_from_django_request
from .extract_cookies import extract_cookies_from_django_request
from ..functions.request_handler import request_handler


def set_request_context(request):
    try:
        context = _create_context(request)
        if context is not None:
            setattr(
                request, "_aikido_zen_context", (ref(context), _request_copy(request))
            )
            context.set_as_current_context()
            return
    except Exception as e:
        logger.debug("Exception occurred in set_request_context (Django): %s", e)
    # Otherwise the middleware would run with the previous request's context.
    current_context.set(None)


def run_init_stage(request):
    """Parse request and body, run "init" stage with request_handler"""
    body = extract_body_from_django_request(request)

    # In a separate try-catch we set the context :
    try:
        context = _get_request_context(request) or _create_context(request)
        if context is None:
            return
        # Django caches request.COOKIES, so it is read only after the app's middleware.
        context.set_cookies(extract_cookies_from_django_request(request))
        context.set_body(body)
        context.set_as_current_context()

        # Init stage needs to be run with context already set :
        request_handler(stage="init")
    except Exception as e:
        logger.debug("Exception occurred in run_init_stage function (Django): %s", e)
        current_context.set(None)


def _create_context(request):
    if getattr(request, "scope", None) is not None:
        return Context(req=request.scope, source="django_async")
    if getattr(request, "META", None) is not None:
        return Context(req=request.META, source="django")
    return None


def _get_request_context(request):
    stored = request.__dict__.get("_aikido_zen_context")
    if stored is None:
        return None
    context_ref, copy = stored
    context = context_ref()
    if context is not None and _request_changed(request, copy):
        context.set_request(_request_data(request))
    return context


def _request_changed(request, copy):
    current = _request_copy(request)
    if current == copy:
        return False
    if getattr(request, "scope", None) is not None:
        return True
    # Django adds its own keys to META, such as CSRF_COOKIE, which the parser ignores.
    return wsgi_request_values(current) != wsgi_request_values(copy)


def _request_data(request):
    scope = getattr(request, "scope", None)
    return request.META if scope is None else scope


def _request_copy(request):
    scope = getattr(request, "scope", None)
    if scope is not None:
        # A middleware can change the headers list in place.
        return {**scope, "headers": list(scope.get("headers") or ())}
    return dict(request.META)
