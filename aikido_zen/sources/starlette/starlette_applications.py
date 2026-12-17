"""Wraps starlette.applications for initial request_handler"""

from aikido_zen.context import Context
from ..functions.request_handler import request_handler
from ...helpers.get_argument import get_argument
from ...helpers.modify_arguments import modify_arguments
from ...sinks import on_import, patch_function, before_modify_return


def skip_post_response(scope):
    request_state = scope.get("aikido_zen.request")
    # A Router can also run without a Starlette app around it, and then has no request state.
    if request_state is not None:
        request_state["skip_post_response"] = True


def mark_route_matched(scope):
    request_state = scope.get("aikido_zen.request")
    if request_state is not None:
        request_state["route_matched"] = True


def _report_status(request_state, send):
    async def send_and_report(message):
        # Zen's own block responses don't count as responses to a scanner.
        if (
            message.get("type") == "http.response.start"
            and not request_state["skip_post_response"]
        ):
            # A middleware can answer any path, for example with a redirect to HTTPS,
            # and such a path is not one of the app's routes.
            request_handler(
                stage="post_response",
                status_code=message.get("status", 0),
                discover_route=request_state["route_matched"],
            )
        await send(message)

    return send_and_report


@before_modify_return
def _call(func, instance, args, kwargs):
    scope = get_argument(args, kwargs, 0, "scope")
    if not hasattr(scope, "get") or scope.get("type") != "http":
        return
    if "aikido_zen.request" in scope:
        return  # A mounted app shares the request of the app around it, which set it up.
    # A middleware's shallow copy of the scope still holds this same dict.
    request_state = {"skip_post_response": False, "route_matched": False}
    scope["aikido_zen.request"] = request_state

    new_context = Context(req=scope, source="starlette")
    new_context.set_as_current_context()
    request_handler(stage="init")
    send = get_argument(args, kwargs, 2, "send")
    new_args, new_kwargs = modify_arguments(
        args, kwargs, 2, "send", _report_status(request_state, send)
    )
    return func(*new_args, **new_kwargs)


@on_import("starlette.applications", "starlette", version_requirement="0.16.0")
def patch(m):
    """
    patching module starlette.applications
    - patches: Starlette.__call__
    """
    patch_function(m, "Starlette.__call__", _call)
