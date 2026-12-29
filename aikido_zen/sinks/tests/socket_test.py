"""
Test module for socket sink
"""

import asyncio
import socket
import pytest
import httpx
from unittest.mock import patch, MagicMock
import aikido_zen.sinks.socket  # Import to ensure patching
from aikido_zen.context import current_context
from aikido_zen.errors import AikidoSSRF
from aikido_zen.test_utils import generate_context
from aikido_zen.thread.thread_cache import get_cache
from aikido_zen.background_process.service_config import ServiceConfig


@pytest.fixture(autouse=True)
def run_around_tests():
    yield
    # Make sure to reset thread cache after every test
    get_cache().reset()
    current_context.set(None)


@pytest.mark.parametrize(
    ("host", "expected_hostname"),
    [
        pytest.param("localhost", "localhost", id="str"),
        pytest.param(b"localhost", "localhost", id="bytes"),
        pytest.param(
            b"xn--ssrf-rdirects-ghb.testssandbox.com",
            "ssrf-rédirects.testssandbox.com",
            id="idn-bytes",
        ),
    ],
)
def test_socket_getaddrinfo_no_blocking(host, expected_hostname):
    """Test that getaddrinfo works normally when no blocking is configured"""
    # Reset cache to ensure clean state
    get_cache().reset()

    # Test that allowed domain doesn't throw an error
    try:
        socket.getaddrinfo(host, 80)
    except Exception:
        pytest.fail("getaddrinfo should not throw an error for allowed domains")

    # Verify hostname was tracked
    hostnames = get_cache().hostnames.as_array()
    assert len(hostnames) == 1
    assert hostnames[0]["hostname"] == expected_hostname
    assert hostnames[0]["port"] == 80
    assert hostnames[0]["hits"] == 1


@pytest.mark.asyncio
async def test_httpx_async_client_tracks_hostname_as_string():
    async def handle_request(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(
            b"HTTP/1.1 204 No Content\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
        )
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(handle_request, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    get_cache().reset()

    try:
        async with httpx.AsyncClient(trust_env=False) as client:
            response = await client.get(f"http://localhost:{port}")
        assert response.status_code == 204
    finally:
        server.close()
        await server.wait_closed()

    assert get_cache().hostnames.as_array() == [
        {"hostname": "localhost", "port": port, "hits": 1}
    ]


def test_socket_getaddrinfo_block_specific_domain():
    """Test that getaddrinfo raises exception when specific domain is blocked"""
    # Reset cache and set up blocking for specific domain
    cache = get_cache()
    cache.reset()
    cache.config.update_outbound_domains(
        [
            {"hostname": "blocked.com", "mode": "block"},
            {"hostname": "allowed.com", "mode": "allow"},
        ]
    )

    # Test that blocked domain raises exception
    with pytest.raises(Exception) as exc_info:
        socket.getaddrinfo("blocked.com", 80)
    assert "Zen has blocked an outbound connection to blocked.com" in str(
        exc_info.value
    )

    # Test that allowed domain works normally
    socket.getaddrinfo("allowed.com", 80)

    # Verify hostnames were tracked
    hostnames = get_cache().hostnames.as_array()
    assert len(hostnames) == 2
    hostname_dict = {h["hostname"]: h for h in hostnames}
    assert "blocked.com" in hostname_dict
    assert "allowed.com" in hostname_dict
    assert hostname_dict["allowed.com"]["port"] == 80
    assert hostname_dict["allowed.com"]["hits"] == 1


@pytest.mark.parametrize("host", ["LocalHost", "localhost.", "LOCALHOST."])
def test_socket_getaddrinfo_blocks_other_spellings_of_domain(host):
    get_cache().config.update_outbound_domains(
        [{"hostname": "localhost", "mode": "block"}]
    )

    with pytest.raises(AikidoSSRF):
        socket.getaddrinfo(host, 80)


def test_socket_getaddrinfo_rule_for_exact_spelling_wins():
    config = get_cache().config
    config.set_block_new_outgoing_requests(True)
    config.update_outbound_domains(
        [
            {"hostname": "localhost", "mode": "block"},
            {"hostname": "LocalHost.", "mode": "allow"},
        ]
    )

    socket.getaddrinfo("LocalHost.", 80)
    with pytest.raises(AikidoSSRF):
        socket.getaddrinfo("localhost", 80)


def test_socket_getaddrinfo_reports_one_hostname_for_all_spellings():
    for host in ["localhost", "LocalHost", "localhost."]:
        socket.getaddrinfo(host, 80)

    assert get_cache().hostnames.as_array() == [
        {"hostname": "localhost", "port": 80, "hits": 3}
    ]


def test_socket_getaddrinfo_block_all_new_requests():
    """Test that getaddrinfo raises exception when block_new_outgoing_requests is True"""
    # Reset cache and enable blocking for all new requests
    cache = get_cache()
    cache.reset()
    cache.config.set_block_new_outgoing_requests(True)
    cache.config.update_outbound_domains([{"hostname": "allowed.com", "mode": "allow"}])

    # Test that unknown domain raises exception
    with pytest.raises(Exception) as exc_info:
        socket.getaddrinfo("unknown.com", 80)
    assert "Zen has blocked an outbound connection to unknown.com" in str(
        exc_info.value
    )

    # Test that explicitly allowed domain doesn't throw an error
    try:
        socket.getaddrinfo("allowed.com", 80)
    except Exception:
        pytest.fail(
            "getaddrinfo should not throw an error for explicitly allowed domains"
        )

    # Verify hostnames were tracked
    hostnames = get_cache().hostnames.as_array()
    assert len(hostnames) == 2
    hostname_dict = {h["hostname"]: h for h in hostnames}
    assert "unknown.com" in hostname_dict
    assert "allowed.com" in hostname_dict
    assert hostname_dict["allowed.com"]["port"] == 80
    assert hostname_dict["allowed.com"]["hits"] == 1


def test_socket_getaddrinfo_no_cache():
    """Test that getaddrinfo works normally when cache is not available"""
    # Mock get_cache to return None
    with patch("aikido_zen.thread.thread_cache.get_cache", return_value=None):
        # Test that allowed domain doesn't throw an error when cache is unavailable
        try:
            socket.getaddrinfo("localhost", 80)
        except Exception:
            pytest.fail(
                "getaddrinfo should not throw an error when cache is unavailable"
            )


def test_service_config_should_block_outgoing_request():
    """Test the should_block_outgoing_request method"""
    config = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )

    # Test with no blocking configured
    assert not config.should_block_outgoing_request("example.com")

    # Test with specific domain blocked
    config.update_outbound_domains([{"hostname": "blocked.com", "mode": "block"}])
    assert config.should_block_outgoing_request("blocked.com")
    assert not config.should_block_outgoing_request("allowed.com")

    # Test with block_new_outgoing_requests enabled
    config.set_block_new_outgoing_requests(True)
    assert config.should_block_outgoing_request("unknown.com")  # Unknown domain blocked
    assert config.should_block_outgoing_request("blocked.com")  # Still blocked

    # Test with explicitly allowed domain when block_new_outgoing_requests is True
    config.update_outbound_domains([{"hostname": "allowed.com", "mode": "allow"}])
    assert not config.should_block_outgoing_request("allowed.com")  # Explicitly allowed
    assert config.should_block_outgoing_request("unknown.com")  # Unknown still blocked


def test_service_config_update_domains():
    """Test the update_outbound_domains method"""
    config = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )

    # Test initial state
    assert config.outbound_domains == {}

    # Test updating domains
    config.update_outbound_domains(
        [
            {"hostname": "example.com", "mode": "block"},
            {"hostname": "allowed.com", "mode": "allow"},
        ]
    )
    assert config.outbound_domains == {"example.com": "block", "allowed.com": "allow"}

    # Test updating with empty list
    config.update_outbound_domains([])
    assert config.outbound_domains == {}


