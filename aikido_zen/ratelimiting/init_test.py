import pytest
from unittest.mock import ANY, MagicMock, patch
from aikido_zen.background_process.service_config import ServiceConfig
from aikido_zen.ratelimiting.rate_limiter import RateLimiter
from . import should_ratelimit_request


def create_route_metadata(method="POST", route="/login"):
    return {"method": method, "url": route, "route": route}


@pytest.fixture
def user():
    """Fixture to create a mock user."""
    return {"id": "user123"}


def create_connection_manager(
    endpoints=[], bypassed_ips=[], excluded_user_ids_from_rate_limiting=[]
):
    cm = MagicMock()
    cm.conf = ServiceConfig(
        endpoints=endpoints,
        last_updated_at=1,
        blocked_uids=[],
        bypassed_ips=bypassed_ips,
        received_any_stats=True,
    )
    cm.conf.update_excluded_user_ids_from_rate_limiting(
        excluded_user_ids_from_rate_limiting
    )
    cm.rate_limiter = RateLimiter(
        max_items=5000, time_to_live_in_ms=120 * 60 * 1000  # 120 minutes
    )
    return cm


@pytest.mark.parametrize(
    "first, second, shared",
    [
        ("192.0.2.1", "192.0.2.1", True),
        ("192.0.2.1", "192.0.2.2", False),
        ("2001:db8:0:1::1", "2001:0DB8:0000:0001:abcd:0:0:2", True),
        ("2001:db8:0:1::1", "2001:db8:0:2::1", False),
        ("fe80::1%en0", "fe80::2%2", True),
        ("::ffff:192.0.2.1", "192.0.2.1", True),
        ("::ffff:192.0.2.1", "0:0:0:0:0:ffff:c000:201", True),
        ("::ffff:192.0.2.1", "0:0:0:0:0:ffff:c000:202", False),
        ("2001:db8::1/64", "2001:db8::2", False),
    ],
)
def test_rate_limits_by_ip(first, second, shared):
    cm = create_connection_manager(
        [
            {
                "method": "POST",
                "route": "/login",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 3,
                    "windowSizeInMS": 60_000,
                },
            },
        ]
    )
    route_metadata = create_route_metadata()
    for _ in range(3):
        assert should_ratelimit_request(route_metadata, first, None, cm) == {
            "block": False
        }

    result = should_ratelimit_request(route_metadata, second, None, cm)
    if shared:
        assert result == {"block": True, "trigger": "ip", "retry_after_seconds": ANY}
    else:
        assert result == {"block": False}


def test_rate_limiting_ip_allowed():
    cm = create_connection_manager(
        [
            {
                "method": "POST",
                "route": "/login",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 3,
                    "windowSizeInMS": 1000,
                },
            },
        ],
        ["1.2.3.4"],
    )

    # Test requests from allowed IP
    route_metadata = create_route_metadata()
    assert should_ratelimit_request(route_metadata, "1.2.3.4", None, cm) == {
        "block": False
    }
    assert should_ratelimit_request(route_metadata, "1.2.3.4", None, cm) == {
        "block": False
    }
    assert should_ratelimit_request(route_metadata, "1.2.3.4", None, cm) == {
        "block": False
    }
    assert should_ratelimit_request(route_metadata, "1.2.3.4", None, cm) == {
        "block": False
    }


def test_rate_limiting_by_user(user):
    cm = create_connection_manager(
        [
            {
                "method": "POST",
                "route": "/login",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 3,
                    "windowSizeInMS": 1000,
                },
            },
        ]
    )

    # Test requests from the same user
    route_metadata = create_route_metadata()
    assert should_ratelimit_request(route_metadata, "1.2.3.4", user, cm) == {
        "block": False
    }
    assert should_ratelimit_request(route_metadata, "1.2.3.5", user, cm) == {
        "block": False
    }
    assert should_ratelimit_request(route_metadata, "1.2.3.6", user, cm) == {
        "block": False
    }
    assert should_ratelimit_request(route_metadata, "1.2.3.7", user, cm) == {
        "block": True,
        "trigger": "user",
        "retry_after_seconds": ANY,
    }


