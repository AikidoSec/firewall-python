from types import SimpleNamespace
from unittest.mock import MagicMock

from aikido_zen.storage.firewall_lists import FirewallLists
from aikido_zen.storage.sidequest import Sidequest
from .check_firewall_lists import process


def make_connection_manager():
    sidequest = Sidequest()
    sidequest.apply_config(
        {
            "updatedAt": 1,
            "enabled": True,
            "sidequestIPs": ["1.2.3.4"],
            "responseTimeoutMs": 500,
            "maxBodySizeBytes": 4096,
            "maxInflightRequests": 10,
        }
    )
    return SimpleNamespace(
        firewall_lists=FirewallLists(), sidequest=sidequest, statistics=MagicMock()
    )


def test_sidequest_ip_gets_its_settings():
    result = process(
        make_connection_manager(), {"ip": "1.2.3.4", "user-agent": None}, None
    )
    assert result == {
        "blocked": False,
        "sidequest": {
            "responseTimeoutMs": 500,
            "maxBodySizeBytes": 4096,
            "maxInflightRequests": 10,
        },
    }


def test_other_ip_gets_no_sidequest_settings():
    result = process(
        make_connection_manager(), {"ip": "5.6.7.8", "user-agent": None}, None
    )
    assert result == {"blocked": False}


def test_blocked_sidequest_ip_is_only_blocked():
    connection_manager = make_connection_manager()
    connection_manager.firewall_lists.set_blocked_ips(
        [
            {
                "key": "k",
                "source": "s",
                "description": "known threat actors",
                "ips": ["1.2.3.4"],
            }
        ]
    )
    result = process(connection_manager, {"ip": "1.2.3.4", "user-agent": None}, None)
    assert result["blocked"] is True
    assert "sidequest" not in result
