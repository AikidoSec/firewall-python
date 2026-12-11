import socket
import pytest
from .get_ip_from_request import (
    get_ip_from_request,
    is_ip,
    get_client_ip_from_header,
)
from .headers import Headers


@pytest.fixture(autouse=True)
def reset_environment_variables(monkeypatch):
    monkeypatch.delenv("AIKIDO_TRUST_PROXY", raising=False)
    monkeypatch.delenv("AIKIDO_CLIENT_IP_HEADER", raising=False)


def test_no_headers_and_no_remote_address(monkeypatch):
    # Test case 1: No headers and no remote address
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "false")
    assert get_ip_from_request(None, Headers())[0] is None
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "true")
    assert get_ip_from_request(None, Headers())[0] is None


def test_no_headers_and_remote_address(monkeypatch):
    # Test case 2: No headers and valid remote address
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "false")
    assert get_ip_from_request("1.2.3.4", Headers())[0] == "1.2.3.4"
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "true")
    assert get_ip_from_request("1.2.3.4", Headers())[0] == "1.2.3.4"


def test_x_forwarded_for_without_trust_proxy(monkeypatch):
    # Test case 3: x-forwarded-for without trust proxy
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "0")
    headers = Headers()
    headers.store_header("x-forwarded-for", "9.9.9.9")
    assert get_ip_from_request("1.2.3.4", headers)[0] == "1.2.3.4"


def test_x_forwarded_for_without_trust_proxy_ipv6(monkeypatch):
    # Test case 3: x-forwarded-for without trust proxy
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "false")
    headers = Headers()
    headers.store_header("x-forwarded-for", "a3ad:8f95:d2a8:454b:cf19:be6e:73c6:f880")
    assert (
        get_ip_from_request("df89:84af:85e0:c55f:960c:341a:2cc6:734d", headers)[0]
        == "df89:84af:85e0:c55f:960c:341a:2cc6:734d"
    )


def test_x_forwarded_for_with_trust_proxy_invalid_ip():
    # Test case 4: x-forwarded-for with trust proxy and invalid IP
    headers = Headers()
    headers.store_header("x-forwarded-for", "invalid")
    assert get_ip_from_request("1.2.3.4", headers)[0] == "1.2.3.4"


def test_x_forwarded_for_with_trust_proxy_ip_with_port():
    # Test case 5: x-forwarded-for with trust proxy and IP contains port
    headers = Headers()
    headers.store_header("x-forwarded-for", "9.9.9.9:8080")
    assert get_ip_from_request("1.2.3.4", headers)[0] == "9.9.9.9"


def test_x_forwarded_for_with_trust_proxy_and_trailing_comma():
    # Test case 6: x-forwarded-for with trailing comma
    headers = Headers()
    headers.store_header("x-forwarded-for", "9.9.9.9,")
    assert get_ip_from_request("1.2.3.4", headers)[0] == "9.9.9.9"


def test_x_forwarded_for_with_trust_proxy_and_leading_comma():
    # Test case 6: x-forwarded-for with trailing comma
    headers = Headers()
    headers.store_header("x-forwarded-for", ",9.9.9.9,,")
    assert get_ip_from_request("1.2.3.4", headers)[0] == "9.9.9.9"


def test_x_forwarded_for_with_trust_proxy_public_ip():
    # Test case 9: x-forwarded-for with trust proxy and public IP
    headers = Headers()
    headers.store_header("x-forwarded-for", "9.9.9.9")
    assert get_ip_from_request("1.2.3.4", headers)[0] == "9.9.9.9"


def test_x_forwarded_for_with_trust_proxy_multiple_ips():
    # Test case 10: x-forwarded-for with trust proxy and multiple IPs
    headers = Headers()
    headers.store_header("x-forwarded-for", "9.9.9.9, 8.8.8.8, 7.7.7.7")
    assert get_ip_from_request("1.2.3.4", headers)[0] == "7.7.7.7"


def test_x_forwarded_for_with_trust_proxy_multiple_ips_ipv6():
    # Test case 10: x-forwarded-for with trust proxy and multiple IPs
    headers = Headers()
    headers.store_header(
        "x-forwarded-for",
        "a3ad:8f95:d2a8:454b:cf19:be6e:73c6:f880, 3b07:2fba:0270:2149:5fc1:2049:5f04:2131, 791d:967e:428a:90b9:8f6f:4fcc:5d88:015d",
    )
    assert (
        get_ip_from_request("df89:84af:85e0:c55f:960c:341a:2cc6:734d", headers)[0]
        == "791d:967e:428a:90b9:8f6f:4fcc:5d88:015d"
    )


