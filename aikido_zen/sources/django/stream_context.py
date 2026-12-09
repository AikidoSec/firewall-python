"""Exports keep_context_for_stream"""

from aikido_zen.context import current_context
from aikido_zen.helpers.logging import logger


def keep_context_for_stream(response):
    """
    A streamed body is read after get_response returns, so each chunk gets the
    request's context back
    """
    if not getattr(response, "streaming", False):
        return
    try:
        context = current_context.get()
        fields = vars(response)
        iterator = fields.get("_iterator")
        if context is None or iterator is None:
            return
        chunks = _async_chunks if getattr(response, "is_async", False) else _chunks
        # Setting streaming_content would clear FileResponse.file_to_stream, which
        # servers use to send the file with sendfile.
        fields["_iterator"] = chunks(iterator, context)
    except Exception as e:
        logger.debug("Exception occurred in keep_context_for_stream (Django): %s", e)


def _chunks(iterator, context):
    while True:
        previous = current_context.get()
        current_context.set(context)
        try:
            chunk = next(iterator)
        except StopIteration:
            return
        finally:
            current_context.set(previous)
        yield chunk


async def _async_chunks(iterator, context):
    next_chunk = iterator.__anext__
    while True:
        previous = current_context.get()
        current_context.set(context)
        try:
            chunk = await next_chunk()
        except StopAsyncIteration:
            return
        finally:
            current_context.set(previous)
        yield chunk
