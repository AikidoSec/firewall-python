"""Exports respond"""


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