def test_x_forwarded_for_with_only_private_ips():
    headers = Headers()
    headers.store_header("x-forwarded-for", "10.0.0.1, 192.168.1.1")
    assert get_ip_from_request("1.2.3.4", headers)[0] == "1.2.3.4"


def test_get_ip_from_different_header(monkeypatch):
    # Test case 1: No client IP header set, should return remote address
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "0")
    headers = Headers()
    headers.store_header("x-forwarded-for", "127.0.0.1, 192.168.0.1")
    assert get_ip_from_request("1.2.3.4", headers)[0] == "1.2.3.4"

    # Test case 2: Client IP header set to "connecting-ip", should return that IP
    monkeypatch.setenv("AIKIDO_CLIENT_IP_HEADER", "connecting-ip")
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "true")
    headers = Headers()
    headers.store_header("x-forwarded-for", "127.0.0.1, 192.168.0.1")
    headers.store_header("connecting-ip", "9.9.9.9")
    assert get_ip_from_request("1.2.3.4", headers)[0] == "9.9.9.9"

    # Test case 3: No client IP header set, should return remote address
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "0")
    headers = Headers()
    headers.store_header("x-forwarded-for", "127.0.0.1, 192.168.0.1")
    assert get_ip_from_request("1.2.3.4", headers)[0] == "1.2.3.4"

    # Test case 4: Client IP header set to "connecting-IP" (case insensitive), should return that IP
    monkeypatch.setenv("AIKIDO_CLIENT_IP_HEADER", "connecting-IP")
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "true")
    headers = Headers()
    headers.store_header("x-forwarded-for", "127.0.0.1, 192.168.0.1")
    headers.store_header("connecting-ip", "9.9.9.9")
    assert get_ip_from_request("1.2.3.4", headers)[0] == "9.9.9.9"

    # Test case 5: Client IP header is empty, should return x-forwarded-for address
    monkeypatch.setenv("AIKIDO_CLIENT_IP_HEADER", "")
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "true")
    headers = Headers()
    headers.store_header("x-forwarded-for", "5.6.7.8, 192.168.0.1")
    headers.store_header("connecting-ip", "9.9.9.9")
    assert get_ip_from_request("1.2.3.4", headers)[0] == "5.6.7.8"

    # Test case 6: Valid client ip header, but trust proxy 0
    monkeypatch.setenv("AIKIDO_CLIENT_IP_HEADER", "connecting-ip")
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "0")
    headers = Headers()
    headers.store_header("x-forwarded-for", "127.0.0.1, 192.168.0.1")
    headers.store_header("connecting-ip", "9.9.9.9")
    assert get_ip_from_request("1.2.3.4", headers)[0] == "1.2.3.4"


#  Test `is_ip` function :
def test_valid_ipv4():
    assert is_ip("192.168.1.1")  # Valid IPv4
    assert is_ip("255.255.255.255")  # Valid IPv4
    assert is_ip("0.0.0.0")  # Valid IPv4


def test_invalid_ipv4():
    assert not is_ip("256.256.256.256")  # Invalid IPv4
    assert not is_ip("192.168.1")  # Invalid IPv4
    assert not is_ip("abc.def.ghi.jkl")  # Invalid IPv4


def test_valid_ipv6():
    assert is_ip("::1")  # Valid IPv6 (loopback)
    assert is_ip("2001:0db8:85a3:0000:0000:8a2e:0370:7334")  # Valid IPv6


def test_invalid_ipv6():
    assert not is_ip("2001:db8:85a3::8a2e:370:7334:12345")  # Invalid IPv6
    assert not is_ip("::g")  # Invalid IPv6


def test_invalid_types_and_null_bytes():
    assert not is_ip(None)
    assert not is_ip(b"1.2.3.4")
    assert not is_ip("1.2.3.4\x00")


def test_ipv6_is_parsed_once(monkeypatch):
    families = []
    inet_pton = socket.inet_pton

    def counting_inet_pton(family, ip):
        families.append(family)
        return inet_pton(family, ip)

    monkeypatch.setattr(socket, "inet_pton", counting_inet_pton)
    assert is_ip("2001:db8::1")
    assert families == [socket.AF_INET6]


#  Test `get_client_ip_from_header` function :
@pytest.mark.parametrize(
    "header, expected",
    [
        ("6.6.6.6, 8.8.8.8", "8.8.8.8"),
        ("6.6.6.6, 8.8.8.8, 10.0.0.2, 192.168.1.1", "8.8.8.8"),
        ("2606:4700:4700::1111, ::1", "2606:4700:4700::1111"),
        ("8.8.8.8:8080, [::1]:443", "8.8.8.8"),
        ("8.8.8.8, 256.256.256.256, abc.def.ghi.jkl", "8.8.8.8"),
        ("10.0.0.1, 192.168.1.1", None),
        ("abc.def.ghi.jkl, 256.256.256.256", None),
        ("", None),
    ],
)
def test_get_client_ip_from_header(header, expected):
    assert get_client_ip_from_header(header) == expected


