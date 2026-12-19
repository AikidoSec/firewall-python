import json
from collections import UserDict

import pytest
from unittest.mock import MagicMock, patch
import aikido_zen.test_utils as test_utils

from aikido_zen.api_discovery.get_api_info import get_api_info
from aikido_zen.background_process.cloud_connection_manager import (
    CloudConnectionManager,
)
from aikido_zen.background_process.commands import sync_data
from aikido_zen.background_process.routes import Routes
from aikido_zen.sources.functions.request_handler import post_response
from .thread_cache import ThreadCache, global_thread_cache
from .. import set_user
from ..background_process.packages import PackagesStore
from ..background_process.service_config import ServiceConfig
from ..context import Context, current_context
from aikido_zen.helpers.ip_matcher import IPMatcher


def over_ipc(value):
    return json.loads(json.dumps(value))


@pytest.fixture
def thread_cache():
    """Fixture to create a ThreadCache instance."""
    with test_utils.patch_time(time_ms=-1):
        return ThreadCache()


@pytest.fixture(autouse=True)
def run_around_tests():
    test_utils.generate_and_set_context()
    yield
    # get_cache() would start a real worker during teardown.
    global_thread_cache.reset()
    current_context.set(None)


@pytest.fixture
def sync(monkeypatch):
    cache = ThreadCache()
    manager = CloudConnectionManager(False, MagicMock(), "test-token", None)
    manager.conf.last_updated_at = 1
    manager.report_api_event = MagicMock(return_value={"success": False})
    context = Context(body={"name": "example"})
    context.route, context.method, context.remote_address = "/test", "POST", "1.2.3.4"
    token = current_context.set(context)
    ipc = MagicMock()
    ipc.send_message.side_effect = lambda message: sync_data.process(
        manager, over_ipc(message.request), None
    )
    generate_schema = MagicMock(wraps=get_api_info)
    monkeypatch.setattr("aikido_zen.background_process.ipc.IPCClient.get", lambda: ipc)
    monkeypatch.setattr(
        "aikido_zen.sources.functions.request_handler.get_cache", lambda: cache
    )
    monkeypatch.setattr(
        "aikido_zen.sources.functions.request_handler.get_api_info", generate_schema
    )
    yield cache, manager, ipc, generate_schema, context
    current_context.reset(token)


def test_initialization(thread_cache: ThreadCache):
    """Test that the ThreadCache initializes correctly."""
    assert isinstance(thread_cache.routes, Routes)
    assert isinstance(thread_cache.config.bypassed_ips, IPMatcher)
    assert thread_cache.get_endpoints() == []
    assert thread_cache.config.blocked_uids == set()
    assert thread_cache.stats.get_record()["requests"] == {
        "total": 0,
        "rateLimited": 0,
        "aborted": 0,
        "attacksDetected": {"total": 0, "blocked": 0},
        "attackWaves": {"total": 0, "blocked": 0},
    }


def test_is_bypassed_ip(thread_cache: ThreadCache):
    """Test checking if an IP is bypassed."""
    thread_cache.config.bypassed_ips = IPMatcher(["192.168.1.1"])
    assert thread_cache.is_bypassed_ip("192.168.1.1") is True
    assert thread_cache.is_bypassed_ip("192.168.1.2") is False
    thread_cache.config.bypassed_ips = IPMatcher(["192.168.1.1", "10.0.0.1/32"])
    assert thread_cache.is_bypassed_ip("10.0.0.1") is True
    assert thread_cache.is_bypassed_ip("10.0.0.2.2") is False


def test_is_user_blocked(thread_cache: ThreadCache):
    """Test checking if a user ID is blocked."""
    thread_cache.config.blocked_uids.add("user123")
    assert thread_cache.is_user_blocked("user123") is True
    assert thread_cache.is_user_blocked("user456") is False


def test_reset(thread_cache: ThreadCache):
    """Test that reset empties the cache."""
    thread_cache.config.bypassed_ips = IPMatcher(["192.168.1.1"])
    thread_cache.config.blocked_uids.add("user123")
    thread_cache.stats.increment_total_hits()
    thread_cache.stats.on_detected_attack(blocked=True, operation="test")

    thread_cache.reset()

    assert isinstance(thread_cache.config.bypassed_ips, IPMatcher)
    assert thread_cache.config.blocked_uids == set()
    assert thread_cache.stats.get_record()["requests"] == {
        "total": 0,
        "rateLimited": 0,
        "aborted": 0,
        "attacksDetected": {"total": 0, "blocked": 0},
        "attackWaves": {"total": 0, "blocked": 0},
    }


