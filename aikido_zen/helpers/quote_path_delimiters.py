"""
Helper function file, see function definitions for more info
"""

_NEEDS_QUOTING = (";", "?", "#", "%3B", "%3F", "%23", "%25")
_QUOTED = str.maketrans({"%": "%25", ";": "%3B", "?": "%3F", "#": "%23"})


def quote_path_delimiters(path):
    """
    Servers decode the path, so a decoded ;, ? or # would end it when the URL is parsed
    again. This percent-encodes %, ;, ? and # so the path stays whole inside a URL.
    A path without ;, ? or # or an escape sequence like %3B stays as it is, so its route
    does not change, and a URL that was not quoted holds nothing that
    unquote_path_delimiters would rewrite.
    """
    # Checking the single characters first is faster, and few paths contain them.
    if ("%" in path or ";" in path or "?" in path or "#" in path) and any(
        part in path for part in _NEEDS_QUOTING
    ):
        return path.translate(_QUOTED)
    return path


def unquote_path_delimiters(url):
    """Reverses quote_path_delimiters"""
    url = url.replace("%3B", ";").replace("%3F", "?").replace("%23", "#")
    return url.replace("%25", "%")
