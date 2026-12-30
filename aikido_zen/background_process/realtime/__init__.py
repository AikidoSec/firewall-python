"""
Code to poll for realtime changes
"""

import os
import aikido_zen.background_process.requests as requests
from aikido_zen.helpers.logging import logger
from aikido_zen.helpers.urls.get_api_url import get_api_url


def get_realtime_url():
    """Fetches the default realtime url or environment variable"""
    realtime_url = os.getenv("AIKIDO_REALTIME_ENDPOINT")
    if realtime_url is not None:
        if not realtime_url.endswith("/"):
            realtime_url += "/"
        return realtime_url
    return get_api_url()


def apply_config(connection_manager, config, updated_at):
    # A poll can finish while the SSE callback waits on the reporting thread.
    updated_at = config.get("configUpdatedAt", updated_at)
    if (
        config.get("success") is False
        or not isinstance(updated_at, int)
        or updated_at <= connection_manager.firewall_lists_updated_at
    ):
        return
    connection_manager.update_service_config({**config, "success": True})
    connection_manager.update_firewall_lists(updated_at)


def get_config(token):
    """Fetches the config from realtime URL"""
    url = get_api_url() + "api/runtime/config"
    headers = {
        "Authorization": str(token),
    }
    response = requests.get(url, headers=headers, timeout=3)  # timeout in 3 seconds
    if response.status_code != 200:
        logger.info("Invalid response from api : %s", response.status_code)

    return response.json()  # Parse and return the JSON response


def get_config_last_updated_at(token):
    """
    Fetches the time when the config was last updated from realtime server
    """
    url = f"{get_realtime_url()}config"
    headers = {
        "Authorization": str(token),
    }
    response = requests.get(url, headers=headers, timeout=3)  # timeout in 3 seconds
    if response.status_code != 200:
        logger.info("Invalid response from realtime api : %s", response.status_code)

    return int(
        response.json().get("configUpdatedAt", 0)
    )  #  Return configUpdatedAt time
