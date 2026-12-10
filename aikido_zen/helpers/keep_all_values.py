def keep_all_values(multi_dict):
    # A multi-dict's items() gives one value per key, so a value the app reads with
    # getlist() would not be scanned. A single value stays plain, so paths stay the same.
    if hasattr(multi_dict, "multi_items"):
        pairs = multi_dict.multi_items()
    elif hasattr(multi_dict, "getlist"):
        pairs = multi_dict.items(multi=True)
    else:
        return multi_dict
    result = {}
    for key, value in pairs:
        if key not in result:
            result[key] = value
        elif isinstance(result[key], list):
            result[key].append(value)
        else:
            result[key] = [result[key], value]
    return result
