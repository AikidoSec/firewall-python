from types import MethodType

from aikido_zen.context import current_context
from aikido_zen.helpers.logging import logger

# Django turns these into bytes without running application code.
_PLAIN_CHUNKS = (bytes, str, memoryview)


def keep_context_for_stream(response):
    """
    A streamed body is read and closed after get_response returns, so each chunk,
    file read and closer get the request's context back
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
        holder = [context]
        # Setting streaming_content would clear FileResponse.file_to_stream, which
        # servers use to send the file with sendfile.
        fields["_iterator"] = chunks(iterator, holder, response.make_bytes)
        closers = fields.get("_resource_closers")
        if closers is not None:
            # On close, the cleanup gets the request's context, which is then released.
            closers[:] = [_with_context(closer, holder) for closer in closers]
            closers.append(holder.clear)
        _keep_context_for_file_reads(fields.get("file_to_stream"), holder)
    except Exception as e:
        logger.debug("Exception occurred in keep_context_for_stream (Django): %s", e)


def _keep_context_for_file_reads(file, holder):
    # The server's file_wrapper calls read() outside the chunks. Only a Python read()
    # needs the context. Django's File only passes on the stored file's read().
    for target in (file, getattr(file, "file", None)):
        read = getattr(target, "read", None)
        if isinstance(read, MethodType):
            try:
                target.read = _with_context(read, holder)
                return
            except AttributeError:
                pass


def _chunks(iterator, holder, make_bytes):
    while True:
        previous = current_context.get()
        current_context.set(holder[0] if holder else None)
        try:
            chunk = next(iterator)
            # Django would turn a lazy string into bytes outside the request's context.
            if not isinstance(chunk, _PLAIN_CHUNKS):
                chunk = make_bytes(chunk)
        except StopIteration:
            return
        finally:
            current_context.set(previous)
        yield chunk


def _with_context(func, holder):
    def call(*args, **kwargs):
        previous = current_context.get()
        current_context.set(holder[0] if holder else None)
        try:
            return func(*args, **kwargs)
        finally:
            current_context.set(previous)

    return call


async def _async_chunks(iterator, holder, make_bytes):
    next_chunk = iterator.__anext__
    while True:
        previous = current_context.get()
        current_context.set(holder[0] if holder else None)
        try:
            chunk = await next_chunk()
            if not isinstance(chunk, _PLAIN_CHUNKS):
                chunk = make_bytes(chunk)
        except StopAsyncIteration:
            return
        finally:
            current_context.set(previous)
        yield chunk
