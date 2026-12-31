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
        """Return the JSON text so unchanged lists can skip parsing."""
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
            return None
        except Exception as e:
            logger.error("Failed to fetch firewall lists: %s", str(e))
            return None
        return res.text if res.status_code == 200 else None

    def fetch_sidequest_config(self, token):
        """Fetches whether Sidequest is enabled, and which client IPs it blocks"""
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
