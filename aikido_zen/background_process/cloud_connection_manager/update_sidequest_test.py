import pytest

from aikido_zen.background_process.cloud_connection_manager import (
    CloudConnectionManager,
)
from .update_sidequest import update_sidequest

CONFIG = {
    "updatedAt": 1,
    "enabled": True,
    "sidequestIPs": ["1.2.3.4"],
    "responseTimeoutMs": 500,
    "maxBodySizeBytes": 4096,
    "maxInflightRequests": 10,
}


class MockApi:
    def __init__(self):
        self.responses = []

    def fetch_sidequest_config(self, token):
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


@pytest.fixture
def connection_manager():
    return CloudConnectionManager(
        block=False, api=MockApi(), token="valid_token", serverless=False
    )


def test_update_sidequest_applies_the_config(connection_manager):
    connection_manager.api.responses.append(CONFIG)
    update_sidequest(connection_manager)
    assert connection_manager.sidequest.is_sidequest_ip("1.2.3.4")
    assert connection_manager.sidequest.settings == {
        "responseTimeoutMs": 500,
        "maxInflightRequests": 10,
    }


@pytest.mark.parametrize(
    "response",
    [
        {"success": False, "error": "timeout"},
        {**CONFIG, "updatedAt": 2, "responseTimeoutMs": 0},
        ValueError("unexpected"),
    ],
)
def test_update_sidequest_keeps_the_last_config_on_errors(connection_manager, response):
    connection_manager.api.responses.extend([CONFIG, response])
    update_sidequest(connection_manager)
    update_sidequest(connection_manager)
    assert connection_manager.sidequest.is_sidequest_ip("1.2.3.4")
