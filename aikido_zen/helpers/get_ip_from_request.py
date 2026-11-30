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


def get_ip_from_request(
    remote_address: str, headers: Headers, connection_address: Optional[str] = None
) -> Tuple[Optional[str], bool]:
    """
    Returns the client IP and whether the request came through a trusted proxy.
    """
    header_name = Headers.normalize_header_key(get_ip_header_name())
    return resolve_client_ip(
        remote_address, headers.get(header_name, []), connection_address
    )


def resolve_client_ip(
    remote_address: str,
    ip_header_lines: List[str],
    connection_address: Optional[str] = None,
) -> Tuple[Optional[str], bool]:
    if connection_address is None:
        connection_address = remote_address
    trusted, hops, proxy_ranges = parse_trust_proxy(os.getenv("AIKIDO_TRUST_PROXY", ""))
    effective_address = remote_address
    if proxy_ranges is not None:
        # A middleware may have taken `remote_address` from a header that an unlisted
        # peer wrote, so check the connection, even an empty one, and fall back to it.
        effective_address = connection_address
        trusted = proxy_ranges.has(connection_address)
    if ip_header_lines and trusted:
        ip_header = ", ".join(ip_header_lines)
        ip_header_value = get_client_ip_from_header(ip_header, hops, proxy_ranges)
        if ip_header_value:
            return ip_header_value, trusted

    if effective_address and is_ip(effective_address):
        return effective_address, trusted

    return None, trusted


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


# Cached because building the matcher for the proxy ranges is slow.
@lru_cache(maxsize=1)
def parse_trust_proxy(value: str) -> Tuple[bool, int, Optional[IPMatcher]]:
    value = value.strip().lower()
    if value.isascii() and value.isdecimal():
        try:
            hops = int(value)
        except ValueError:
            return False, 0, None
        return hops > 0, hops, None
    if value in ("", "true", "yes", "y", "on"):
        return True, 0, None
    if "." in value or ":" in value:
        ranges = [entry.strip() for entry in value.split(",") if entry.strip()]
        proxy_ranges = IPMatcher(ranges)
        if proxy_ranges.rejected_count():
            logger.warning("Ignoring invalid proxy ranges in AIKIDO_TRUST_PROXY.")
        return True, 0, proxy_ranges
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
