"""Exports run_init_stage function"""

from aikido_zen.context import current_context
from aikido_zen.context.django import django_request_context
from aikido_zen.helpers.logging import logger
from .extract_body import extract_body_from_django_request
from .extract_cookies import extract_cookies_from_django_request
from ..functions.request_handler import request_handler


def run_init_stage(request):
    """Parse request and body, run "init" stage with request_handler"""
    try:
        context = django_request_context(request, current_context.get())
        current_context.set(context)
        if context is None:
            return
        context.set_body(extract_body_from_django_request(request))
        context.set_cookies(extract_cookies_from_django_request(request))

        # Init stage needs to be run with context already set :
        request_handler(stage="init")
    except Exception as e:
        logger.debug("Exception occurred in run_init_stage function (Django): %s", e)
