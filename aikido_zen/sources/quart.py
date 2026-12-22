from aikido_zen.context import Context, get_current_context
from aikido_zen.context.asgi.get_raw_path import get_raw_path
from aikido_zen.context.asgi.read_form_body import FormBody
from aikido_zen.middleware.asgi import send_status_code_and_text
from .functions.request_handler import request_handler
from .functions.sidequest import send_decoy, try_sidequest_async
from ..helpers.get_argument import get_argument
from ..helpers.keep_all_values import keep_all_values
from ..helpers.logging import logger
from ..sinks import on_import, patch_function, before_async, before_modify_return


@before_modify_return
def _call(func, instance, args, kwargs):
    scope = get_argument(args, kwargs, 0, "scope")
    if not scope or scope.get("type") != "http":
        return
    receive = get_argument(args, kwargs, 1, "receive")
    send = get_argument(args, kwargs, 2, "send")

    new_context = Context(req=scope, source="quart")
    return _with_request_context(func, scope, receive, send, new_context)


@before_async
async def _handle_request_before(func, instance, args, kwargs):
    context = get_current_context()
    if not context:
        return

    request = get_argument(args, kwargs, 0, "request")
    if not request:
        return

    try:
        form = await request.form
        if request.is_json:
            context.set_body(await request.get_json())
        elif form:
            context.set_body(keep_all_values(form))
        else:
            data = await request.data
            context.set_body(data)
    except Exception as e:
        # A body Quart cannot parse must not skip the steps below.
        logger.debug("Exception occurred whilst reading quart body : %s", e)
        context.set_body(await request.get_data())
    context.cookies = keep_all_values(request.cookies)
    context.set_as_current_context()


async def _handle_request_after(func, instance, args, kwargs):
    # pylint:disable=import-outside-toplevel # We don't want to install this by default
    from werkzeug.exceptions import HTTPException

    try:
        response = await func(*args, **kwargs)
        if hasattr(response, "status_code"):
            request_handler(stage="post_response", status_code=response.status_code)
        return response
    except HTTPException as e:
        request_handler(stage="post_response", status_code=e.code)
        raise e


async def _with_request_context(app, scope, receive, send, context):
    context.set_as_current_context()
    pre_response = request_handler(stage="pre_response")
    if context.sidequest_settings:
        form_body = FormBody(scope, receive)
        decoy = await try_sidequest_async(context, get_raw_path(scope), form_body.read)
        if decoy is not None:
            # Return before the request is counted, because decoys aren't app requests.
            return await send_decoy(send, decoy)
        receive = form_body.receive
    request_handler(stage="init")
    if pre_response:
        return await send_status_code_and_text(send, pre_response)
    return await app(scope, receive, send)


@on_import("quart.app", "quart")
def patch(m):
    """
    patching module quart.app
    - patches Quart.__call__ (creates Context, blocks requests, serves Sidequest decoys)
    - patches Quart.handle_request (Stores body/cookies, checks status code)
    """
    patch_function(m, "Quart.__call__", _call)
    patch_function(m, "Quart.handle_request", _handle_request_before)
    patch_function(m, "Quart.handle_request", _handle_request_after)
