"""Exports extract_strings_from_context function"""

from aikido_zen.context import UINPUT_SOURCES as SOURCES
from .extract_strings_from_user_input import extract_strings_from_user_input_cached


def extract_strings_from_context(context):
    """
    Iterates over all sources and generates array :
    [(userinput, path, source), ...]
    """
    results = []
    for source, user_inputs in extract_strings_per_source(context):
        for user_input, path in user_inputs.items():
            if user_input is not None and path is not None:
                results.append((user_input, path, source))
    return results


def extract_strings_per_source(context):
    """Returns [(source, {userinput: path}), ...] for every source of the context"""
    results = []
    for source in SOURCES:
        if hasattr(context, source):
            user_inputs = extract_strings_from_user_input_cached(
                getattr(context, source), source
            )
            results.append((source, user_inputs))
    return results
