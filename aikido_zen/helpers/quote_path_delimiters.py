import re

# % is escaped too, so that unquote_path_delimiters gives back the decoded path exactly.
_ESCAPES = {
    ";": "%3B",
    "?": "%3F",
    "#": "%23",
    "\t": "%09",
    "\n": "%0A",
    "\r": "%0D",
    "%": "%25",
}
_QUOTED = str.maketrans(_ESCAPES)
_ESCAPE_SEQUENCE = re.compile("|".join(_ESCAPES.values()))
_UNESCAPED = {escape: char for char, escape in _ESCAPES.items()}
_NEEDS_QUOTING = re.compile(r"[;?#\t\n\r]|" + _ESCAPE_SEQUENCE.pattern)


def quote_path_delimiters(path):
    """
    Escapes the characters of a decoded path that urlparse would change: it ends the path
    at ; ? or # and drops tabs and line breaks.
    A path without them, or without an escape sequence like %3B, stays as it is: its
    route does not change, and a URL that was not quoted holds nothing that
    unquote_path_delimiters would rewrite.
    """
    # Few paths contain one of these characters, and checking them first is faster.
    if (
        "%" in path
        or ";" in path
        or "?" in path
        or "#" in path
        or "\n" in path
        or "\r" in path
        or "\t" in path
    ) and _NEEDS_QUOTING.search(path):
        return path.translate(_QUOTED)
    return path


def unquote_path_delimiters(url):
    """Reverses quote_path_delimiters"""
    return _ESCAPE_SEQUENCE.sub(lambda match: _UNESCAPED[match.group()], url)
