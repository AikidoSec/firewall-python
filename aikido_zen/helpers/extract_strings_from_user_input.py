"""
Helper function file, see funtion definition
"""

from aikido_zen.helpers.try_decode_as_jwt import try_decode_as_jwt
from aikido_zen.helpers.is_mapping import is_mapping
from aikido_zen.helpers.build_path_to_payload import build_path_to_payload
import aikido_zen.context as ctx

# Deeper input would overflow the stack and let the request through unchecked.
MAX_TRAVERSAL_DEPTH = 64


def extract_strings_from_user_input_cached(obj, source):
    """Use the cache to speed up getting user input"""
    context = ctx.get_current_context()

    if not context:
        #  context may not exist in all situations, in that cases the cache should be skipped
        return extract_strings_from_user_input(obj)

    if context.parsed_userinput and context.parsed_userinput.get(source):
        return context.parsed_userinput.get(source)
    res = extract_strings_from_user_input(obj)

    context.parsed_userinput[source] = res
    context.set_as_current_context()
    return res


def extract_strings_from_user_input(obj, path_to_payload=None):
    """
    Extracts strings from an object (user input)
    """
    results = {}
    if path_to_payload:
        _collect(
            obj, build_path_to_payload(path_to_payload), len(path_to_payload), results
        )
    else:
        _collect(obj, "", 0, results)
    return results


def _collect(obj, path, depth, results):
    """Return False if a depth cutoff makes it unsafe to stringify a parent array."""
    if depth >= MAX_TRAVERSAL_DEPTH:
        return False

    # The root's path is ".", but children add to "" so that they get ".a" and not "..a".
    path_or_root = path or "."

    if isinstance(obj, str):
        results[obj] = path_or_root
        decoded, claims = try_decode_as_jwt(obj)
        if decoded:
            child_results = {}
            _collect(claims, path + "<jwt>", depth + 1, child_results)
            for value, location in child_results.items():
                if value == "iss" or location.endswith("<jwt>.iss"):
                    # Do not add the issuer of the JWT as a string because it can contain a
                    # domain / url and produce false positives
                    continue
                results[value] = location
        return True

    complete = True
    child_depth = depth + 1
    if isinstance(obj, (set, list, tuple)):
        if obj and child_depth >= MAX_TRAVERSAL_DEPTH:
            return False
        for i, value in enumerate(obj):
            child_path = f"{path}.[{i}]"
            # Only strings with dots can contain JWT claims that need traversal.
            if isinstance(value, str) and "." not in value:
                results[value] = child_path
            elif not _collect(value, child_path, child_depth, results):
                complete = False

        #  Add the stringified array as well to the results, there might
        #  be accidental concatenation if the client expects a string but gets the array
        #  E.g. HTTP Parameter pollution
        if complete:
            results[str(obj)] = path_or_root
    elif is_mapping(obj):
        for key, value in obj.items():
            if isinstance(key, str):
                results[key] = path_or_root
            if not _collect(value, f"{path}.{key}", child_depth, results):
                complete = False
    return complete
