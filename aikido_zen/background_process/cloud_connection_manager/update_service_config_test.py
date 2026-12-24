"""Test module for update_service_config function"""

import pytest
from unittest.mock import MagicMock, patch
from .update_service_config import update_service_config
from aikido_zen.background_process.service_config import ServiceConfig


def test_update_service_config_outbound_blocking():
    """Test that update_service_config handles outbound request blocking configuration"""

    # Create a mock connection manager with a real ServiceConfig
    connection_manager = MagicMock()
    connection_manager.conf = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )
    connection_manager.block = False

    # Test response with blockNewOutgoingRequests
    res = {
        "success": True,
        "blockNewOutgoingRequests": True,
        "domains": [
            {"hostname": "example.com", "mode": "block"},
            {"hostname": "allowed.com", "mode": "allow"},
        ],
    }

    update_service_config(connection_manager, res)

    # Verify that the outbound blocking configuration was set
    assert connection_manager.conf.block_new_outgoing_requests is True
    assert connection_manager.conf.outbound_domains == {
        "example.com": "block",
        "allowed.com": "allow",
    }


def test_update_service_config_outbound_blocking_false():
    """Test that update_service_config handles blockNewOutgoingRequests=False"""

    # Create a mock connection manager with a real ServiceConfig
    connection_manager = MagicMock()
    connection_manager.conf = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )
    connection_manager.block = True

    # Test response with blockNewOutgoingRequests=False
    res = {"success": True, "blockNewOutgoingRequests": False, "domains": []}

    update_service_config(connection_manager, res)

    # Verify that the outbound blocking configuration was set
    assert connection_manager.conf.block_new_outgoing_requests is False
    assert connection_manager.conf.outbound_domains == {}


def test_update_service_config_outbound_blocking_missing():
    """Test that update_service_config works when outbound blocking fields are missing"""

    # Create a mock connection manager with a real ServiceConfig
    connection_manager = MagicMock()
    connection_manager.conf = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )
    connection_manager.block = False

    # Test response without outbound blocking fields
    res = {
        "success": True,
        "endpoints": [],
        "configUpdatedAt": 1234567890,
    }

    update_service_config(connection_manager, res)

    # Verify that the outbound blocking configuration was not changed
    assert connection_manager.conf.block_new_outgoing_requests is False
    assert connection_manager.conf.outbound_domains == {}


def test_update_service_config_failure():
    """Test that update_service_config does nothing when response indicates failure"""

    # Create a mock connection manager with a real ServiceConfig
    connection_manager = MagicMock()
    connection_manager.conf = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )
    connection_manager.block = False

    # Set initial values
    connection_manager.conf.set_block_new_outgoing_requests(True)
    connection_manager.conf.update_outbound_domains(
        [{"hostname": "test.com", "mode": "block"}]
    )

    # Test failed response
    res = {"success": False, "blockNewOutgoingRequests": False, "domains": []}

    update_service_config(connection_manager, res)

    # Verify that nothing was changed due to failure
    assert connection_manager.conf.block_new_outgoing_requests is True
    assert connection_manager.conf.outbound_domains == {"test.com": "block"}


def test_update_service_config_complete():
    """Test that update_service_config handles all fields correctly"""

    # Create a mock connection manager with a real ServiceConfig
    connection_manager = MagicMock()
    connection_manager.conf = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )
    connection_manager.block = False

    # Test complete response
    res = {
        "success": True,
        "block": True,
        "endpoints": [{"route": "/test", "graphql": False}],
        "configUpdatedAt": 1234567890,
        "blockedUserIds": ["user1", "user2"],
        "allowedIPAddresses": ["192.168.1.1"],
        "receivedAnyStats": True,
        "blockNewOutgoingRequests": True,
        "domains": [
            {"hostname": "blocked.com", "mode": "block"},
            {"hostname": "allowed.com", "mode": "allow"},
            {"hostname": "test.com", "mode": "block"},
        ],
    }

    update_service_config(connection_manager, res)

    # Verify all configurations were updated
    assert connection_manager.block is True
    assert len(connection_manager.conf.endpoints) == 1
    assert connection_manager.conf.last_updated_at == 1234567890
    assert connection_manager.conf.blocked_uids == {"user1", "user2"}
    assert connection_manager.conf.received_any_stats is True
    assert connection_manager.conf.block_new_outgoing_requests is True
    assert connection_manager.conf.outbound_domains == {
        "blocked.com": "block",
        "allowed.com": "allow",
        "test.com": "block",
    }


def test_update_service_config_domains_only():
    """Test that update_service_config handles domains update only"""

    # Create a mock connection manager with a real ServiceConfig
    connection_manager = MagicMock()
    connection_manager.conf = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )
    connection_manager.block = False

    # Test response with only domains
    res = {
        "success": True,
        "domains": [
            {"hostname": "api.example.com", "mode": "block"},
            {"hostname": "cdn.example.com", "mode": "allow"},
        ],
    }

    update_service_config(connection_manager, res)

    # Verify that only domains were updated
    assert connection_manager.conf.block_new_outgoing_requests is False  # Not changed
    assert connection_manager.conf.outbound_domains == {
        "api.example.com": "block",
        "cdn.example.com": "allow",
    }