def test_flush_preserves_route_added_during_copy(thread_cache):
    for path in ("/first", "/second"):
        thread_cache.routes.increment_route({"method": "GET", "route": path})

    class RouteWithNewRequestOnCopy(UserDict):
        def keys(self):
            thread_cache.routes.increment_route({"method": "GET", "route": "/new"})
            return self.data.keys()

    thread_cache.routes.routes["GET:/first"] = RouteWithNewRequestOnCopy(
        thread_cache.routes.routes["GET:/first"]
    )
    outgoing = thread_cache.routes.get_routes_with_hits()
    with patch("aikido_zen.background_process.ipc.IPCClient.get"):
        thread_cache.flush()

    assert set(thread_cache.routes.get_routes_with_hits()) == {"GET:/new"}
    assert thread_cache.routes.routes["GET:/new"]["hits_delta_since_sync"] == 1
    for key, route in outgoing.items():
        assert route["hits_delta_since_sync"] == 1
        assert thread_cache.routes.routes[key]["hits_delta_since_sync"] == 0
        assert thread_cache.routes.routes[key]["hits"] == 1


def test_increment_total_hits(thread_cache):
    """Test that incrementing stats works correctly."""
    assert thread_cache.stats.get_record()["requests"]["total"] == 0
    thread_cache.stats.increment_total_hits()
    assert thread_cache.stats.get_record()["requests"]["total"] == 1
    thread_cache.stats.increment_total_hits()
    assert thread_cache.stats.get_record()["requests"]["total"] == 2


def test_flush_with_no_ipc(thread_cache: ThreadCache):
    """Test that flush does not proceed if there are no communications available."""
    with patch("aikido_zen.background_process.ipc.IPCClient.get", return_value=None):
        thread_cache.flush()
        assert isinstance(thread_cache.config.bypassed_ips, IPMatcher)
        assert thread_cache.get_endpoints() == []
        assert thread_cache.config.blocked_uids == set()
        assert thread_cache.stats.get_record()["requests"] == {
            "total": 0,
            "rateLimited": 0,
            "aborted": 0,
            "attacksDetected": {"total": 0, "blocked": 0},
            "attackWaves": {"total": 0, "blocked": 0},
        }


def test_invalid_config_preserves_the_previous_snapshot(thread_cache):
    current = thread_cache.config
    with pytest.raises(KeyError):
        thread_cache.apply_config({"revision": 2})
    assert thread_cache.config is current


def test_is_bypassed_ip_case_insensitivity(thread_cache: ThreadCache):
    """Test that IP check is case-insensitive."""
    thread_cache.config.bypassed_ips = IPMatcher(["192.168.1.1"])
    assert thread_cache.is_bypassed_ip("192.168.1.1") is True
    assert thread_cache.is_bypassed_ip("192.168.1.1".upper()) is True


