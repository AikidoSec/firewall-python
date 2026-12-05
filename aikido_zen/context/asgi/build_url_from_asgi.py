"""Exports `build_url_from_asgi`"""

from aikido_zen.helpers.quote_path_delimiters import quote_path_delimiters


def build_url_from_asgi(scope):
    """Builds a URL from the different parts of the ASGI scope"""
    scheme = scope["scheme"]

    server = scope["server"]
    if not server:
        return
    # server[0] : Host, server[1] : Port
    host = f"{server[0]}:{server[1]}"

    root_path = scope.get("root_path", "")
    path = scope.get("path", "")
    uri = quote_path_delimiters(path.replace(root_path, "", 1))
    return f"{scheme}://{host}{uri}"
