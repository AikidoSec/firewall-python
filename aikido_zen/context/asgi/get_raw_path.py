"""Exports get_raw_path"""

from urllib.parse import quote


def get_raw_path(scope):
    """Returns the path as the client sent it, without query or fragment, or None."""
    raw_path = scope.get("raw_path")
    if raw_path is None:
        # The ASGI path is percent-decoded UTF-8, so encode and quote it again.
        return quote(scope["path"].encode("utf-8"), safe="/:@!$&'()*+,;=")
    path = raw_path.decode("latin-1").split("?", 1)[0].split("#", 1)[0]
    return path if path.startswith("/") else None
