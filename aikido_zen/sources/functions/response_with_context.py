from aikido_zen.context import current_context


def keep_context_for_body(response, environ):
    """
    The server reads and closes the body after the app returns, so each chunk and the
    close get the request's context back
    """
    file_wrapper = environ.get("wsgi.file_wrapper")
    if (
        isinstance(response, (list, tuple))
        or hasattr(response, "read")
        or (isinstance(file_wrapper, type) and isinstance(response, file_wrapper))
    ):
        # No app code runs while these are sent, and servers use sendfile or the length
        # only on the object the app returned.
        return response
    return _ResponseWithContext(response, current_context.get())


class _ResponseWithContext:
    def __init__(self, response, context):
        self._response = response
        self._chunks = None
        self._context = context

    def __iter__(self):
        return self

    def __next__(self):
        token = current_context.set(self._context)
        try:
            if self._chunks is None:
                self._chunks = iter(self._response)
            return next(self._chunks)
        finally:
            current_context.reset(token)

    def close(self):
        # Released on close, because an exception the app keeps can hold this object
        # until garbage collection.
        context, self._context = self._context, None
        close = getattr(self._response, "close", None)
        if close is None:
            return
        token = current_context.set(context)
        try:
            close()
        finally:
            current_context.reset(token)
