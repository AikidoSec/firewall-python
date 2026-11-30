"""
Mainly exports the `get_ip_from_request` function
"""

import socket
import os
from functools import lru_cache
from typing import List, Optional, Tuple

from aikido_zen.helpers.headers import Headers
from aikido_zen.helpers.ip_matcher import IPMatcher
from aikido_zen.helpers.logging import logger
from aikido_zen.helpers.net.is_private_ip import is_private_ip


def get_ip_from_request(remote_address: str, headers: Headers) -> Optional[str]:
    """
    Tries and get the IP address from the request, checking for x-forwarded-for
    """
    header_name = Headers.normalize_header_key(get_ip_header_name())
    return resolve_client_ip(remote_address, headers.get(header_name, []))


def resolve_client_ip(remote_address: str, ip_header_lines: List[str]) -> Optional[str]:
    trusted, hops, proxy_ranges = read_trust_proxy(remote_address)
    if ip_header_lines and trusted:
        ip_header = ", ".join(ip_header_lines)
        ip_header_value = get_client_ip_from_header(ip_header, hops, proxy_ranges)
        if ip_header_value:
            return ip_header_value

    if remote_address and is_ip(remote_address):
        return remote_address

    return None


def get_client_ip_from_header(
    value: str, hops: int = 0, proxy_ranges: Optional[IPMatcher] = None
) -> Optional[str]:
    """
    Returns the `hops`-th entry from the right, or else the rightmost public IP not in
    `proxy_ranges`, because a client can write the entries left of the ones proxies add.
    """
    entries = value.split(",")
    if hops:
        return parse_ip(entries[-hops]) if hops <= len(entries) else None
    for entry in reversed(entries):
        ip = parse_ip(entry)
        if not ip or is_private_ip(ip):
            continue
        if proxy_ranges is not None and proxy_ranges.has(ip):
            continue
        return ip
    return None


def parse_ip(entry: str) -> Optional[str]:
    ip = entry.strip()
    if ip.startswith("[") and ip.endswith("]"):
        ip = ip[1:-1]
    elif ip.startswith("[") and "]:" in ip:
        ip = ip[1 : ip.index("]:")]
    elif ip.count(":") == 1:
        ip = ip.split(":")[0]
    return ip if is_ip(ip) else None


def is_behind_trusted_proxy(remote_address: str) -> bool:
    return read_trust_proxy(remote_address)[0]


def read_trust_proxy(remote_address: str) -> Tuple[bool, int, Optional[IPMatcher]]:
    """
    Returns whether a request from `remote_address` may set the client IP header,
    the hop count (or 0) and the proxy ranges (or None).
    """
    trusted, hops, proxy_ranges = parse_trust_proxy(os.getenv("AIKIDO_TRUST_PROXY", ""))
    if proxy_ranges is not None:
        trusted = bool(remote_address) and proxy_ranges.has(remote_address)
    return trusted, hops, proxy_ranges


# Cached because building the matcher for the proxy ranges is slow.
@lru_cache(maxsize=1)
def parse_trust_proxy(value: str) -> Tuple[bool, int, Optional[IPMatcher]]:
    value = value.strip().lower()
    if value.isascii() and value.isdecimal():
        hops = int(value)
        return hops > 0, hops, None
    if value in ("", "true", "yes", "y", "on"):
        return True, 0, None
    if "." in value or ":" in value:
        return True, 0, IPMatcher([entry.strip() for entry in value.split(",")])
    return False, 0, None


def get_ip_header_name():
    return os.getenv("AIKIDO_CLIENT_IP_HEADER") or "X-Forwarded-For"


def is_ip(value):
    """
    Checks if `value` is a vlid IPv4 or IPv6 ip
    """
    try:
        socket.inet_pton(socket.AF_INET, value)  # Check for IPv4
        return True
    except socket.error:
        try:
            socket.inet_pton(socket.AF_INET6, value)  # Check for IPv6
            return True
        except socket.error:
            return False
    except Exception as e:
        logger.debug("is_ip failed because of exception : %s", e)
        return False
