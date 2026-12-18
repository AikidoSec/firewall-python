"""
Exports the HTTP API class
"""

import aikido_zen.background_process.requests as requests
from aikido_zen.background_process.api import ReportingApi
from aikido_zen.background_process.requests.errors import TimeoutExceeded
from aikido_zen.helpers.logging import logger


class ReportingApiHTTP(ReportingApi):
    """HTTP Reporting API"""

    def __init__(self, reporting_url):
        self.reporting_url = reporting_url

    def report(self, token, event, timeout_in_sec):
        try:
            res = requests.post(
                self.reporting_url + "api/runtime/events",
                json=event,
                timeout=timeout_in_sec,
                headers=get_headers(token),
            )
        except TimeoutExceeded:
            return {"success": False, "error": "timeout"}
        except Exception as e:
            logger.error("Failed to report event : %s(%s)", str(e.__class__), str(e))
            return {"success": False, "error": "unknown"}
        return self.to_api_response(res)

    def fetch_firewall_lists(self, token):
        """
        Fetches firewall lists from aikido's servers
        If successful the current API returns :
        - `allowedIPAddresses` : An array with iplist entries which are the only ones allowed
        - `blockedIPAddresses` : An array with iplist entries that are blocked
        - `monitoredIPAddresses` : An array with iplist entries that are counted but not blocked
        - `blockedUserAgents` : A string with a simple regex to match user agents with
        - `monitoredUserAgents` : A string with a simple regex to match monitored user agents with
        - `userAgentDetails` : An array of {key, pattern}, to report which user agent matched
        """
        try:
            res = requests.get(
                self.reporting_url + "api/runtime/firewall/lists",
                timeout=20,
                headers={
                    # We need to set the Accept-Encoding header to "gzip" to receive the response in gzip format
                    "Accept-Encoding": "gzip",
                    "Authorization": str(token),
                },
            )
        except TimeoutExceeded:
            return {"success": False, "error": "timeout"}
        except Exception as e:
            logger.error("Failed to fetch firewall lists: %s", str(e))
            return {"success": False, "error": "unknown"}
        return self.to_api_response(res)

    def fetch_sidequest_config(self, token):
        """Fetches which client IPs get decoys, and the limits for looking them up"""
        try:
            res = requests.get(
                self.reporting_url + "api/runtime/sidequest/config",
                timeout=10,
                headers={"Authorization": str(token)},
            )
        except TimeoutExceeded:
            return {"success": False, "error": "timeout"}
        except Exception as e:
            logger.debug("Failed to fetch Sidequest config: %s", str(e))
            return {"success": False, "error": "unknown"}
        return self.to_api_response(res)


def get_headers(token):
    """Returns headers"""
    return {"Content-Type": "application/json", "Authorization": str(token)}
