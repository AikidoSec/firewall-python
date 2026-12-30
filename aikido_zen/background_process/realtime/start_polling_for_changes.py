"""
Mainly exports `start_polling_for_changes` function
"""

import threading

from aikido_zen.helpers.token import Token
from aikido_zen.helpers.logging import logger
import aikido_zen.background_process.realtime as realtime

POLL_FOR_CONFIG_CHANGES_INTERVAL = 60  #  Poll for config changes every 60 seconds


def start_polling_for_changes(connection_manager, event_scheduler):
    """Poll for changes even when realtime updates are enabled."""
    if not isinstance(connection_manager.token, Token):
        logger.info("No token provided, not polling for config updates")
        return
    if connection_manager.serverless:
        logger.info("Running in serverless environment, not polling for config updates")
        return

    threading.Thread(
        target=poll_for_sidequest, args=(connection_manager,), daemon=True
    ).start()

    poll_for_changes(connection_manager, connection_manager.token, event_scheduler)


def poll_for_changes(connection_manager, token, event_scheduler):
    try:
        last_updated = realtime.get_config_last_updated_at(token)
        if last_updated > connection_manager.firewall_lists_updated_at:
            logger.debug("According to realtime: Config changed")
            config = realtime.get_config(token)
            realtime.apply_config(connection_manager, config, last_updated)
    except Exception as e:
        logger.error("Failed to check for config updates due to error : %s", e)

    event_scheduler.enter(
        POLL_FOR_CONFIG_CHANGES_INTERVAL,
        1,
        poll_for_changes,
        (connection_manager, token, event_scheduler),
    )


def poll_for_sidequest(connection_manager):
    refresh = connection_manager.sidequest.refresh
    while True:
        refresh.clear()
        connection_manager.update_sidequest()
        refresh.wait(POLL_FOR_CONFIG_CHANGES_INTERVAL)