def test_rate_limiting_with_wildcard():
    cm = create_connection_manager(
        [
            {
                "method": "POST",
                "route": "/api/*",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 3,
                    "windowSizeInMS": 1000,
                },
            },
        ]
    )

    # Test requests to different API endpoints
    assert should_ratelimit_request(
        create_route_metadata(route="/api/login"), "1.2.3.4", None, cm
    ) == {"block": False}
    assert should_ratelimit_request(
        create_route_metadata(route="/api/logout"), "1.2.3.4", None, cm
    ) == {"block": False}
    assert should_ratelimit_request(
        create_route_metadata(route="/api/reset-password"), "1.2.3.4", None, cm
    ) == {"block": False}

    # This request should trigger the rate limit
    assert should_ratelimit_request(
        create_route_metadata(route="/api/login"), "1.2.3.4", None, cm
    ) == {"block": True, "trigger": "ip", "retry_after_seconds": ANY}


def test_rate_limiting_with_wildcard2():
    cm = create_connection_manager(
        [
            {
                "method": "*",
                "route": "/api/*",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 3,
                    "windowSizeInMS": 1000,
                },
            },
        ]
    )

    # Test requests to different API endpoints with various methods
    metadata = create_route_metadata(route="/api/login", method="POST")
    assert should_ratelimit_request(metadata, "1.2.3.4", None, cm) == {"block": False}

    metadata = create_route_metadata(route="/api/logout", method="GET")
    assert should_ratelimit_request(metadata, "1.2.3.4", None, cm) == {"block": False}

    metadata = create_route_metadata(route="/api/reset-password", method="PUT")
    assert should_ratelimit_request(metadata, "1.2.3.4", None, cm) == {"block": False}

    # This request should trigger the rate limit
    metadata = create_route_metadata(route="/api/login", method="GET")
    assert should_ratelimit_request(metadata, "1.2.3.4", None, cm) == {
        "block": True,
        "trigger": "ip",
        "retry_after_seconds": ANY,
    }


def test_rate_limiting_by_user_with_same_ip():
    cm = create_connection_manager(
        [
            {
                "method": "POST",
                "route": "/login",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 3,
                    "windowSizeInMS": 1000,
                },
            },
        ]
    )

    # First three requests should not be blocked
    metadata = create_route_metadata(route="/login", method="POST")
    assert should_ratelimit_request(metadata, "1.2.3.4", {"id": "123"}, cm) == {
        "block": False
    }
    assert should_ratelimit_request(metadata, "1.2.3.4", {"id": "123"}, cm) == {
        "block": False
    }
    assert should_ratelimit_request(metadata, "1.2.3.4", {"id": "123"}, cm) == {
        "block": False
    }

    # This request should trigger the rate limit
    assert should_ratelimit_request(metadata, "1.2.3.4", {"id": "123"}, cm) == {
        "block": True,
        "trigger": "user",
        "retry_after_seconds": ANY,
    }


def test_rate_limiting_by_user_with_different_ips():
    cm = create_connection_manager(
        [
            {
                "method": "POST",
                "route": "/login",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 3,
                    "windowSizeInMS": 1000,
                },
            },
        ]
    )

    # First request from first IP
    metadata = create_route_metadata(route="/login", method="POST")
    assert should_ratelimit_request(metadata, "1.2.3.4", {"id": "123"}, cm) == {
        "block": False
    }

    # First request from second IP
    assert should_ratelimit_request(metadata, "4.3.2.1", {"id": "123"}, cm) == {
        "block": False
    }

    # Second request from first IP
    assert should_ratelimit_request(metadata, "1.2.3.4", {"id": "123"}, cm) == {
        "block": False
    }

    # This request from second IP should trigger the rate limit
    assert should_ratelimit_request(metadata, "4.3.2.1", {"id": "123"}, cm) == {
        "block": True,
        "trigger": "user",
        "retry_after_seconds": ANY,
    }


def test_rate_limiting_same_ip_different_users():
    cm = create_connection_manager(
        [
            {
                "method": "POST",
                "route": "/login",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 3,
                    "windowSizeInMS": 1000,
                },
            },
        ]
    )

    # First request from user 1
    metadata = create_route_metadata(route="/login", method="POST")
    assert should_ratelimit_request(metadata, "1.2.3.4", {"id": "123"}, cm) == {
        "block": False
    }

    # First request from user 2
    assert should_ratelimit_request(metadata, "1.2.3.4", {"id": "123456"}, cm) == {
        "block": False
    }

    # Second request from user 1
    assert should_ratelimit_request(metadata, "1.2.3.4", {"id": "123"}, cm) == {
        "block": False
    }

    # Second request from user 2
    assert should_ratelimit_request(metadata, "1.2.3.4", {"id": "123456"}, cm) == {
        "block": False
    }


