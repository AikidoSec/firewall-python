"""Exports pre_response_middleware function"""

from aikido_zen.thread.thread_cache import get_cache
from ..functions.request_handler import request_handler


def pre_response_middleware(request):
    """Checks a request before Django's middleware, which can answer it without a view"""
    response = request_handler(stage="pre_response")
    if response:
        # pylint:disable=import-outside-toplevel # We don't want to install this by default
        from django.http import HttpResponse

        # A blocked request never reaches Django's view hook to count the hit.
        get_cache().stats.increment_total_hits()
        return HttpResponse(response[0], status=response[1])
    return None
