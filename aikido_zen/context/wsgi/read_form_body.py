"""Exports read_form_body and parse_form_headers"""

import io

FORM_MEDIA_TYPES = {"application/x-www-form-urlencoded", "application/json"}


def parse_form_headers(environ, max_bytes):
    """
    Returns the media type and length of a URL-encoded or JSON body of at most `max_bytes`,
    or None. `environ` holds the request headers under their WSGI names.
    """
    if environ.get("HTTP_CONTENT_ENCODING"):
        return None
    media_type = environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
    if media_type not in FORM_MEDIA_TYPES:
        return None
    # Some servers keep Content-Length on a chunked body, where it isn't the body's length.
    if environ.get("HTTP_TRANSFER_ENCODING"):
        return None
    try:
        length = int(environ.get("CONTENT_LENGTH") or "")
    except ValueError:
        return None
    if not 0 <= length <= max_bytes:
        return None
    return media_type, length


def read_form_body(environ, max_bytes):
    """
    Returns the media type and body of a URL-encoded or JSON request of at most `max_bytes`,
    or None. It puts an unread copy of the body back, so that the app still reads the whole body.
    """
    form = parse_form_headers(environ, max_bytes)
    if form is None:
        return None
    media_type, length = form

    # A WSGI read can return fewer bytes than asked for, so read until the body ends.
    stream = environ["wsgi.input"]
    body = bytearray()
    while len(body) < length:
        chunk = stream.read(length - len(body))
        if not chunk:
            break
        body.extend(chunk)
    body = bytes(body)
    environ["wsgi.input"] = io.BytesIO(body)
    return (media_type, body) if len(body) == length else None
