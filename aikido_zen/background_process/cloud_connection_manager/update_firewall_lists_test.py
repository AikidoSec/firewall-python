import json
from unittest.mock import Mock

import pytest

from aikido_zen.background_process.cloud_connection_manager import (
    CloudConnectionManager,
)
from aikido_zen.thread.thread_cache import ThreadCache
from aikido_zen.helpers import zen_internals
from .update_firewall_lists import update_firewall_lists


@pytest.fixture
def lists():
    return {
        "success": True,
        "blockedIPAddresses": [{"source": "example", "ips": ["192.168.1.0/24"]}],
        "allowedIPAddresses": [{"ips": ["8.8.8.8"]}, {"ips": ["9.9.9.0/24"]}],
        "blockedUserAgents": "BadBot|Test",
    }


@pytest.fixture
def worker():
    return ThreadCache()


@pytest.fixture
def connection_manager(worker, lists):
    api = Mock()
    api.fetch_firewall_lists.side_effect = lambda token: json.dumps(lists)
    manager = CloudConnectionManager(False, api, "valid_token", False)
    manager.subscriptions.publish_firewall_lists = (
        lambda snapshot: worker.apply_firewall_lists(
            json.loads(snapshot)["firewall_lists"]
        )
    )
    return manager


def test_update_firewall_lists_success(connection_manager, worker):
    update_firewall_lists(connection_manager)
    firewall_lists = worker.firewall_lists
    assert firewall_lists.get_ip_block_reason("192.168.1.1", worker.stats)
    assert firewall_lists.get_ip_block_reason("192.168.1.2", worker.stats)
    assert firewall_lists.is_allowed_ip("8.8.8.8")
    assert firewall_lists.is_allowed_ip("9.9.9.50")
    assert firewall_lists.is_allowed_ip("192.168.2.50")
    assert not firewall_lists.is_allowed_ip("1.1.1.1")
    assert firewall_lists.is_user_agent_blocked("bAdBoT test woop wop", worker.stats)
    assert not firewall_lists.is_user_agent_blocked("", worker.stats)
    assert not firewall_lists.is_user_agent_blocked(None, worker.stats)


@pytest.mark.parametrize("field", ["allowedIPAddresses", "blockedIPAddresses"])
def test_failed_rebuild_keeps_all_lists(
    connection_manager, worker, lists, monkeypatch, caplog, field
):
    update_firewall_lists(connection_manager)
    current = worker.firewall_lists
    monkeypatch.setattr(zen_internals, "_ip_matcher_create", lambda *args: None)
    lists["blockedIPAddresses"] = []
    lists["allowedIPAddresses"] = []
    lists[field] = [{"source": "example", "ips": ["1.2.3.4"]}]
    lists["blockedUserAgents"] = ""
    update_firewall_lists(connection_manager)

    assert "IP list example could not be built" in caplog.text
    assert worker.firewall_lists is current
    assert not current.is_allowed_ip("1.1.1.1")
    assert current.is_allowed_ip("9.9.9.50")
    assert current.get_ip_block_reason("192.168.1.1", worker.stats)
    assert current.is_user_agent_blocked("BadBot", worker.stats)


@pytest.mark.parametrize("invalid_network", ["not-a-network", "\udc80.1.1.1"])
def test_update_firewall_lists_skips_invalid_networks_and_logs_them(
    connection_manager, worker, lists, caplog, invalid_network
):
    update_firewall_lists(connection_manager)

    lists["blockedIPAddresses"] = [
        {"source": "new", "ips": ["10.0.0.0/8", invalid_network]}
    ]
    lists["allowedIPAddresses"] = []
    lists["blockedUserAgents"] = "NewBot"
    update_firewall_lists(connection_manager)

    assert "IP list new has 1 invalid network(s)" in caplog.text
    assert worker.firewall_lists.get_ip_block_reason("10.0.0.1", worker.stats)
    assert not worker.firewall_lists.get_ip_block_reason("192.168.1.1", worker.stats)
    assert worker.firewall_lists.is_allowed_ip("1.1.1.1")
    assert worker.firewall_lists.is_user_agent_blocked("NewBot", worker.stats)
    assert not worker.firewall_lists.is_user_agent_blocked("BadBot", worker.stats)


@pytest.mark.parametrize(
    "allowed_entry",
    [
        {"source": "list1", "description": "Example description"},
        {"source": "list1", "description": "Example description", "ips": None},
        {"source": "list1", "description": "Example description", "ips": []},
    ],
)
def test_update_firewall_lists_skips_an_allowlist_entry_without_ips(
    worker, allowed_entry
):
    worker.apply_firewall_lists(
        {
            "blockedIPAddresses": [{"ips": ["10.0.0.0/8"]}],
            "allowedIPAddresses": [allowed_entry],
            "blockedUserAgents": "NewBot",
        }
    )

    assert worker.firewall_lists.is_allowed_ip("8.8.8.8")
    assert worker.firewall_lists.get_ip_block_reason("10.0.0.1", worker.stats)
    assert worker.firewall_lists.is_user_agent_blocked("NewBot", worker.stats)