@pytest.mark.parametrize(
    "setting, expected",
    [
        (" YES ", "9.9.9.9"),
        (" ", "9.9.9.9"),
        ("no", "1.2.3.4"),
        ("off", "1.2.3.4"),
        ("unknown", "1.2.3.4"),
        ("1", "9.9.9.9"),
        ("00", "1.2.3.4"),
        pytest.param("1" * 4301, "1.2.3.4", id="4301 digits"),
        ("1.2.3.0/24", "9.9.9.9"),
    ],
)
def test_trust_proxy_values(monkeypatch, setting, expected):
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", setting)
    headers = Headers()
    headers.store_header("x-forwarded-for", "9.9.9.9")
    assert get_ip_from_request("1.2.3.4", headers)[0] == expected


@pytest.mark.parametrize(
    "hops, expected",
    [("1", "10.0.0.2"), ("2", "203.0.113.7"), ("3", "6.6.6.6"), ("4", "1.2.3.4")],
)
def test_hop_count_uses_the_nth_ip_from_the_right(monkeypatch, hops, expected):
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", hops)
    headers = Headers()
    headers.store_header("x-forwarded-for", "6.6.6.6, 203.0.113.7, 10.0.0.2")
    assert get_ip_from_request("1.2.3.4", headers)[0] == expected


@pytest.mark.parametrize(
    "header, expected",
    [
        ("203.0.113.7:8080, 10.0.0.2", "203.0.113.7"),
        ("192.0.2.7:http, 10.0.0.2", "192.0.2.7"),
        ("[2001:db8::1]:443, 10.0.0.2", "2001:db8::1"),
        ("[2001:db8::1], 10.0.0.2", "2001:db8::1"),
        ("fe80::1%eth0, 10.0.0.2", "fe80::1"),
        ("[fe80::2%wlan0]:443, 10.0.0.2", "fe80::2"),
        ("fe80::1%, 10.0.0.2", "1.2.3.4"),
        ("192.0.2.7%eth0, 10.0.0.2", "1.2.3.4"),
        ("2001:db8::1, 10.0.0.2", "2001:db8::1"),
        ("not-an-ip, 10.0.0.2", "1.2.3.4"),
        ("[2001:db8::7]extra, 10.0.0.2", "1.2.3.4"),
    ],
)
def test_hop_count_entry_formats(monkeypatch, header, expected):
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "2")
    headers = Headers()
    headers.store_header("x-forwarded-for", header)
    assert get_ip_from_request("1.2.3.4", headers)[0] == expected


@pytest.mark.parametrize(
    "setting, connection, header, expected",
    [
        ("104.16.0.0/13", "104.16.0.5", "8.8.8.8", ("8.8.8.8", True)),
        (
            "104.16.0.0/13",
            "104.16.0.5",
            "6.6.6.6, 8.8.8.8, 104.16.1.1",
            ("8.8.8.8", True),
        ),
        ("104.16.0.0/13", "104.16.0.5", "104.16.1.1", ("104.16.0.5", True)),
        ("104.16.0.0/13", "9.9.9.9", "8.8.8.8", ("9.9.9.9", False)),
        ("104.16.0.5, 2606:4700::/32", "2606:4700::1", "8.8.8.8", ("8.8.8.8", True)),
        ("not.a.range, 104.16.0.0/13", "104.16.0.5", "8.8.8.8", ("8.8.8.8", True)),
        ("not.a.range", "104.16.0.5", "8.8.8.8", ("104.16.0.5", False)),
    ],
)
def test_proxy_ranges(monkeypatch, setting, connection, header, expected):
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", setting)
    headers = Headers()
    headers.store_header("x-forwarded-for", header)
    assert get_ip_from_request(connection, headers) == expected


def test_invalid_proxy_ranges_log_a_warning(monkeypatch, caplog):
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "10.0.0.0/8, ")
    get_ip_from_request("10.0.0.5", Headers())
    assert "invalid proxy ranges" not in caplog.text
    monkeypatch.setenv("AIKIDO_TRUST_PROXY", "10.0.0.0/8, not.a.range")
    get_ip_from_request("10.0.0.5", Headers())
    assert "Ignoring invalid proxy ranges in AIKIDO_TRUST_PROXY." in caplog.text
