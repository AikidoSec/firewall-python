from functools import lru_cache

import regex as re

from aikido_zen.helpers import zen_internals
from aikido_zen.helpers.ip_matcher import IPMatcher
from aikido_zen.helpers.logging import logger
from aikido_zen.helpers.net.is_private_ip import is_private_ip


class FirewallLists:
    def __init__(self, data=None):
        data = data or {}
        self.blocked_ips = parse_ip_entries(data.get("blockedIPAddresses"))
        self.allowed_ips = parse_ip_entries(data.get("allowedIPAddresses"))
        self.monitored_ips = parse_ip_entries(
            data.get("monitoredIPAddresses"), monitored=True
        )
        self._match_user_agent = build_user_agent_matcher(data)
        if self._match_user_agent:
            self._cached_match = lru_cache(maxsize=256)(self._match_user_agent)

    def is_allowed_ip(self, ip):
        return (
            not self.allowed_ips
            or is_private_ip(ip)
            or any(entry["iplist"].has(ip) for entry in self.allowed_ips)
        )

    def get_ip_block_reason(self, ip, stats):
        keys = [entry["key"] for entry in self.monitored_ips if entry["iplist"].has(ip)]
        reason = None
        for entry in self.blocked_ips:
            if entry["iplist"].has(ip):
                keys.append(entry["key"])
                reason = reason or entry["description"]
        if keys and stats is not None:
            stats.on_ip_address_matches(keys)
        return reason

    def is_user_agent_blocked(self, ua, stats):
        if not self._match_user_agent or not isinstance(ua, str) or not ua:
            return False

        match = self._cached_match if len(ua) <= 512 else self._match_user_agent
        blocked, keys = match(ua)
        if keys and stats is not None:
            stats.on_user_agent_matches(keys)
        return blocked


def build_user_agent_matcher(data):
    block = compile_pattern(data.get("blockedUserAgents"))
    monitor = compile_pattern(data.get("monitoredUserAgents"))
    if not block and not monitor:
        return None

    details = []
    for detail in data.get("userAgentDetails") or []:
        pattern = compile_pattern(detail["pattern"])
        if pattern:
            details.append((detail["key"], pattern))

    def match(ua):
        blocked = bool(block and block.search(ua))
        if blocked or (monitor and monitor.search(ua)):
            return blocked, [key for key, pattern in details if pattern.search(ua)]
        return False, None

    return match


def compile_pattern(pattern):
    if not pattern:
        return None
    try:
        return re.compile(pattern, re.IGNORECASE)
    except (re.error, TypeError):
        return None


def parse_ip_entries(entries, *, monitored=False):
    if not zen_internals.has_ip_matcher():
        return []

    lists = []
    for entry in entries or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("ips"), list):
            continue
        matcher = IPMatcher(entry["ips"])
        rejected = matcher.rejected_count()
        if rejected:
            logger.error(
                "IP list %s has %s invalid network(s), which Zen skipped.",
                entry.get("source"),
                rejected,
            )
        # An empty allowlist would block every visitor.
        if matcher.is_empty():
            continue
        if not matcher.is_built():
            if monitored:
                continue
            raise ValueError(f"IP list {entry.get('source')} could not be built.")
        lists.append(
            {
                "key": entry.get("key"),
                "description": entry.get("description") or "a firewall list",
                "iplist": matcher,
            }
        )
    return lists
