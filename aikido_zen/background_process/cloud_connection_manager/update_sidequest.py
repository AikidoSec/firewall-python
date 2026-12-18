"""
Exports update_sidequest
"""

from aikido_zen.helpers.logging import logger


def update_sidequest(connection_manager):
    """Fetches the Sidequest config and applies it, keeping the last valid one on errors"""
    try:
        config = connection_manager.api.fetch_sidequest_config(connection_manager.token)
        if config.get("success") is False:
            return
        connection_manager.sidequest.apply_config(config)
    except Exception as e:
        logger.debug("Failed to update Sidequest config: %s", e)
