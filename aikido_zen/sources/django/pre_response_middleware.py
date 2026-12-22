"""Exports pre_response_middleware and respond"""

from ..functions.request_handler import request_handler


def pre_response_middleware(request):
    """Checks a request before Django's middleware, which can answer it without a view"""
    response = request_handler(stage="pre_response")
    if response:
        return respond(request, response[0], response[1])
    return None


def respond(request, content, status, headers=()):
    """Returns a response for a request that never reaches get_response"""
    # pylint:disable=import-outside-toplevel # We don't want to install this by default
    from django.http import HttpResponse

    response = HttpResponse(content, status=status)
    for name, value in headers:
        response[name] = value
    closers = getattr(response, "_resource_closers", None)
    if closers is not None:
        # get_response adds this closer.
        closers.append(request.close)
    return response
