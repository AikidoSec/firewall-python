"""Wraps starlette.applications for initial request_handler"""

from aikido_zen.context import Context
from ..functions.request_handler import request_handler
from ...helpers.get_argument import get_argument
from ...helpers.modify_arguments import modify_arguments
from ...sinks import on_import, patch_function, before_modify_return


def _report_status(scope, send):
    async def send_and_report(message):
        # Zen's own block responses don't count as responses to a scanner.
        if message.get("type") == "http.response.start" and not scope.get(
            "aikido_zen.blocked"
        ):
            request_handler(stage="post_response", status_code=message.get("status", 0))
        await send(message)

    return send_and_report


@before_modify_return
def _call(func, instance, args, kwargs):
    scope = get_argument(args, kwargs, 0, "scope")
    if not hasattr(scope, "get") or scope.get("type") != "http":
        return
    if scope.get("aikido_zen.reports_status"):
        return  # A mounted app shares the scope of the app around it, which set up the request.
    scope["aikido_zen.reports_status"] = True

    new_context = Context(req=scope, source="starlette")
    new_context.set_as_current_context()
    request_handler(stage="init")
    send = get_argument(args, kwargs, 2, "send")
    args, kwargs = modify_arguments(
        args, kwargs, 2, "send", _report_status(scope, send)
    )
    return func(*args, **kwargs)


@on_import("starlette.applications", "starlette", version_requirement="0.16.0")
def patch(m):
    """
    patching module starlette.applications
    - patches: Starlette.__call__
    """
    patch_function(m, "Starlette.__call__", _call)
