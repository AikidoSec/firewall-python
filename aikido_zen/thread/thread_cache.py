"""Exports class ThreadConfig"""

import atexit

from aikido_zen.background_process.ipc import IPCClient
from aikido_zen.background_process.commands import sync_data
from aikido_zen.background_process.packages import PackagesStore
from aikido_zen.background_process.routes import Routes
from aikido_zen.background_process.service_config import ServiceConfig
from aikido_zen.helpers.logging import logger
from aikido_zen.storage.ai_statistics import AIStatistics
from aikido_zen.storage.firewall_lists import FirewallLists
from aikido_zen.storage.hostnames import Hostnames
from aikido_zen.storage.sidequest import SidequestIPs
from aikido_zen.storage.statistics import Statistics
from aikido_zen.storage.users import Users
from aikido_zen.thread import process_worker_loader


class ThreadCache:
    """
    A process-local cache object that holds routes, bypassed ips, endpoints amount of requests
    """

    def __init__(self):
        self.config_worker = None
        self.hostnames = Hostnames(200)
        self.users = Users(1000)
        self.stats = Statistics()
        self.ai_stats = AIStatistics()
        self.reset()  # Initialize values

    def is_bypassed_ip(self, ip):
        """Checks the given IP against the list of bypassed ips"""
        return self.config.is_bypassed_ip(ip)

    def count_request(self, context):
        """Counts the request once in the total, unless its route is excluded"""
        if context.counted or self.config.is_excluded_from_request_count(context.route):
            return
        context.counted = True
        self.stats.increment_total_hits()

    def is_user_blocked(self, user_id):
        """Checks if the user id is blocked"""
        return user_id in self.config.blocked_uids

    def get_endpoints(self):
        return self.config.endpoints

    def reset(self):
        """Empties out all values of the cache"""
        self.routes = Routes(max_size=1000)
        self.firewall_lists = FirewallLists()
        self.sidequest = SidequestIPs()
        self.config = ServiceConfig(
            endpoints=[],
            blocked_uids=set(),
            bypassed_ips=[],
            last_updated_at=-1,
            received_any_stats=False,
        )
        self.config.revision = -1
        self._clear_synced_deltas()

    def _clear_synced_deltas(self):
        """Clears delta counters synced to the background process."""
        self.middleware_installed = False
        self.hostnames.clear()
        self.users.clear()
        self.stats.clear()
        self.ai_stats.clear()
        PackagesStore.clear()

    def after_fork(self):
        atexit.unregister(IPCClient.shutdown)
        self.routes.clear()
        self._clear_synced_deltas()

    def flush(self, timeout_in_sec=5):
        ipc = IPCClient.get()
        if not ipc:
            return

        routes_to_send = self.routes.get_routes_with_hits()
        # Keep the original route objects in the payload. Resetting them in place
        # would also erase the hits and schemas being sent.
        for key, route_to_send in routes_to_send.items():
            self.routes.routes[key] = {
                **route_to_send,
                "hits_delta_since_sync": 0,
                "apispec": {},
            }
        payload = {
            "current_routes": routes_to_send,
            "middleware_installed": self.middleware_installed,
            "hostnames": self.hostnames.as_array(),
            "users": self.users.as_array(),
            "ai_stats": self.ai_stats.get_stats(),
            "packages": PackagesStore.export(),
        }
        if self.stats.empty() and not any(payload.values()):
            return
        payload["stats"] = self.stats.get_record()
        self._clear_synced_deltas()
        ipc.send_message(sync_data.generate(payload, timeout_in_sec))

    def apply_firewall_lists(self, data):
        try:
            self.firewall_lists = FirewallLists(data)
        except Exception as error:
            logger.error("Zen failed to update the firewall lists: %s", error)

    def apply_sidequest(self, data):
        self.sidequest = SidequestIPs(data)

    def apply_config(self, data):
        config = ServiceConfig.from_dict(data)
        if config.revision != self.config.revision:
            self.routes.reset_sampling()
        self.config = config


global_thread_cache = ThreadCache()


def get_cache():
    """Subscribe on the first request and return the process-local cache."""
    process_worker_loader.load_worker(global_thread_cache)
    return global_thread_cache