def test_increment_stats_thread_safety(thread_cache):
    """Test that incrementing stats is thread-safe."""
    from threading import Thread

    def increment_in_thread():
        for _ in range(100):
            thread_cache.stats.increment_total_hits()

    threads = [Thread(target=increment_in_thread) for _ in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert (
        thread_cache.stats.get_record()["requests"]["total"] == 1000
    )  # 10 threads incrementing 100 times


def test_apply_config(thread_cache: ThreadCache):
    config = ServiceConfig(
        endpoints=[
            {
                "graphql": False,
                "method": "POST",
                "route": "/v2",
                "rate_limiting": {
                    "enabled": False,
                },
                "force_protection_off": False,
            }
        ],
        bypassed_ips=["192.168.1.1"],
        blocked_uids={"user123"},
        last_updated_at=-1,
        received_any_stats=True,
    )
    thread_cache.apply_config(config.to_dict())
    assert thread_cache.is_bypassed_ip("192.168.1.1")
    assert thread_cache.get_endpoints() == [
        {
            "graphql": False,
            "method": "POST",
            "route": "/v2",
            "rate_limiting": {
                "enabled": False,
            },
            "force_protection_off": False,
        }
    ]
    assert thread_cache.is_user_blocked("user123")


@patch("aikido_zen.background_process.ipc.IPCClient.get")
def test_flush_called_with_correct_args(mock_get_ipc, thread_cache: ThreadCache):
    mock_ipc = MagicMock()
    mock_get_ipc.return_value = mock_ipc

    # Setup initial state
    thread_cache.stats.increment_total_hits()
    thread_cache.stats.increment_total_hits()
    thread_cache.stats.operations.register_call("op1", "sql_op")
    thread_cache.stats.operations.register_call("op2", "sql_op")
    thread_cache.stats.on_detected_attack(blocked=True, operation="op1")
    thread_cache.stats.on_detected_attack(blocked=False, operation="op1")
    thread_cache.stats.on_detected_attack(blocked=False, operation="op2")
    thread_cache.routes.initialize_route({"method": "GET", "route": "/test"})
    thread_cache.routes.increment_route({"method": "GET", "route": "/test"})
    thread_cache.ai_stats.on_ai_call("openai", "gpt-4o", 6427, 200)
    thread_cache.ai_stats.on_ai_call("openai", "gpt-4o2", 424, 235)
    thread_cache.ai_stats.on_ai_call("openai", "gpt-4o2", 232, 932)
    thread_cache.ai_stats.on_ai_call("openai", "gpt-4o3", 8223, 173)

    # Flush the batch
    with test_utils.patch_time(time_ms=-1):
        PackagesStore.add_package("test-package-4", "4.3.0")
        PackagesStore.clear()
        PackagesStore.add_package("test-package-1", "4.3.0")
        thread_cache.flush()

    assert thread_cache.ai_stats.empty()
    assert PackagesStore.get_package("test-package-1") == {
        "cleared": True,
        "name": "test-package-1",
        "requiredAt": -1,
        "version": "4.3.0",
    }
    assert PackagesStore.export() == []

    mock_ipc.send_message.assert_called_once()
    (message,) = mock_ipc.send_message.call_args.args
    assert message.identifier == "SYNC_DATA"
    assert message.timeout_in_sec == 5
    assert message.request == {
        "current_routes": {
            "GET:/test": {
                "method": "GET",
                "path": "/test",
                "hits": 1,
                "hits_delta_since_sync": 1,
                "apispec": {},
            }
        },
        "stats": {
            "startedAt": -1,
            "endedAt": -1,
            "requests": {
                "total": 2,
                "rateLimited": 0,
                "aborted": 0,
                "attacksDetected": {"blocked": 1, "total": 3},
                "attackWaves": {"total": 0, "blocked": 0},
            },
            "operations": {
                "op1": {
                    "attacksDetected": {"blocked": 1, "total": 2},
                    "kind": "sql_op",
                    "total": 1,
                },
                "op2": {
                    "attacksDetected": {"blocked": 0, "total": 1},
                    "kind": "sql_op",
                    "total": 1,
                },
            },
            "userAgents": {"breakdown": {}},
            "ipAddresses": {"breakdown": {}},
        },
        "ai_stats": [
            {
                "provider": "openai",
                "model": "gpt-4o",
                "calls": 1,
                "tokens": {
                    "input": 6427,
                    "output": 200,
                    "total": 6627,
                    "cacheRead": 0,
                    "cacheWrite": 0,
                },
            },
            {
                "provider": "openai",
                "model": "gpt-4o2",
                "calls": 2,
                "tokens": {
                    "input": 656,
                    "output": 1167,
                    "total": 1823,
                    "cacheRead": 0,
                    "cacheWrite": 0,
                },
            },
            {
                "provider": "openai",
                "model": "gpt-4o3",
                "calls": 1,
                "tokens": {
                    "input": 8223,
                    "output": 173,
                    "total": 8396,
                    "cacheRead": 0,
                    "cacheWrite": 0,
                },
            },
        ],
        "middleware_installed": False,
        "hostnames": [],
        "users": [],
        "packages": [
            {
                "name": "test-package-1",
                "version": "4.3.0",
                "requiredAt": -1,
                "cleared": False,
            }
        ],
    }


@patch("aikido_zen.background_process.ipc.IPCClient.get")
def test_sync_data_for_users(mock_get_ipc, thread_cache: ThreadCache):
    mock_ipc = MagicMock()
    mock_get_ipc.return_value = mock_ipc
    test_utils.generate_and_set_context(ip="5.6.7.8")

    # Setup initial state
    thread_cache.stats.increment_total_hits()
    with patch("aikido_zen.thread.thread_cache.get_cache", return_value=thread_cache):
        with test_utils.patch_time(time_ms=1):
            set_user({"id": "123", "name": "test"})
            set_user({"id": "567", "name": "test"})

    with test_utils.patch_time(time_ms=-1):
        thread_cache.flush()

    mock_ipc.send_message.assert_called_once()
    (message,) = mock_ipc.send_message.call_args.args
    assert message.identifier == "SYNC_DATA"
    assert message.timeout_in_sec == 5
    assert message.request == {
        "current_routes": {},
        "stats": {
            "startedAt": -1,
            "endedAt": -1,
            "requests": {
                "total": 1,
                "rateLimited": 0,
                "aborted": 0,
                "attacksDetected": {"total": 0, "blocked": 0},
                "attackWaves": {"total": 0, "blocked": 0},
            },
            "operations": {},
            "userAgents": {"breakdown": {}},
            "ipAddresses": {"breakdown": {}},
        },
        "middleware_installed": False,
        "hostnames": [],
        "ai_stats": [],
        "packages": [],
        "users": [
            {
                "id": "123",
                "name": "test",
                "lastIpAddress": "5.6.7.8",
                "firstSeenAt": 1,
                "lastSeenAt": 1,
            },
            {
                "id": "567",
                "name": "test",
                "lastIpAddress": "5.6.7.8",
                "firstSeenAt": 1,
                "lastSeenAt": 1,
            },
        ],
    }


def test_empty_batch_skips_ipc_even_with_known_routes(sync):
    cache, _, ipc, _, _ = sync
    cache.routes.initialize_route({"method": "GET", "route": "/test"})
    cache.flush()
    ipc.send_message.assert_not_called()


def test_flush_batches_requests_and_skips_the_next_idle_interval(sync):
    cache, manager, ipc, _, _ = sync
    for _ in range(20):
        cache.stats.increment_total_hits()
        post_response(200)
    ipc.send_message.assert_not_called()
    cache.flush()
    cache.flush()
    ipc.send_message.assert_called_once()
    assert manager.statistics.total_hits == 20
    assert sum(route["hits"] for route in manager.routes) == 20


def test_flush_sends_rate_limit_stats_without_a_route(sync):
    cache, manager, _, _, _ = sync
    cache.stats.on_rate_limit()
    cache.flush()
    assert manager.statistics.rate_limited_hits == 1


def test_flush_combines_firewall_list_matches_without_routes(sync):
    cache, manager, _, _, _ = sync
    for _ in range(2):
        cache.stats.on_ip_address_matches(["vpn", "vpn"])
        cache.stats.on_user_agent_matches(["crawler"])
        cache.flush()
    cache.flush()
    assert manager.statistics.ip_addresses_breakdown == {"vpn": 4}
    assert manager.statistics.user_agents_breakdown == {"crawler": 2}


def test_sync_includes_updates_to_routes_already_in_payload(sync):
    cache, manager, _, _, context = sync
    post_response(200)
    get_routes = cache.routes.get_routes_with_hits

    def request_after_collection():
        routes = get_routes()
        context.body = {"during": "collection"}
        post_response(200)
        return routes

    with patch.object(
        cache.routes, "get_routes_with_hits", side_effect=request_after_collection
    ):
        cache.flush()

    metadata = {"method": "POST", "route": "/test"}
    reported = manager.routes.get(metadata)
    assert reported["hits"] == 2
    assert set(reported["apispec"]["body"]["schema"]["properties"]) == {
        "name",
        "during",
    }
    assert cache.routes.get_routes_with_hits() == {}

    cache.flush()
    assert manager.routes.get(metadata)["hits"] == 2


@pytest.mark.parametrize("concurrent_path", ["/idle", "/new"])
def test_sync_preserves_requests_for_routes_not_in_payload(sync, concurrent_path):
    cache, manager, _, _, context = sync
    cache.routes.initialize_route({"method": "POST", "route": "/idle"})
    post_response(200)
    get_routes = cache.routes.get_routes_with_hits

    def request_after_collection():
        routes = get_routes()
        context.route, context.body = concurrent_path, {"during": "collection"}
        post_response(200)
        return routes

    with patch.object(
        cache.routes, "get_routes_with_hits", side_effect=request_after_collection
    ):
        cache.flush()

    metadata = {"method": "POST", "route": concurrent_path}
    pending = cache.routes.get(metadata)
    assert pending["hits_delta_since_sync"] == 1
    assert "during" in pending["apispec"]["body"]["schema"]["properties"]
    assert manager.routes.get(metadata) is None
    original = manager.routes.get({"method": "POST", "route": "/test"})
    assert original["hits"] == 1
    assert "name" in original["apispec"]["body"]["schema"]["properties"]

    cache.flush()
    cache.flush()
    reported = manager.routes.get(metadata)
    assert reported["hits"] == 1
    assert "during" in reported["apispec"]["body"]["schema"]["properties"]
    assert sum(route["hits"] for route in manager.routes) == 2
    assert cache.routes.get_routes_with_hits() == {}


@pytest.mark.parametrize("config_loaded", [False, True])
@pytest.mark.parametrize("first_sync_fails", [False, True])
@pytest.mark.parametrize("concurrent_path", [None, "/test", "/new"])
def test_sync_counts_each_request_once(
    sync, config_loaded, first_sync_fails, concurrent_path
):
    cache, manager, ipc, _, context = sync
    manager.conf.last_updated_at = 1 if config_loaded else -1
    deliver = ipc.send_message.side_effect
    cache.stats.increment_total_hits()
    post_response(200)

    def first_sync(message):
        response = {"success": False} if first_sync_fails else deliver(message)
        if concurrent_path:
            context.route, context.body = concurrent_path, {"during": "sync"}
            cache.stats.increment_total_hits()
            post_response(200)
        return response

    ipc.send_message.side_effect = first_sync
    cache.flush()
    ipc.send_message.side_effect = deliver
    cache.flush()
    cache.flush()

    expected = int(not first_sync_fails) + int(concurrent_path is not None)
    assert sum(route["hits"] for route in manager.routes) == expected
    assert manager.statistics.get_record()["requests"]["total"] == expected
    assert cache.routes.get_routes_with_hits() == {}
    if concurrent_path:
        route = manager.routes.get({"method": "POST", "route": concurrent_path})
        assert "during" in route["apispec"]["body"]["schema"]["properties"]


def test_sync_merges_optional_fields_without_reusing_previous_heartbeat_schema(sync):
    cache, manager, _, _, context = sync
    for optional_property in ("first", "second"):
        for body in (
            {"always": "value", optional_property: "value"},
            {"always": "value"},
        ):
            context.body = body
            post_response(200)
            cache.flush()

        manager.send_heartbeat()
        report = manager.report_api_event.call_args.args[0]
        assert len(report["routes"]) == 1
        assert report["routes"][0]["hits"] == 2
        assert report["routes"][0]["apispec"]["body"]["schema"]["properties"] == {
            "always": {"type": "string"},
            optional_property: {"type": "string", "optional": True},
        }


def test_overlapping_syncs_do_not_replay_hits(sync):
    cache, manager, ipc, _, _ = sync
    deliver = ipc.send_message.side_effect
    post_response(200)

    def first_sync(message):
        ipc.send_message.side_effect = deliver
        post_response(200)
        cache.flush()
        return deliver(message)

    ipc.send_message.side_effect = first_sync
    cache.flush()
    assert manager.routes.get({"method": "POST", "route": "/test"})["hits"] == 2
    assert cache.routes.get_routes_with_hits() == {}


def test_telemetry_does_not_change_config(sync):
    cache, manager, ipc, _, _ = sync
    manager.update_service_config({"success": True, "configUpdatedAt": 1})
    cache.stats.increment_total_hits()
    cache.flush()
    assert manager.statistics.get_record()["requests"]["total"] == 1
    assert "config_revision" not in ipc.send_message.call_args.args[0].request
    assert cache.config.revision == -1


@pytest.mark.parametrize("config_loaded", [False, True])
@pytest.mark.parametrize("report_succeeds", [False, True])
def test_sampling_limit_resets_after_fresh_config(sync, config_loaded, report_succeeds):
    cache, manager, _, generate_schema, _ = sync
    manager.report_api_event.return_value = {
        "success": report_succeeds,
        "configUpdatedAt": 1,
    }
    for _ in range(21):
        post_response(200)
    if config_loaded:
        cache.apply_config(manager.conf.to_dict())
    for _ in range(20):
        post_response(200)
        cache.flush()
    expected_samples = 40 if config_loaded else 20
    assert generate_schema.call_count == expected_samples

    for heartbeat_at in (31_000, 131_000):
        with test_utils.patch_time(time_ms=heartbeat_at):
            manager.send_heartbeat()
        post_response(200)
        assert generate_schema.call_count == expected_samples
        if report_succeeds:
            cache.apply_config(manager.conf.to_dict())
        for _ in range(21):
            post_response(200)
        expected_samples += 20 if report_succeeds else 0
        assert generate_schema.call_count == expected_samples
        cache.flush()


@pytest.mark.parametrize("concurrent_path", ["/test", "/new"])
@pytest.mark.parametrize("requests_during_sync", [1, 25])
def test_sampling_reset_preserves_requests_collected_during_sync(
    sync, concurrent_path, requests_during_sync
):
    cache, manager, ipc, generate_schema, context = sync
    manager.report_api_event.return_value = {"success": True, "configUpdatedAt": 1}
    for _ in range(3):
        post_response(200)
    cache.flush()
    cache.apply_config(manager.conf.to_dict())
    with test_utils.patch_time(time_ms=31_000):
        manager.send_heartbeat()
    deliver = ipc.send_message.side_effect

    def request_during_sync(message):
        response = deliver(message)
        context.route, context.body = concurrent_path, {"during": "sync"}
        for _ in range(requests_during_sync):
            post_response(200)
        cache.apply_config(manager.conf.to_dict())
        return response

    ipc.send_message.side_effect = request_during_sync
    cache.stats.increment_total_hits()
    cache.flush()
    metadata = {"method": "POST", "route": concurrent_path}
    pending = cache.routes.get(metadata)
    assert pending["hits"] == 0
    assert pending["hits_delta_since_sync"] == requests_during_sync
    assert pending["apispec"]["body"]["schema"]["properties"] == {
        "during": {"type": "string"}
    }
    ipc.send_message.side_effect = deliver
    cache.flush()
    reported = manager.routes.get(metadata)
    assert reported["hits"] == requests_during_sync
    assert reported["apispec"] == pending["apispec"]
    for _ in range(20):
        post_response(200)
    assert generate_schema.call_count == 3 + min(requests_during_sync, 20) + 20


@patch("aikido_zen.background_process.ipc.IPCClient.get")
def test_flush_preserves_increments_during_send(mock_get_ipc, thread_cache):
    send = mock_get_ipc.return_value.send_message

    thread_cache.stats.increment_total_hits()
    thread_cache.stats.increment_total_hits()

    send.side_effect = lambda message: thread_cache.stats.increment_total_hits()
    thread_cache.flush()

    assert send.call_args.args[0].request["stats"]["requests"]["total"] == 2
    assert thread_cache.stats.get_record()["requests"]["total"] == 1


@patch("aikido_zen.background_process.ipc.IPCClient.get")
def test_flush_drops_failed_batch_and_preserves_new_increments(
    mock_get_ipc, thread_cache: ThreadCache
):
    mock_ipc = MagicMock()
    mock_get_ipc.return_value = mock_ipc

    thread_cache.stats.increment_total_hits()
    thread_cache.stats.increment_total_hits()
    thread_cache.stats.on_detected_attack_wave(blocked=True)
    thread_cache.ai_stats.on_ai_call("openai", "gpt-4o", 100, 50)
    thread_cache.middleware_installed = True

    def fail_after_concurrent_increment(*args, **kwargs):
        thread_cache.stats.increment_total_hits()
        thread_cache.stats.on_detected_attack_wave(blocked=False)
        return {"success": False}

    mock_ipc.send_message.side_effect = fail_after_concurrent_increment

    thread_cache.flush()

    assert thread_cache.stats.get_record()["requests"]["total"] == 1
    assert thread_cache.stats.get_record()["requests"]["attackWaves"] == {
        "total": 1,
        "blocked": 0,
    }
    assert thread_cache.middleware_installed is False
    assert thread_cache.ai_stats.get_stats() == []


def test_flush_sends_packages_without_requests(sync):
    cache, _, ipc, _, _ = sync
    PackagesStore.add_package("background-package", "1.0")
    cache.flush()
    batch = ipc.send_message.call_args.args[0].request
    assert batch["packages"][0]["name"] == "background-package"
    assert batch["stats"]["requests"]["total"] == 0
