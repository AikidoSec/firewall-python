import time

import regex as re

from aikido_zen.helpers import zen_internals
from aikido_zen.helpers.ip_matcher import IPMatcher
from aikido_zen.helpers.logging import logger
from aikido_zen.helpers.net.is_private_ip import is_private_ip

USER_AGENT_TIMEOUT = 0.02


class FirewallLists:
    def __init__(self, data=None):
        data = data or {}
        self.blocked_ips = parse_ip_entries(data.get("blockedIPAddresses"))
        self.allowed_ips = parse_ip_entries(data.get("allowedIPAddresses"))
        self.monitored_ips = parse_ip_entries(
            data.get("monitoredIPAddresses"), monitored=True
        )
        self.blocked_user_agent_regex = compile_pattern(data.get("blockedUserAgents"))
        self.monitored_user_agent_regex = compile_pattern(
            data.get("monitoredUserAgents")
        )
        self.user_agent_details = []
        for detail in data.get("userAgentDetails") or []:
            pattern = compile_pattern(detail["pattern"])
            if pattern:
                self.user_agent_details.append((detail["key"], pattern))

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
        if keys:
            stats.on_ip_address_matches(keys)
        return reason

    def is_user_agent_blocked(self, ua, stats):
        if not isinstance(ua, str) or not ua:
            return False
        deadline = time.monotonic() + USER_AGENT_TIMEOUT

        def matches(pattern):
            if not pattern:
                return False
            remaining = max(0, deadline - time.monotonic())
            return pattern.search(ua, timeout=remaining) is not None

        blocked = False
        try:
            blocked = matches(self.blocked_user_agent_regex)
            if blocked or matches(self.monitored_user_agent_regex):
                keys = [
                    key for key, pattern in self.user_agent_details if matches(pattern)
                ]
                stats.on_user_agent_matches(keys)
        except TimeoutError:
            # A slow telemetry pattern must not undo a blocking match.
            pass
        return blocked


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
