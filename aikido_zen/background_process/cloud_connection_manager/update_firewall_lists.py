import json

from aikido_zen.helpers.logging import logger


def update_firewall_lists(connection_manager, config_updated_at=None):
    if not connection_manager.token or connection_manager.serverless:
        return
    try:
        body = connection_manager.api.fetch_firewall_lists(connection_manager.token)
        if not body:
            return

        snapshot = b'{"firewall_lists":%s}' % body.encode()
        subscriptions = connection_manager.subscriptions
        if not subscriptions.has_firewall_lists(snapshot):
            if not valid_firewall_lists(json.loads(body)):
                return
            subscriptions.publish_firewall_lists(snapshot)

        if isinstance(config_updated_at, int):
            connection_manager.firewall_lists_updated_at = config_updated_at
    except Exception as e:
        logger.debug("Exception in update_firewall_lists: %s", e)


def valid_firewall_lists(res):
    if not isinstance(res, dict) or not res.get("success"):
        return False
    blocked_ips = res.get("blockedIPAddresses")
    allowed_ips = res.get("allowedIPAddresses")
    if not isinstance(blocked_ips, list) or not isinstance(allowed_ips, list):
        return False
    if not isinstance(res.get("blockedUserAgents"), str):
        return False

    # A new subscriber must also get the last valid lists after a bad update.
    for entry in blocked_ips + allowed_ips:
        if not isinstance(entry, dict):
            return False
        if entry.get("ips") is not None and not isinstance(entry["ips"], list):
            logger.error("IP list %s has no list of IPs.", entry.get("source"))
            return False
    return True
