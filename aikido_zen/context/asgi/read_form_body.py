"""Exports FormBody"""

from collections import deque

from ..wsgi.read_form_body import parse_form_headers

FORM_HEADERS = {
    b"content-encoding": "HTTP_CONTENT_ENCODING",
    b"content-length": "CONTENT_LENGTH",
    b"content-type": "CONTENT_TYPE",
    b"transfer-encoding": "HTTP_TRANSFER_ENCODING",
}


class FormBody:
    """
    Reads a URL-encoded or JSON body from an ASGI receive callable. The app then receives the
    messages read here again, so that it still reads the whole body.
    """

    def __init__(self, scope, receive):
        self.scope = scope
        self.receive_from_server = receive
        self.messages = deque()

    async def read(self, max_bytes):
        fields = [
            (FORM_HEADERS[name.lower()], value.decode("latin-1"))
            for name, value in self.scope["headers"]
            if name.lower() in FORM_HEADERS
        ]
        headers = dict(fields)
        # The app could read another value of a repeated header than the one checked here.
        if len(headers) < len(fields):
            return None
        form = parse_form_headers(headers, max_bytes)
        if form is None:
            return None
        media_type, length = form

        body = bytearray()
        while len(body) < length:
            message = await self.receive_from_server()
            self.messages.append(message)
            body.extend(message.get("body", b""))
            if not message.get("more_body", False):
                break
        return (media_type, bytes(body)) if len(body) == length else None

    async def receive(self):
        if self.messages:
            return self.messages.popleft()
        return await self.receive_from_server()
