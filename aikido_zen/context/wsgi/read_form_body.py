"""Exports read_form_body"""

import io

FORM_MEDIA_TYPES = {"application/x-www-form-urlencoded", "application/json"}


def read_form_body(environ, max_bytes):
    """
    Returns the media type and body of a URL-encoded or JSON request of at most `max_bytes`,
    or None. It puts an unread copy of the body back, so that the app still reads the whole body.
    """
    if environ.get("HTTP_CONTENT_ENCODING"):
        return None
    media_type = environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
    if media_type not in FORM_MEDIA_TYPES:
        return None
    # Only a body with a known length is read, so that a large or chunked upload is never
    # buffered here. Some servers keep Content-Length on a chunked body, where it isn't its length.
    if environ.get("HTTP_TRANSFER_ENCODING"):
        return None
    try:
        length = int(environ.get("CONTENT_LENGTH") or "")
    except ValueError:
        return None
    if not 0 <= length <= max_bytes:
        return None

    body = environ["wsgi.input"].read(length)
    environ["wsgi.input"] = io.BytesIO(body)
    return media_type, body
