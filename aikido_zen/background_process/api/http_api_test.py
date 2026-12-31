import json
from unittest.mock import Mock, patch

import pytest
from aikido_zen.background_process.api.http_api import ReportingApiHTTP

# Sample event data for testing
sample_event = {"event_type": "test_event", "data": {"key": "value"}}


def test_report_data_401_code():
    api = ReportingApiHTTP("https://guard.aikido.dev/")

    response = api.report("wrong_token", sample_event, 5)

    assert response == {"success": False, "error": "invalid_token"}


def test_report_local_valid():
    api = ReportingApiHTTP("http://localhost:5050/")

    response = api.report("mocked_token", sample_event, 5)

    assert response == {
        "success": True,
        "blockedUserIds": [],
        "endpoints": [
            {
                "forceProtectionOff": False,
                "graphql": False,
                "method": "*",
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 2,
                    "windowSizeInMS": 5000,
                },
                "route": "/test_ratelimiting_1",
            }
        ],
        "domains": [],
        "blockNewOutgoingRequests": False,
        "receivedAnyStats": False,
    }


def test_report_local_timeout():
    api = ReportingApiHTTP("http://localhost:5050/timeout5/")

    response = api.report("mocked_token", sample_event, 4)

    assert response == {"success": False, "error": "timeout"}


@pytest.mark.parametrize("status", [401, 429, 500])
def test_firewall_lists_ignore_error_bodies(status):
    api = ReportingApiHTTP("http://localhost:5050/")
    response = Mock(status_code=status, text='{"success": true}')
    with patch("aikido_zen.background_process.requests.get", return_value=response):
        assert api.fetch_firewall_lists("token") is None


def test_local_gzip():
    api = ReportingApiHTTP("http://localhost:5050/")
    response = json.loads(api.fetch_firewall_lists("token"))

    assert response == {
        "success": True,
        "allowedIPAddresses": [],
        "blockedIPAddresses": [
            {
                "key": "geoip/blocked",
                "description": "geo restrictions",
                "ips": ["1.2.3.4"],
                "source": "geoip",
            }
        ],
        "monitoredIPAddresses": [
            {
                "key": "tor/exit_nodes",
                "description": "Tor exit nodes",
                "ips": ["1.2.3.4", "9.9.9.9"],
                "source": "tor",
            }
        ],
        "blockedUserAgents": "",
        "monitoredUserAgents": "MonitoredTestBot",
        "userAgentDetails": [
            {"key": "monitoredtestbot", "pattern": "MonitoredTestBot"}
        ],
    }


def test_fetch_sidequest_config_local():
    api = ReportingApiHTTP("http://localhost:5050/")
    response = api.fetch_sidequest_config("token")

    assert response == {
        "updatedAt": 1,
        "enabled": True,
        "sidequestIPs": ["45.33.32.156"],
    }
