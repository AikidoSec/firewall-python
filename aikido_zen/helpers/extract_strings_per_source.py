from aikido_zen.context import UINPUT_SOURCES
from .extract_strings_from_user_input import extract_strings_from_user_input_cached


def extract_strings_per_source(context):
    """Yield each source and its mapping of input strings to payload paths."""
    for source in UINPUT_SOURCES:
        if not hasattr(context, source):
            continue
        inputs = extract_strings_from_user_input_cached(
            getattr(context, source), source
        )
        if inputs:
            yield source, inputs
