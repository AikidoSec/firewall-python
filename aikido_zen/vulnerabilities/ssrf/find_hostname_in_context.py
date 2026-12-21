"""
Mainly exports function `find_hostname_in_context`
"""

from itertools import filterfalse

from aikido_zen.helpers.extract_strings_from_context import extract_strings_per_source
from .find_hostname_in_userinput import find_hostname_in_userinput
from .get_hostname_options import get_hostname_options
from .is_request_to_itself import is_request_to_itself
from ...context import Context


def find_hostname_in_context(hostname, context: Context, port):
    """Tries to locate the given hostname from context"""
    if not isinstance(hostname, str) or not isinstance(port, int):
        # Validate hostname and port input
        return None

    # Skip requests to the app's own host, which often shows up in headers like `Host`,
    # but only behind a trusted proxy, because otherwise the client controls that host.
    if context.is_behind_trusted_proxy and is_request_to_itself(
        context.url, hostname, port
    ):
        return None

    # Gets the different hostname options: with/without punycode, with/without brackets for IPv6
    hostname_options = get_hostname_options(hostname)

    # urlparse leaves 2130706433 as-is instead of converting it to 127.0.0.1,
    # so a decimal input can only match a decimal hostname. If parsing starts
    # normalizing numeric addresses, skipping these inputs could miss matches.
    numeric_host = any(host.isdecimal() for host in hostname_options)
    for source, user_inputs in extract_strings_per_source(context):
        inputs = (
            user_inputs if numeric_host else filterfalse(str.isdecimal, user_inputs)
        )
        for user_input in inputs:
            if find_hostname_in_userinput(user_input, hostname_options, port):
                return {
                    "source": source,
                    "pathToPayload": user_inputs[user_input],
                    "payload": user_input,
                }
