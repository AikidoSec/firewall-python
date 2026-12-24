"""Mainly exports update_service_config function"""

from aikido_zen.helpers.logging import logger
from aikido_zen.helpers.get_current_unixtime_ms import get_unixtime_ms


def update_service_config(connection_manager, res):
    """
    Update configuration based on the server's response
    """
    if res.get("success", False) is False:
        return

    heartbeat_interval_ms = res.get("heartbeatIntervalInMS")
    if isinstance(heartbeat_interval_ms, int) and heartbeat_interval_ms >= 60_000:
        connection_manager.heartbeat_secs = heartbeat_interval_ms / 1000

    if "block" in res.keys() and res["block"] != connection_manager.block:
        logger.debug("Updating blocking, setting blocking to : %s", res["block"])
        connection_manager.block = bool(res["block"])

    connection_manager.conf.update(
        endpoints=res.get("endpoints", []),
        last_updated_at=res.get("configUpdatedAt", get_unixtime_ms()),
        blocked_uids=res.get("blockedUserIds", []),
        bypassed_ips=res.get("allowedIPAddresses", []),
        received_any_stats=res.get("receivedAnyStats", True),
    )

    # Handle excluded user IDs from rate limiting
    excluded_user_ids = res.get("excludedUserIdsFromRateLimiting")
    if isinstance(excluded_user_ids, list):
        connection_manager.conf.update_excluded_user_ids_from_rate_limiting(
            excluded_user_ids
        )

    if isinstance(res.get("requestCountExclusions"), dict):
        connection_manager.conf.update_request_count_exclusions(
            res["requestCountExclusions"]
        )

    # Handle outbound request blocking configuration
    if "blockNewOutgoingRequests" in res:
        connection_manager.conf.set_block_new_outgoing_requests(
            res["blockNewOutgoingRequests"]
        )

    if "domains" in res:
        connection_manager.conf.update_outbound_domains(res["domains"])

    if isinstance(res.get("enabledFeatures"), list):
        connection_manager.conf.update_enabled_features(res["enabledFeatures"])

    # Workers use a new revision to restart schema sampling, so we advance it
    connection_manager.conf.revision += 1
    connection_manager.subscriptions.publish(connection_manager.conf)