def test_update_service_config_block_new_outgoing_requests_only():
    """Test that update_service_config handles blockNewOutgoingRequests update only"""

    # Create a mock connection manager with a real ServiceConfig
    connection_manager = MagicMock()
    connection_manager.conf = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )
    connection_manager.block = False

    # Set initial domains
    connection_manager.conf.update_outbound_domains(
        [{"hostname": "existing.com", "mode": "allow"}]
    )

    # Test response with only blockNewOutgoingRequests
    res = {
        "success": True,
        "blockNewOutgoingRequests": True,
    }

    update_service_config(connection_manager, res)

    # Verify that only blockNewOutgoingRequests was updated
    assert connection_manager.conf.block_new_outgoing_requests is True
    assert connection_manager.conf.outbound_domains == {
        "existing.com": "allow"
    }  # Not changed


def test_update_service_config_excluded_user_ids_from_rate_limiting():
    """Test that update_service_config handles excludedUserIdsFromRateLimiting"""
    connection_manager = MagicMock()
    connection_manager.conf = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )
    connection_manager.block = False

    res = {
        "success": True,
        "excludedUserIdsFromRateLimiting": ["user1", "user2"],
    }

    update_service_config(connection_manager, res)

    assert connection_manager.conf.is_user_excluded_from_rate_limiting("user1") is True
    assert connection_manager.conf.is_user_excluded_from_rate_limiting("user2") is True
    assert connection_manager.conf.is_user_excluded_from_rate_limiting("user3") is False


def test_update_service_config_enabled_features():
    """Test that update_service_config handles enabledFeatures"""
    connection_manager = MagicMock()
    connection_manager.conf = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )
    connection_manager.block = False

    res = {
        "success": True,
        "enabledFeatures": ["realtime_updates"],
    }

    update_service_config(connection_manager, res)

    assert connection_manager.conf.is_feature_enabled("realtime_updates") is True
    assert connection_manager.conf.is_feature_enabled("some_other_feature") is False


def test_update_service_config_enabled_features_not_array():
    """Test that update_service_config ignores non-array enabledFeatures"""
    connection_manager = MagicMock()
    connection_manager.conf = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )
    connection_manager.block = False

    res = {
        "success": True,
        "enabledFeatures": "not-an-array",
    }

    update_service_config(connection_manager, res)

    assert connection_manager.conf.is_feature_enabled("not-an-array") is False


def test_update_service_config_enabled_features_empty_list():
    """Test that update_service_config clears enabled features with an empty list"""
    connection_manager = MagicMock()
    connection_manager.conf = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )
    connection_manager.block = False
    connection_manager.conf.update_enabled_features(["realtime_updates"])

    res = {
        "success": True,
        "enabledFeatures": [],
    }

    update_service_config(connection_manager, res)

    assert connection_manager.conf.is_feature_enabled("realtime_updates") is False


def test_update_service_config_enabled_features_not_updated_on_failure():
    """Test that enabledFeatures is left untouched when the response indicates failure"""
    connection_manager = MagicMock()
    connection_manager.conf = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )
    connection_manager.block = False
    connection_manager.conf.update_enabled_features(["realtime_updates"])

    res = {
        "success": False,
        "enabledFeatures": [],
    }

    update_service_config(connection_manager, res)

    assert connection_manager.conf.is_feature_enabled("realtime_updates") is True


def test_update_service_config_excluded_user_ids_not_array():
    """Test that update_service_config ignores non-array excludedUserIdsFromRateLimiting"""
    connection_manager = MagicMock()
    connection_manager.conf = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )
    connection_manager.block = False

    res = {
        "success": True,
        "excludedUserIdsFromRateLimiting": "not-an-array",
    }

    update_service_config(connection_manager, res)

    assert (
        connection_manager.conf.is_user_excluded_from_rate_limiting("not-an-array")
        is False
    )


def test_update_service_config_request_count_exclusions():
    connection_manager = MagicMock()
    connection_manager.conf = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )
    connection_manager.block = False

    res = {
        "success": True,
        "requestCountExclusions": {"exact": ["/api/create"], "suffix": ["/health"]},
    }

    update_service_config(connection_manager, res)

    assert connection_manager.conf.request_count_exclusions_exact == {"/api/create"}
    assert connection_manager.conf.request_count_exclusions_suffix == ("/health",)


@pytest.mark.parametrize("exclusions", [None, "not-an-object", ["/health"]])
def test_update_service_config_keeps_request_count_exclusions_without_an_object(
    exclusions,
):
    connection_manager = MagicMock()
    connection_manager.conf = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )
    connection_manager.block = False
    connection_manager.conf.update_request_count_exclusions({"suffix": ["/health"]})

    update_service_config(connection_manager, {"success": True})
    update_service_config(
        connection_manager, {"success": True, "requestCountExclusions": exclusions}
    )

    assert connection_manager.conf.request_count_exclusions_suffix == ("/health",)