def test_update_firewall_lists_skips_an_allowlist_entry_with_only_invalid_ips(
    worker, caplog
):
    worker.apply_firewall_lists(
        {"allowedIPAddresses": [{"source": "list1", "ips": ["foobar", "1.2.3.4/99"]}]}
    )

    assert "IP list list1 has 2 invalid network(s)" in caplog.text
    assert worker.firewall_lists.is_allowed_ip("8.8.8.8")


@pytest.mark.parametrize("ips", ["5.6.7.8", {"a": 1}, 5, True])
@pytest.mark.parametrize("list_type", ["blocked", "allowed"])
def test_update_firewall_lists_keeps_all_lists_when_ips_is_not_a_list(
    connection_manager, worker, lists, caplog, ips, list_type
):
    update_firewall_lists(connection_manager)

    malformed = {"source": "broken", "description": "Example", "ips": ips}
    lists["allowedIPAddresses"] = []
    lists["blockedIPAddresses"] = [{"ips": ["10.0.0.0/8"]}]
    lists[f"{list_type}IPAddresses"].append(malformed)
    lists["blockedUserAgents"] = "NewBot"
    update_firewall_lists(connection_manager)

    assert "IP list broken has no list of IPs" in caplog.text
    assert worker.firewall_lists.get_ip_block_reason("192.168.1.1", worker.stats)
    assert not worker.firewall_lists.get_ip_block_reason("10.0.0.1", worker.stats)
    assert worker.firewall_lists.is_allowed_ip("9.9.9.50")
    assert not worker.firewall_lists.is_allowed_ip("1.1.1.1")
    assert worker.firewall_lists.is_user_agent_blocked("BadBot", worker.stats)
    assert not worker.firewall_lists.is_user_agent_blocked("NewBot", worker.stats)


@pytest.mark.parametrize(
    "blocked_entry",
    [
        {"source": "new", "ips": ["10.0.0.0/8"]},
        {"source": "new", "description": "", "ips": ["10.0.0.0/8"]},
    ],
)
def test_update_firewall_lists_blocks_ips_from_a_list_without_description(
    worker, blocked_entry
):
    worker.apply_firewall_lists({"blockedIPAddresses": [blocked_entry]})

    assert (
        worker.firewall_lists.get_ip_block_reason("10.0.0.1", worker.stats)
        == "a firewall list"
    )


def test_update_firewall_lists_without_ip_matcher(
    connection_manager, worker, monkeypatch
):
    monkeypatch.setattr("aikido_zen.helpers.zen_internals._ip_matcher_create", None)

    update_firewall_lists(connection_manager)

    assert not worker.firewall_lists.get_ip_block_reason("192.168.1.1", worker.stats)
    assert worker.firewall_lists.is_allowed_ip("1.1.1.1")
    assert worker.firewall_lists.is_user_agent_blocked("BadBot", worker.stats)


@pytest.mark.parametrize("pattern", ["", "[abc"])
def test_invalid_or_empty_user_agent_still_applies_ip_lists(
    connection_manager, worker, lists, pattern
):
    lists["blockedUserAgents"] = pattern
    update_firewall_lists(connection_manager)
    assert worker.firewall_lists.get_ip_block_reason("192.168.1.1", worker.stats)
    assert worker.firewall_lists.get_ip_block_reason("192.168.1.2", worker.stats)
    assert not worker.firewall_lists.is_user_agent_blocked("BadBot", worker.stats)


def test_invalid_pattern_clears_previous_user_agent_rule(
    connection_manager, worker, lists
):
    update_firewall_lists(connection_manager)
    assert worker.firewall_lists.is_user_agent_blocked("BadBot", worker.stats)

    lists["blockedUserAgents"] = "[abc"
    lists["blockedIPAddresses"] = [{"ips": ["8.8.8.8"]}]
    update_firewall_lists(connection_manager)

    assert not worker.firewall_lists.is_user_agent_blocked("BadBot", worker.stats)
    assert worker.firewall_lists.get_ip_block_reason("8.8.8.8", worker.stats)


@pytest.mark.parametrize("token, serverless", [(None, False), ("token", True)])
def test_skip_fetch_without_token_or_in_serverless_mode(
    connection_manager, token, serverless
):
    connection_manager.token = token
    connection_manager.serverless = serverless
    update_firewall_lists(connection_manager)
    connection_manager.api.fetch_firewall_lists.assert_not_called()


@pytest.mark.parametrize(
    "failure", [None, json.dumps({"success": False}), Exception("API error")]
)
def test_failed_fetch_keeps_current_lists(connection_manager, worker, failure):
    update_firewall_lists(connection_manager)
    current = worker.firewall_lists
    connection_manager.api.fetch_firewall_lists.side_effect = [failure]
    update_firewall_lists(connection_manager)
    assert worker.firewall_lists is current


