"""Exports function should_block_request"""

from aikido_zen.helpers.logging import logger
from aikido_zen.context import get_current_context
from aikido_zen.thread.thread_cache import get_cache
from aikido_zen.background_process.ipc import IPCClient
from aikido_zen.background_process.commands import should_ratelimit
from aikido_zen.ratelimiting.get_ratelimited_endpoint import get_ratelimited_endpoint
from aikido_zen.helpers.match_endpoints import match_endpoints


def should_block_request(req=None):
    """
    Checks for rate-limiting and checks if the current user is blocked.
    req is the WSGI environ or ASGI scope as the middleware sees it.
    Returns one of:
        {"block": False}
        {"block": True, "type": "blocked", "trigger": "user"}
        {"block": True, "type": "ratelimited", "trigger": "ip" | "user" | "group",
         "ip": str | None, "retry_after_seconds": int | None}
    retry_after_seconds is None when no retry can succeed,
    or when the reply came from an older background process.
    """
    try:
        context = get_current_context()
        cache = get_cache()
        if not context or not cache:
            return {"block": False}

        # These indicators allow us to check in core whether the middleware is installed correctly,
        # and to display a warning when a user or group is set after this has run.
        cache.middleware_installed = True
        context.executed_middleware = True
        if req is not None:
            context.update_request(req)
        context.set_as_current_context()

        # Bypassed IPs skip user blocking and rate limiting
        if cache.is_bypassed_ip(context.remote_address):
            return {"block": False}

        # User blocking allows customers to easily take action when attacks are coming from specific accounts
        if context.user and cache.is_user_blocked(context.user["id"]):
            return {"block": True, "type": "blocked", "trigger": "user"}

        route_metadata = context.get_route_metadata()
        endpoints = cache.get_endpoints()
        ipc = IPCClient.get()
        if not ipc or not endpoints:
            return {"block": False}
        matched_endpoints = match_endpoints(route_metadata, endpoints)
        # Ratelimiting :
        if matched_endpoints and get_ratelimited_endpoint(
            matched_endpoints, context.route
        ):
            # As an optimization check if the route is rate limited before sending over IPC
            ratelimit_res = ipc.send_message(
                should_ratelimit.generate(
                    route_metadata=route_metadata,
                    user=context.user,
                    group=context.rate_limit_group,
                    remote_address=context.remote_address,
                ),
            )
            if ratelimit_res["success"] and ratelimit_res["data"]["block"]:
                cache.stats.on_rate_limit()
                return {
                    "block": True,
                    "type": "ratelimited",
                    "trigger": ratelimit_res["data"]["trigger"],
                    "ip": context.remote_address,
                    "retry_after_seconds": ratelimit_res["data"].get(
                        "retry_after_seconds"
                    ),
                }
    except Exception as e:
        logger.debug("Exception occurred in should_block_request: %s", e)
    return {"block": False}
