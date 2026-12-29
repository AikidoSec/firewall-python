"""Exports Sidequest, the background process' list of IPs to block"""

import threading

from aikido_zen.helpers.get_ip_from_request import is_ip
from aikido_zen.helpers.logging import logger


class Sidequest:
    """Whether Sidequest is enabled, and which client IPs it blocks"""

    def __init__(self, publish):
        self.updated_at = 0
        self.enabled = False
        self.ips = set()
        self.publish = publish
        # The poll and the realtime stream apply updates from different threads.
        self.lock = threading.Lock()
        # Wakes the poll thread to fetch now, so the thread that asks never waits for the fetch.
        self.refresh = threading.Event()

    def apply_config(self, config):
        if not is_valid_config(config):
            logger.debug("Ignoring invalid Sidequest config")
            return

        with self.lock:
            if config["updatedAt"] <= self.updated_at:
                return
            self.enabled = config["enabled"]
            self.replace_ips(set(config["sidequestIPs"]), config["updatedAt"])

    def apply_ip_changes(self, change):
        if not is_valid_change(change):
            return
        added, removed = set(change["added"]), set(change["removed"])
        if added & removed:
            return

        with self.lock:
            # A change applies on top of a config. Without one, fetch the config, which includes it.
            if not self.updated_at:
                self.refresh.set()
                return
            if change["updatedAt"] <= self.updated_at:
                return
            self.replace_ips((self.ips - removed) | added, change["updatedAt"])

    def replace_ips(self, ips, updated_at):
        self.ips = ips
        self.updated_at = updated_at
        # The caller holds the lock, so an older list can't reach the workers last.
        self.publish(sorted(ips) if self.enabled else [])


def is_valid_config(config):
    return (
        isinstance(config, dict)
        and isinstance(config.get("enabled"), bool)
        and is_positive_int(config.get("updatedAt"))
        and is_ip_list(config.get("sidequestIPs"))
    )


def is_valid_change(change):
    return (
        isinstance(change, dict)
        and is_positive_int(change.get("updatedAt"))
        and is_ip_list(change.get("added"))
        and is_ip_list(change.get("removed"))
    )


def is_positive_int(value):
    # bool is an int in Python, so reject it explicitly.
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def is_ip_list(values):
    # The workers' IP matcher also accepts ranges, which would block more than single IPs.
    return isinstance(values, list) and all(is_ip(value) for value in values)
