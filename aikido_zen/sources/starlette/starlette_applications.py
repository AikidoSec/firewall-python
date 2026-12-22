"""Wraps starlette.applications for initial request_handler"""

from aikido_zen.context import Context, current_context
from aikido_zen.context.asgi.get_raw_path import get_raw_path
from aikido_zen.context.asgi.read_form_body import FormBody
from aikido_zen.middleware.asgi import send_status_code_and_text
from ..functions.request_handler import request_handler, outer_request_state
from ..functions.sidequest import send_decoy, try_sidequest_async
from ...helpers.get_argument import get_argument
from ...sinks import on_import, patch_function, before_modify_return


def get_request_state(scope):
    # A Router can also run without a Starlette app around it, and then has no request state.
    return scope.get("aikido_zen.request", {})


def _report_status(request_state, send):
    async def send_and_report(message):
        # A mounted app has already reported this response.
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


async def _with_request_context(app, scope, receive, send, context, request_state):
    # A middleware can run a second request inside this one, for example by calling the
    # app again after call_next. The reset gives this request its own context back.
    context_token = current_context.set(context)
    state_token = outer_request_state.set(request_state)
    try:
        blocked = request_handler(stage="pre_response")
        if context.sidequest_settings:
            form_body = FormBody(scope, receive)
            raw_path = get_raw_path(scope)
            decoy = await try_sidequest_async(context, raw_path, form_body.read)
            if decoy is not None:
                # Return before the request is counted, because decoys aren't app requests.
                return await send_decoy(send, decoy)
            receive = form_body.receive
        request_handler(stage="init")
        if blocked:
            return await send_status_code_and_text(send, blocked)
        return await app(scope, receive, _report_status(request_state, send))
    finally:
        outer_request_state.reset(state_token)
        current_context.reset(context_token)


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
    receive = get_argument(args, kwargs, 1, "receive")
    send = get_argument(args, kwargs, 2, "send")
    return _with_request_context(func, scope, receive, send, new_context, request_state)


@on_import("starlette.applications", "starlette", version_requirement="0.16.0")
def patch(m):
    """
    patching module starlette.applications
    - patches: Starlette.__call__
    """
    patch_function(m, "Starlette.__call__", _call)
