"""Exports get_raw_path"""

from urllib.parse import quote


def get_raw_path(environ):
    """
    Returns the path as the client sent it, without the query string, or None.
    PATH_INFO is already percent-decoded, so use the raw request target that most servers keep.
    """
    target = environ.get("RAW_URI") or environ.get("REQUEST_URI")
    if target is None:
        path = environ.get("SCRIPT_NAME", "") + environ.get("PATH_INFO", "")
        # WSGI decodes the path as Latin-1 (PEP 3333), so this gives back the original bytes.
        return quote(path.encode("latin-1", "replace"), safe="/:@!$&'()*+,;=")
    path = target.split("?", 1)[0].split("#", 1)[0]
    return path if path.startswith("/") else None