@pytest.fixture
def monitored_lists():
    return {
        "success": True,
        "blockedIPAddresses": [{"key": "geoip/blocked", "ips": ["1.2.3.4"]}],
        "allowedIPAddresses": [],
        "monitoredIPAddresses": [
            {"key": "tor/exit_nodes", "source": "tor", "ips": ["9.9.9.9"]}
        ],
        "blockedUserAgents": "GPTBot",
        "monitoredUserAgents": "ClaudeBot",
        "userAgentDetails": [
            {"key": "gptbot", "pattern": "GPTBot"},
            {"key": "claudebot", "pattern": "ClaudeBot"},
            {"key": "invalid", "pattern": "[abc"},
        ],
    }


def test_update_firewall_lists_monitored_lists(
    connection_manager, worker, monitored_lists
):
    connection_manager.api.fetch_firewall_lists.side_effect = lambda token: json.dumps(
        monitored_lists
    )
    update_firewall_lists(connection_manager)
    firewall_lists = worker.firewall_lists

    assert not firewall_lists.get_ip_block_reason("9.9.9.9", worker.stats)
    assert firewall_lists.get_ip_block_reason("1.2.3.4", worker.stats)
    assert worker.stats.ip_addresses_breakdown == {
        "tor/exit_nodes": 1,
        "geoip/blocked": 1,
    }
    assert not firewall_lists.is_user_agent_blocked(
        "Mozilla/5.0 (claudebot/1.0)", worker.stats
    )
    assert worker.stats.user_agents_breakdown == {"claudebot": 1}


def test_update_firewall_lists_without_monitored_lists(connection_manager, worker):
    update_firewall_lists(connection_manager)
    firewall_lists = worker.firewall_lists

    assert firewall_lists.get_ip_block_reason("192.168.1.1", worker.stats)
    assert firewall_lists.monitored_ips == []
    assert not firewall_lists.is_user_agent_blocked("ClaudeBot", worker.stats)
    assert not worker.stats.user_agents_breakdown


def test_update_firewall_lists_invalid_monitored_user_agents(
    connection_manager, worker, monitored_lists
):
    connection_manager.api.fetch_firewall_lists.side_effect = lambda token: json.dumps(
        monitored_lists
    )
    monitored_lists["monitoredUserAgents"] = "[abc"
    update_firewall_lists(connection_manager)
    firewall_lists = worker.firewall_lists

    assert not firewall_lists.is_user_agent_blocked("ClaudeBot", worker.stats)
    assert firewall_lists.is_user_agent_blocked("GPTBot/1.0", worker.stats)
    assert worker.stats.user_agents_breakdown == {"gptbot": 1}


def test_update_firewall_lists_drops_a_monitored_list_that_fails_to_build(
    connection_manager, worker, monkeypatch, monitored_lists
):
    update_firewall_lists(connection_manager)

    real_create = zen_internals._ip_matcher_create
    monkeypatch.setattr(
        "aikido_zen.helpers.zen_internals._ip_matcher_create",
        lambda networks, size: (
            None if networks == b"9.9.9.9" else real_create(networks, size)
        ),
    )
    connection_manager.api.fetch_firewall_lists.side_effect = lambda token: json.dumps(
        monitored_lists
    )
    update_firewall_lists(connection_manager)

    firewall_lists = worker.firewall_lists
    assert firewall_lists.get_ip_block_reason("1.2.3.4", worker.stats)
    assert not firewall_lists.get_ip_block_reason("192.168.1.1", worker.stats)
    assert firewall_lists.is_user_agent_blocked("GPTBot", worker.stats)
    assert firewall_lists.monitored_ips == []
    assert not firewall_lists.get_ip_block_reason("9.9.9.9", worker.stats)
    assert worker.stats.ip_addresses_breakdown == {"geoip/blocked": 1}
    assert worker.stats.user_agents_breakdown == {"gptbot": 1}


def test_update_firewall_lists_skips_invalid_monitored_networks(
    connection_manager, worker, caplog, monitored_lists
):
    connection_manager.api.fetch_firewall_lists.side_effect = lambda token: json.dumps(
        monitored_lists
    )
    monitored_lists["monitoredIPAddresses"][0]["ips"] = ["9.9.9.9", "not-a-network"]
    update_firewall_lists(connection_manager)

    assert "IP list tor has 1 invalid network(s)" in caplog.text
    assert not worker.firewall_lists.get_ip_block_reason("9.9.9.9", worker.stats)
    assert worker.stats.ip_addresses_breakdown == {"tor/exit_nodes": 1}


def test_update_firewall_lists_skips_a_monitored_entry_that_is_not_an_object(
    connection_manager, worker, monitored_lists
):
    connection_manager.api.fetch_firewall_lists.side_effect = lambda token: json.dumps(
        monitored_lists
    )
    monitored_lists["monitoredIPAddresses"].insert(0, None)
    update_firewall_lists(connection_manager)
    firewall_lists = worker.firewall_lists

    assert firewall_lists.get_ip_block_reason("1.2.3.4", worker.stats)
    assert not firewall_lists.get_ip_block_reason("9.9.9.9", worker.stats)
    assert worker.stats.ip_addresses_breakdown == {
        "tor/exit_nodes": 1,
        "geoip/blocked": 1,
    }
