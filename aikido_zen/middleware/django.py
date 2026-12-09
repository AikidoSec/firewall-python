"""Exports AikidoDjangoMiddleware"""

from aikido_zen.context import current_context
from aikido_zen.context.django import django_request_context
from aikido_zen.helpers.logging import logger
from .should_block_request import should_block_request


class AikidoDjangoMiddleware:
    """Middleware for rate-limiting and user blocking for django"""

    def __init__(self, get_response):
        self.get_response = get_response
        try:
            from django.http import HttpResponse

            self.HttpResponse = HttpResponse
        except ImportError:
            logger.warning(
                "django.http import not working, aikido rate-limiting middleware not running."
            )

    def __call__(self, request):
        context = current_context.get()
        if context and context.source in ("django", "django_async"):
            current_context.set(django_request_context(request, context))
        result = should_block_request()
        if result["block"] is not True or self.HttpResponse is None:
            return self.get_response(request)

        # A short-circuited request never reaches Django's view hook to count the hit.
        from aikido_zen.sources.functions.request_handler import request_handler

        request_handler(stage="init")
        if result["type"] == "ratelimited":
            message = "You are rate limited by Zen."
            if result["trigger"] == "ip" and result["ip"]:
                message += " (Your IP: " + result["ip"] + ")"
            response = self.HttpResponse(message, content_type="text/plain", status=429)
            if result["retry_after_seconds"]:
                response["Retry-After"] = str(result["retry_after_seconds"])
            return response

        if result["type"] == "blocked":
            return self.HttpResponse(
                "You are blocked by Zen.", content_type="text/plain", status=403
            )

        logger.debug("Unknown type for blocking request: %s", result["type"])
        return self.get_response(request)
