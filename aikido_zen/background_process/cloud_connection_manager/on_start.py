"""Mainly exports on_start function"""

from aikido_zen.helpers.logging import logger
from aikido_zen.helpers.get_current_unixtime_ms import get_unixtime_ms

SUPPORTED_FEATURES = [
    "sidequest",
    "request_count_exclusions",
    "rate_limit_user_exclusions",
    "packages",
    "wildcard_outbound_domains",
]


def on_start(connection_manager):
    event = {
        "type": "started",
        "time": get_unixtime_ms(),
        "supportedFeatures": SUPPORTED_FEATURES,
    }
    res = connection_manager.report_api_event(event)

    if res.get("success", True):
        connection_manager.update_service_config(res)
        connection_manager.update_firewall_lists(res.get("configUpdatedAt", 0))
        logger.info("Established connection with Aikido Server")

    return res