def test_does_not_ratelimit_bypassed_ip_with_user():
    pass  # Really?


def test_works_with_setuser_after_first_ratelimit():
    pass


import pytest


def test_rate_limiting_bypassed_ip_with_user():
    cm = create_connection_manager(
        [
            {
                "method": "POST",
                "route": "/login",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 3,
                    "windowSizeInMS": 1000,
                },
            },
        ],
        ["1.2.3.4"],
    )

    # All requests from the bypassed IP should not be blocked
    metadata = create_route_metadata(route="/login", method="POST")
    assert should_ratelimit_request(metadata, "1.2.3.4", {"id": "123"}, cm) == {
        "block": False
    }
    assert should_ratelimit_request(metadata, "1.2.3.4", {"id": "123"}, cm) == {
        "block": False
    }
    assert should_ratelimit_request(metadata, "1.2.3.4", {"id": "123"}, cm) == {
        "block": False
    }
    assert should_ratelimit_request(metadata, "1.2.3.4", {"id": "123"}, cm) == {
        "block": False
    }


def test_rate_limits_by_user_with_different_ips():
    user = {"id": "123"}
    cm = create_connection_manager(
        [
            {
                "method": "POST",
                "route": "/login",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 3,
                    "windowSizeInMS": 1000,
                },
            },
        ]
    )
    route_metadata = create_route_metadata()
    # First request from user 123, IP 1.2.3.4
    assert should_ratelimit_request(route_metadata, "1.2.3.4", user, cm, "group1") == {
        "block": False
    }
    # First request from user 123, IP 4.3.2.1
    assert should_ratelimit_request(route_metadata, "4.3.2.1", user, cm, "group1") == {
        "block": False
    }
    # Second request from user 123, IP 1.2.3.4
    assert should_ratelimit_request(route_metadata, "1.2.3.4", user, cm, "group1") == {
        "block": False
    }
    # This request should trigger the rate limit by group
    assert should_ratelimit_request(route_metadata, "4.3.2.1", user, cm, "group1") == {
        "block": True,
        "trigger": "group",
        "retry_after_seconds": ANY,
    }


def test_rate_limits_different_users_in_same_group():
    cm = create_connection_manager(
        [
            {
                "method": "POST",
                "route": "/login",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 3,
                    "windowSizeInMS": 1000,
                },
            },
        ]
    )
    route_metadata = create_route_metadata()
    # First request from user 123, IP 1.2.3.4
    assert should_ratelimit_request(
        route_metadata, "1.2.3.4", {"id": "123"}, cm, "group1"
    ) == {"block": False}
    # First request from user 456, IP 4.3.2.1
    assert should_ratelimit_request(
        route_metadata, "4.3.2.1", {"id": "456"}, cm, "group1"
    ) == {"block": False}
    # Second request from user 789, IP 1.2.3.4
    assert should_ratelimit_request(
        route_metadata, "1.2.3.4", {"id": "789"}, cm, "group1"
    ) == {"block": False}
    # This request should trigger the rate limit by group
    assert should_ratelimit_request(
        route_metadata, "4.3.2.1", {"id": "101112"}, cm, "group1"
    ) == {
        "block": True,
        "trigger": "group",
        "retry_after_seconds": ANY,
    }


def test_works_with_multiple_rate_limit_groups_and_different_users():
    cm = create_connection_manager(
        [
            {
                "method": "POST",
                "route": "/login",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 2,
                    "windowSizeInMS": 1000,
                },
            },
        ]
    )
    route_metadata = create_route_metadata()
    # First request from user 123, group1
    assert should_ratelimit_request(
        route_metadata, "1.2.3.4", {"id": "123"}, cm, "group1"
    ) == {"block": False}
    # Second request from user 789, group1
    assert should_ratelimit_request(
        route_metadata, "1.2.3.4", {"id": "789"}, cm, "group1"
    ) == {"block": False}
    # First request from user 101112, group2
    assert should_ratelimit_request(
        route_metadata, "4.3.2.1", {"id": "101112"}, cm, "group2"
    ) == {"block": False}
    # This request should trigger the rate limit for group1
    assert should_ratelimit_request(
        route_metadata, "1.2.3.4", {"id": "789"}, cm, "group1"
    ) == {
        "block": True,
        "trigger": "group",
        "retry_after_seconds": ANY,
    }
    # This request should also trigger the rate limit for group1
    assert should_ratelimit_request(
        route_metadata, "1.2.3.4", {"id": "4321"}, cm, "group1"
    ) == {
        "block": True,
        "trigger": "group",
        "retry_after_seconds": ANY,
    }
    # First request from user 953, group2
    assert should_ratelimit_request(
        route_metadata, "4.3.2.1", {"id": "953"}, cm, "group2"
    ) == {"block": False}
    # This request should trigger the rate limit for group2
    assert should_ratelimit_request(
        route_metadata, "4.3.2.1", {"id": "1563"}, cm, "group2"
    ) == {
        "block": True,
        "trigger": "group",
        "retry_after_seconds": ANY,
    }


