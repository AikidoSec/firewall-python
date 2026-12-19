"""Exports `build_url_from_wsgi`"""

from aikido_zen.helpers.quote_path_delimiters import quote_path_delimiters


def build_url_from_wsgi(request):
    """Builds a URL from the different parts in a WSGI request"""
    scheme = request["wsgi.url_scheme"]
    uri = quote_path_delimiters(request["PATH_INFO"])

    host = ""
    if "HTTP_HOST" not in request or request["HTTP_HOST"] == "":
        host = request["SERVER_NAME"]
        port = request["SERVER_PORT"]

        host = f"{host}:{port}"
    else:
        host = request["HTTP_HOST"]

    return f"{scheme}://{host}{uri}"
