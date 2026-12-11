from aikido_zen.context import Context
from aikido_zen.helpers.build_route_from_url import build_route_from_url
from aikido_zen.helpers.quote_path_delimiters import unquote_path_delimiters
from aikido_zen.vulnerabilities.attack_wave_detection.is_web_scan_method import (
    is_web_scan_method,
)
from aikido_zen.vulnerabilities.attack_wave_detection.is_web_scan_path import (
    is_web_scan_path,
)
from aikido_zen.vulnerabilities.attack_wave_detection.query_params_contain_dangerous_strings import (
    query_params_contain_dangerous_strings,
)


def is_web_scanner(context: Context, status_code: int) -> bool:
    if context.method and is_web_scan_method(context.method):
        return True
    if context.route and is_web_scan_path(context.route, status_code):
        return True
    if _route_cut_at_a_delimiter_is_web_scan_path(context, status_code):
        return True
    if query_params_contain_dangerous_strings(context):
        return True
    return False


def _route_cut_at_a_delimiter_is_web_scan_path(context, status_code):
    # A scanner can end its path with ;, ? or # to hide the file name, as in /backup.sql;x
    if not context.url or "%" not in context.url:
        return False
    cut_route = build_route_from_url(unquote_path_delimiters(context.url))
    return bool(cut_route) and is_web_scan_path(cut_route, status_code)