def test_rate_limits_by_group_if_user_is_not_set():
    cm = create_connection_manager(
        [
            {
                "method": "POST",
                "route": "/login",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 3,
                    "windowSizeInMS": 1000,
                },
            },
        ]
    )
    route_metadata = create_route_metadata()
    # First request, no user, IP 1.2.3.4
    assert should_ratelimit_request(route_metadata, "1.2.3.4", None, cm, "group1") == {
        "block": False
    }
    # Second request, no user, IP 4.3.2.1
    assert should_ratelimit_request(route_metadata, "4.3.2.1", None, cm, "group1") == {
        "block": False
    }
    # Third request, no user, IP 1.2.3.4
    assert should_ratelimit_request(route_metadata, "1.2.3.4", None, cm, "group1") == {
        "block": False
    }
    # This request should trigger the rate limit by group
    assert should_ratelimit_request(route_metadata, "4.3.2.1", None, cm, "group1") == {
        "block": True,
        "trigger": "group",
        "retry_after_seconds": ANY,
    }


def test_does_not_rate_limit_excluded_users():
    cm = create_connection_manager(
        [
            {
                "method": "POST",
                "route": "/login",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 3,
                    "windowSizeInMS": 1000,
                },
            },
        ],
        excluded_user_ids_from_rate_limiting=["excluded-user-id"],
    )
    route_metadata = create_route_metadata()
    excluded_user = {"id": "excluded-user-id"}
    for _ in range(5):
        assert should_ratelimit_request(
            route_metadata, "1.2.3.4", excluded_user, cm
        ) == {"block": False}


def test_does_not_rate_limit_excluded_users_in_group():
    cm = create_connection_manager(
        [
            {
                "method": "POST",
                "route": "/login",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 3,
                    "windowSizeInMS": 1000,
                },
            },
        ],
        excluded_user_ids_from_rate_limiting=["excluded-user-id"],
    )
    route_metadata = create_route_metadata()
    excluded_user = {"id": "excluded-user-id"}
    for _ in range(5):
        assert should_ratelimit_request(
            route_metadata, "1.2.3.4", excluded_user, cm, "group1"
        ) == {"block": False}


@pytest.mark.parametrize(
    "user, group, trigger",
    [
        (None, None, "ip"),
        ({"id": "123"}, None, "user"),
        ({"id": "123"}, "group1", "group"),
    ],
)
def test_returns_retry_after_seconds(user, group, trigger):
    cm = create_connection_manager(
        [
            {
                "method": "POST",
                "route": "/login",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 3,
                    "windowSizeInMS": 60_000,
                },
            },
        ]
    )
    route_metadata = create_route_metadata()
    with patch("aikido_zen.ratelimiting.rate_limiter.get_unixtime_ms") as clock:
        for time_in_ms in [0, 20_000, 40_000]:
            clock.return_value = time_in_ms
            assert should_ratelimit_request(
                route_metadata, "1.2.3.4", user, cm, group
            ) == {"block": False}

        clock.return_value = 50_000
        assert should_ratelimit_request(route_metadata, "1.2.3.4", user, cm, group) == {
            "block": True,
            "trigger": trigger,
            "retry_after_seconds": 31,
        }


def test_blocks_without_retry_after_when_max_requests_is_zero():
    cm = create_connection_manager(
        [
            {
                "method": "POST",
                "route": "/login",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 0,
                    "windowSizeInMS": 60_000,
                },
            },
        ]
    )
    route_metadata = create_route_metadata()
    for _ in range(2):
        assert should_ratelimit_request(route_metadata, "1.2.3.4", None, cm) == {
            "block": True,
            "trigger": "ip",
            "retry_after_seconds": None,
        }
