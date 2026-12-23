def keep_all_values(multi_dict):
    # A multi-dict's items() gives one value per key, so a value the app reads with
    # getlist() would not be scanned. A single value stays plain, so paths stay the same.
    if hasattr(multi_dict, "lists"):
        groups = multi_dict.lists()
    elif hasattr(multi_dict, "multi_items"):
        values_per_key = {}
        for key, value in multi_dict.multi_items():
            values_per_key.setdefault(key, []).append(value)
        groups = values_per_key.items()
    else:
        return multi_dict
    result = {}
    for key, values in groups:
        result[key] = values[0] if len(values) == 1 else values
    return result
