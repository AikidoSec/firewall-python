def normalize_hostname(hostname):
    if not hostname or not isinstance(hostname, str):
        return hostname

    # DNS ignores case and a trailing dot, so "Evil.com." must match "evil.com".
    result = hostname.lower().rstrip(".")

    try:
        if result.startswith("xn--"):
            result = result.encode("ascii").decode("idna")
        return result
    except (UnicodeError, LookupError):
        return result
