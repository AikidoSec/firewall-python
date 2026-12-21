"""Exports run_init_stage function"""

from aikido_zen.context import current_context
from aikido_zen.context.django import django_request_context
from aikido_zen.helpers.logging import logger
from .extract_body import extract_body_from_django_request
from .extract_cookies import extract_cookies_from_django_request


def run_init_stage(request):
    """Parse the request again after the middleware, with its body and cookies"""
    try:
        context = django_request_context(request, current_context.get())
        current_context.set(context)
        if context is None:
            return
        context.set_body(extract_body_from_django_request(request))
        context.set_cookies(extract_cookies_from_django_request(request))
    except Exception as e:
        logger.debug("Exception occurred in run_init_stage function (Django): %s", e)
