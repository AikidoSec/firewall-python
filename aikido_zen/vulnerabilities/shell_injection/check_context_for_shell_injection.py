"""
This will check the context of the request for shell injection
"""

from aikido_zen.helpers.extract_strings_per_source import extract_strings_per_source
from .detect_shell_injection import detect_shell_injection


def check_context_for_shell_injection(command, operation, context):
    """
    This will check the context of the request for Shell injections
    """
    if not isinstance(command, str):
        # Command must be string to run algorithm
        return {}
    for source, user_inputs in extract_strings_per_source(context):
        for user_input in user_inputs:
            if detect_shell_injection(command, user_input):
                return {
                    "operation": operation,
                    "kind": "shell_injection",
                    "source": source,
                    "pathToPayload": user_inputs[user_input],
                    "metadata": {"command": command},
                    "payload": user_input,
                }
    return {}
