"""Exports Sidequest, the background process' list of IPs that get decoys, and SidequestIPs"""

import socket
import threading
from collections import namedtuple

from aikido_zen.helpers.logging import logger

IPV4_MAPPED_PREFIX = bytes(10) + b"\xff\xff"

Snapshot = namedtuple("Snapshot", ["updated_at", "enabled", "ips", "settings"])
NO_CONFIG = Snapshot(updated_at=0, enabled=False, ips=frozenset(), settings=None)
POSITIVE_INT_FIELDS = [
    "updatedAt",
    "responseTimeoutMs",
    "maxBodySizeBytes",
    "maxInflightRequests",
]


class Sidequest:
    """Which client IPs get decoys, and the limits for looking a decoy up"""

    def __init__(self, publish):
        self.snapshot = NO_CONFIG
        self.publish = publish
        # The poll and the realtime stream apply updates from different threads.
        self.lock = threading.Lock()
        # Wakes the poll thread to fetch now, so the thread that asks never waits for the fetch.
        self.refresh = threading.Event()

    def apply_config(self, config):
        if not is_valid_config(config):
            logger.debug("Ignoring invalid Sidequest config")
            return
        ips = normalize_ips(config.get("sidequestIPs"))
        if ips is None:
            logger.debug("Ignoring invalid Sidequest config")
            return
        settings = {
            "responseTimeoutMs": config["responseTimeoutMs"],
            "maxBodySizeBytes": config["maxBodySizeBytes"],
            "maxInflightRequests": config["maxInflightRequests"],
        }

        with self.lock:
            if config["updatedAt"] <= self.snapshot.updated_at:
                return
            self.replace_snapshot(
                Snapshot(config["updatedAt"], config["enabled"], ips, settings)
            )

    def apply_ip_changes(self, change):
        if not isinstance(change, dict) or not is_positive_int(change.get("updatedAt")):
            return
        added = normalize_ips(change.get("added"))
        removed = normalize_ips(change.get("removed"))
        if added is None or removed is None or added & removed:
            return

        with self.lock:
            snapshot = self.snapshot
            # A change applies on top of a config. Without one, fetch the config, which includes it.
            if snapshot is NO_CONFIG:
                self.refresh.set()
                return
            if change["updatedAt"] <= snapshot.updated_at:
                return
            self.replace_snapshot(
                snapshot._replace(
                    updated_at=change["updatedAt"], ips=(snapshot.ips - removed) | added
                )
            )

    def replace_snapshot(self, snapshot):
        self.snapshot = snapshot
        # The caller holds the lock, so an older snapshot can't reach the workers last.
        if snapshot.enabled:
            self.publish({"ips": sorted(snapshot.ips), "settings": snapshot.settings})
        else:
            self.publish({"ips": [], "settings": None})


class SidequestIPs:
    """
    A worker's copy of the IPs that get decoys. Each update replaces the whole copy, so
    its IPs and settings always come from the same update.
    """

    def __init__(self, published=None):
        self.ips = frozenset(published["ips"]) if published else frozenset()
        self.settings = published["settings"] if published else None

    def settings_for_ip(self, ip):
        if not self.ips:
            return None
        # This runs for every request. Request IPv4 addresses already have the listed
        # notation, so only IPv6 needs normalizing.
        key = ip if isinstance(ip, str) and ":" not in ip else normalize_ip(ip)
        return self.settings if key in self.ips else None


def is_valid_config(config):
    if not isinstance(config, dict) or not isinstance(config.get("enabled"), bool):
        return False
    return all(is_positive_int(config.get(field)) for field in POSITIVE_INT_FIELDS)


def is_positive_int(value):
    # bool is an int in Python, so reject it explicitly.
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def normalize_ips(values):
    if not isinstance(values, list):
        return None
    ips = set()
    for value in values:
        ip = normalize_ip(value)
        if ip is None:
            return None
        ips.add(ip)
    return ips


def normalize_ip(value):
    """
    Returns the IP in one notation, so that listed and request IPs compare as strings.
    It uses inet_pton because ipaddress is too slow to run for every request.
    """
    # A listed IP never has a zone id, and inet_pton accepts one on some platforms.
    if not isinstance(value, str) or "%" in value:
        return None
    family = socket.AF_INET6 if ":" in value else socket.AF_INET
    try:
        packed = socket.inet_pton(family, value)
    except (OSError, ValueError):
        return None
    # IPv4 clients of a server that listens on IPv6 have an IPv4-mapped address.
    if packed.startswith(IPV4_MAPPED_PREFIX):
        return socket.inet_ntop(socket.AF_INET, packed[12:])
    return socket.inet_ntop(family, packed)
