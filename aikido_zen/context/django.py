from aikido_zen.context import Context
from aikido_zen.helpers.logging import logger


def django_request_context(request, context=None):
    try:
        scope = getattr(request, "scope", None)
        req = request.META if scope is None else scope
        if context is None:
            return Context(
                req=req, source="django" if scope is None else "django_async"
            )
        context.set_request(req)
        return context
    except Exception as e:
        logger.debug("Could not read Django request metadata: %s", e)
        return None
