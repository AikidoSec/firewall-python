"""
init.py file for the module to detect NoSQL Injections
"""

import json
import math
from aikido_zen.helpers.is_mapping import is_mapping
from aikido_zen.helpers.build_path_to_payload import build_path_to_payload
from aikido_zen.helpers.try_decode_as_jwt import try_decode_as_jwt
from aikido_zen.context import UINPUT_SOURCES

# Deeper input would overflow the stack and let the request through unchecked.
MAX_TRAVERSAL_DEPTH = 64


class AnyNaN(float):
    """Equals any NaN. A plain NaN never does, so {"$ne": NaN} would never match."""

    def __eq__(self, other):
        return isinstance(other, float) and math.isnan(other)

    def __ne__(self, other):
        return not self == other


ANY_NAN = AnyNaN("nan")


def match_filter_parts_in_user(user_input, filter_parts, path_to_payload=None):
    """
    This tries to match one of the filter parts to a part in user input
    """
    if not path_to_payload:
        path_to_payload = []
    if len(path_to_payload) >= MAX_TRAVERSAL_DEPTH:
        return {"match": False}
    if isinstance(user_input, str):
        jwt = try_decode_as_jwt(user_input)
        if jwt[0]:
            return match_filter_parts_in_user(
                jwt[1], filter_parts, path_to_payload + [{"type": "jwt"}]
            )

    if is_mapping(user_input):
        filtered_input = remove_keys_that_dont_start_with_dollar_sign(user_input)
        for filter_part in filter_parts:
            if is_user_operators_subset_of(filtered_input, filter_part):
                return {
                    "match": True,
                    "pathToPayload": build_path_to_payload(path_to_payload),
                    "payload": remove_keys_that_dont_start_with_dollar_sign(
                        filter_part
                    ),
                }
        for key in user_input:
            match = match_filter_parts_in_user(
                user_input[key],
                filter_parts,
                path_to_payload + [{"type": "object", "key": key}],
            )
            if match.get("match"):
                return match
    if isinstance(user_input, list):
        for index, value in enumerate(user_input):
            match = match_filter_parts_in_user(
                value,
                filter_parts,
                path_to_payload + [{"type": "array", "index": index}],
            )
            if match.get("match"):
                return match

    return {"match": False}


def remove_keys_that_dont_start_with_dollar_sign(nosql_filter):
    """
    This removes key that don't start with $, since they are not dangerous
    """
    return {key: value for key, value in nosql_filter.items() if key.startswith("$")}


def is_user_operators_subset_of(user_operators, filter_operators):
    """
    Returns True if every operator in user_operators is present in filter_operators
    with the same value — i.e. the user-supplied operators are a subset of the filter.
    An empty user_operators dict never matches (no operators = no injection).
    """
    has_keys = False
    for key, value in user_operators.items():
        if key not in filter_operators or filter_operators[key] != value:
            return False
        has_keys = True
    return has_keys


def replace_nan(nosql_filter):
    root = [nosql_filter]
    stack = [root]
    visited = {}
    while stack:
        part = stack.pop()
        for key, value in part.items() if is_mapping(part) else enumerate(part):
            if ANY_NAN == value:
                part[key] = ANY_NAN
            elif is_mapping(value) or isinstance(value, list):
                if id(value) not in visited:
                    copy = dict(value.items()) if is_mapping(value) else list(value)
                    # Keeps the object alive, so a later value can't reuse its id.
                    visited[id(value)] = (value, copy)
                    stack.append(copy)
                part[key] = visited[id(value)][1]
    return root[0]


def collect_filter_parts_with_operators(nosql_filter):
    """
    This collects the parts in the filter that have NoSQL operators (e.g. $)
    """
    collected = []
    stack = [nosql_filter]
    visited = {}
    while stack:
        part_of_filter = stack.pop()
        part_is_mapping = is_mapping(part_of_filter)
        if not part_is_mapping and not isinstance(part_of_filter, list):
            if ANY_NAN == part_of_filter and part_of_filter is not ANY_NAN:
                return collect_filter_parts_with_operators(replace_nan(nosql_filter))
            continue
        if id(part_of_filter) in visited:
            continue
        # Keeps the object alive, so a later value can't reuse its id and be skipped.
        visited[id(part_of_filter)] = part_of_filter
        if part_is_mapping:
            for key in part_of_filter:
                if key.startswith("$"):
                    collected.append(part_of_filter)
                    break
            children = list(part_of_filter.values())
        else:
            children = part_of_filter
        stack.extend(reversed(children))
    return collected


def has_user_operators(user_input, depth=0):
    if depth >= MAX_TRAVERSAL_DEPTH:
        return False
    if isinstance(user_input, str):
        jwt = try_decode_as_jwt(user_input)
        return jwt[0] and has_user_operators(jwt[1], depth + 1)
    if is_mapping(user_input):
        for key, value in user_input.items():
            if key.startswith("$") or has_user_operators(value, depth + 1):
                return True
        return False
    if isinstance(user_input, list):
        for value in user_input:
            if has_user_operators(value, depth + 1):
                return True
    return False


def detect_nosql_injection(request, nosql_filter):
    """
    Give a context object and a nosql filter and this function
    checks if there is a NoSQL injection
    """
    if not is_mapping(nosql_filter) and not isinstance(nosql_filter, list):
        return {}
    filter_parts = collect_filter_parts_with_operators(nosql_filter)
    if not filter_parts:
        return {}

    for source in UINPUT_SOURCES:
        if hasattr(request, source) and has_user_operators(getattr(request, source)):
            result = match_filter_parts_in_user(getattr(request, source), filter_parts)

            if result.get("match"):
                return {
                    "injection": True,
                    "source": source,
                    "pathToPayload": result.get("pathToPayload"),
                    "payload": result.get("payload"),
                }

    return {}
