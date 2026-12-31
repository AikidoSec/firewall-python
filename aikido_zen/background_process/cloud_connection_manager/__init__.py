"""This file simply exports the CloudConnectionManager class"""

from aikido_zen.background_process.heartbeats import start_heartbeats
from aikido_zen.background_process.routes import Routes
from aikido_zen.ratelimiting.rate_limiter import RateLimiter
from aikido_zen.helpers.logging import logger
from aikido_zen.helpers.get_current_unixtime_ms import get_unixtime_ms
from .update_firewall_lists import update_firewall_lists
from .update_sidequest import update_sidequest
from ..api.http_api import ReportingApiHTTP
from ..commands.subscribe_config import ConfigSubscriptions
from ..service_config import ServiceConfig
from aikido_zen.storage.users import Users
from aikido_zen.storage.hostnames import Hostnames
from ..realtime.start_polling_for_changes import start_polling_for_changes
from ..realtime.listen_for_config_updates import listen_for_config_updates
from ...storage.ai_statistics import AIStatistics
from ...storage.sidequest import Sidequest
from ...storage.statistics import Statistics
from aikido_zen.helpers.env_vars.feature_flags import is_feature_enabled

# Import functions :
from .get_manager_info import get_manager_info
from .update_service_config import update_service_config
from .on_start import on_start
from .send_heartbeat import send_heartbeat


class CloudConnectionManager:
    """CloudConnectionManager class"""

    timeout_in_sec = 30  # Timeout of API calls to Aikido Server
    heartbeat_secs = 600  # Heartbeat every 10 minutes
    max_attack_reports = 100
    attack_report_window_ms = 60 * 60 * 1000

    def __init__(self, block, api, token, serverless):
        self.block = block
        self.api: ReportingApiHTTP = api
        self.token = token  # Should be instance of the Token class!
        self.attack_times = []
        self.subscriptions = ConfigSubscriptions()
        # Heartbeats can advance conf.last_updated_at without fetching the lists.
        self.firewall_lists_updated_at = -1
        self.sidequest = Sidequest(self.subscriptions.publish_sidequest)
        self.routes = Routes(200)
        self.hostnames = Hostnames(200)
        self.conf = ServiceConfig(
            endpoints=[],
            last_updated_at=-1,  # Has not been updated yet
            blocked_uids=[],
            bypassed_ips=[],
            received_any_stats=True,
        )
        self.rate_limiter = RateLimiter(
            max_items=5000, time_to_live_in_ms=120 * 60 * 1000  # 120 minutes
        )
        self.users = Users(1000)
        self.statistics = Statistics()
        self.ai_stats = AIStatistics()
        self.middleware_installed = False

        if isinstance(serverless, str) and len(serverless) == 0:
            raise ValueError("Serverless cannot be an empty string")
        self.serverless = serverless

    def start(self, event_scheduler):
        """Send out start event and add heartbeats"""
        res = on_start(self)
        if res.get("error", None) == "invalid_token":
            logger.info(
                "Token was invalid, not starting heartbeats and realtime polling."
            )
            return
        start_heartbeats(self, event_scheduler)
        start_polling_for_changes(self, event_scheduler)

        if is_feature_enabled("sse") or self.conf.is_feature_enabled(
            "realtime_updates"
        ):
            listen_for_config_updates(self, event_scheduler)

    def send_heartbeat(self):
        """This will send a heartbeat to the server"""
        return send_heartbeat(self)

    def update_service_config(self, res):
        """Update configuration based on the server's response"""
        try:
            update_service_config(self, res)
        except Exception as e:
            # Raising here would stop the thread that reports attacks.
            logger.error("Failed to update the service config : %s", e)

    def update_firewall_lists(self, config_updated_at=None):
        update_firewall_lists(self, config_updated_at)

    def update_sidequest(self):
        """Fetches whether Sidequest is enabled, and which client IPs it blocks"""
        return update_sidequest(self)

    def report_api_event(self, event):
        if not self.token:
            return {"success": False, "error": "invalid_token"}
        try:
            payload = {"agent": get_manager_info(self)}
            payload.update(event)  # Merge default fields with event fields

            if payload.get("type") == "detected_attack":
                window_start = get_unixtime_ms() - self.attack_report_window_ms
                self.attack_times = [
                    attack_time
                    for attack_time in self.attack_times
                    if attack_time > window_start
                ]

                if len(self.attack_times) >= self.max_attack_reports:
                    logger.error(
                        "CloudConnectionManager: Reporting to api failed, error=%s",
                        "max_attacks_reached",
                    )
                    return {"success": False, "error": "max_attacks_reached"}

                self.attack_times.append(payload["time"])

            result = self.api.report(self.token, payload, self.timeout_in_sec)
            if not result.get("success", True):
                logger.error(
                    "CloudConnectionManager: Reporting to api failed, error=%s",
                    result.get("error", "unknown"),
                )
            return result
        except Exception as e:
            logger.debug(e)
            logger.error(
                "CloudConnectionManager: Reporting to api failed, unexpected error (see debug logs)"
            )