def test_service_config_set_block_new_outgoing_requests():
    """Test the set_block_new_outgoing_requests method"""
    config = ServiceConfig(
        endpoints=[],
        last_updated_at=0,
        blocked_uids=set(),
        bypassed_ips=[],
        received_any_stats=False,
    )

    # Test initial state
    assert not config.block_new_outgoing_requests

    # Test setting to True
    config.set_block_new_outgoing_requests(True)
    assert config.block_new_outgoing_requests

    # Test setting to False
    config.set_block_new_outgoing_requests(False)
    assert not config.block_new_outgoing_requests


def test_socket_getaddrinfo_ip_address_as_hostname():
    """Test that getaddrinfo works when hostname is an IP address"""
    # Reset cache to ensure clean state
    get_cache().reset()

    # Test that IP address as hostname doesn't throw an error
    try:
        socket.getaddrinfo("8.8.8.8", 53)  # Google DNS
    except Exception:
        pytest.fail(
            "getaddrinfo should not throw an error for IP addresses as hostnames"
        )

    # Verify IP address was tracked as hostname
    hostnames = get_cache().hostnames.as_array()
    assert len(hostnames) == 1
    assert hostnames[0]["hostname"] == "8.8.8.8"
    assert hostnames[0]["port"] == 53
    assert hostnames[0]["hits"] == 1


def test_punycode_normalization():
    # Reset cache and set up blocking
    cache = get_cache()
    cache.reset()
    cache.config.update_outbound_domains(
        [
            {"hostname": "ssrf-rédirects.testssandbox.com", "mode": "block"},
        ]
    )

    with pytest.raises(Exception) as exc_info:
        socket.getaddrinfo("xn--ssrf-rdirects-ghb.testssandbox.com", 80)
    assert (
        "Zen has blocked an outbound connection to ssrf-rédirects.testssandbox.com"
        in str(exc_info.value)
    )

    with pytest.raises(Exception) as exc_info:
        socket.getaddrinfo("ssrf-rédirects.testssandbox.com", 80)
    assert (
        "Zen has blocked an outbound connection to ssrf-rédirects.testssandbox.com"
        in str(exc_info.value)
    )
