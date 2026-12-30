from aikido_zen.helpers.logging import logger


def update_firewall_lists(connection_manager, config_updated_at=None):
    if not connection_manager.token or connection_manager.serverless:
        return
    try:
        res = connection_manager.api.fetch_firewall_lists(connection_manager.token)
        if not res.get("success"):
            return
        blocked_ips = res.get("blockedIPAddresses")
        allowed_ips = res.get("allowedIPAddresses")
        if not isinstance(blocked_ips, list) or not isinstance(allowed_ips, list):
            return
        if not isinstance(res.get("blockedUserAgents"), str):
            return

        # A new subscriber must also get the last valid lists after a bad update.
        for entry in blocked_ips + allowed_ips:
            if entry.get("ips") is not None and not isinstance(entry["ips"], list):
                logger.error("IP list %s has no list of IPs.", entry.get("source"))
                return

        connection_manager.subscriptions.publish_firewall_lists(res)
        if isinstance(config_updated_at, int):
            connection_manager.firewall_lists_updated_at = config_updated_at
    except Exception as e:
        logger.debug("Exception in update_firewall_lists: %s", e)
