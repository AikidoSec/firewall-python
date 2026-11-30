"""
Mainly exports the `get_ip_from_request` function
"""

import socket
import os
from typing import List, Optional, Tuple

from aikido_zen.helpers.headers import Headers
from aikido_zen.helpers.logging import logger
from aikido_zen.helpers.net.is_private_ip import is_private_ip


def get_ip_from_request(remote_address: str, headers: Headers) -> Optional[str]:
    """
    Tries and get the IP address from the request, checking for x-forwarded-for
    """
    header_name = Headers.normalize_header_key(get_ip_header_name())
    return resolve_client_ip(remote_address, headers.get(header_name, []))


def resolve_client_ip(remote_address: str, ip_header_lines: List[str]) -> Optional[str]:
    trusted, hops = read_trust_proxy()
    if ip_header_lines and trusted:
        ip_header = ", ".join(ip_header_lines)
        if hops:
            ip_header_value = get_ip_by_hop_count(ip_header, hops)
        else:
            ip_header_value = get_client_ip_from_header(ip_header)

        if ip_header_value:
            return ip_header_value

    if remote_address and is_ip(remote_address):
        return remote_address

    return None


def get_client_ip_from_header(value):
    """
    Returns the rightmost public IP. A client can write the entries to the left of
    the ones the app's proxies add, and private entries belong to those proxies.
    """
    for entry in reversed(value.split(",")):
        ip = parse_ip(entry)
        if ip and not is_private_ip(ip):
            return ip
    return None


def get_ip_by_hop_count(value: str, hops: int) -> Optional[str]:
    """
    Each proxy appends the address it received the request from, so the entry
    that the outermost of `hops` proxies wrote is the `hops`-th from the right.
    """
    entries = value.split(",")
    if hops > len(entries):
        return None
    return parse_ip(entries[-hops])


def parse_ip(entry: str) -> Optional[str]:
    ip = entry.strip()
    if ip.startswith("[") and ip.endswith("]"):
        ip = ip[1:-1]
    elif ip.startswith("[") and "]:" in ip:
        ip = ip[1 : ip.index("]:")]
    elif ip.count(":") == 1:
        ip = ip.split(":")[0]
    return ip if is_ip(ip) else None


def trust_proxy():
    """
    Checks the environment variables for `AIKIDO_TRUST_PROXY`, Defaults to true.
    """
    return read_trust_proxy()[0]


def read_trust_proxy() -> Tuple[bool, int]:
    """
    Returns whether the client IP header is trusted, and the number of proxies
    in front of the app, or 0 when the setting is not a number.
    """
    value = os.getenv("AIKIDO_TRUST_PROXY", "").strip().lower()
    if value.isascii() and value.isdecimal():
        hops = int(value)
        return hops > 0, hops
    if value in ("", "true", "yes", "y", "on"):
        return True, 0
    # Proxy ranges trust the header, but don't change which IP is picked.
    return "." in value or ":" in value, 0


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
