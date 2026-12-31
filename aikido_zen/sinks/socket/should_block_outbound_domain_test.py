import pytest
from aikido_zen.context import current_context
from aikido_zen.sinks.socket.should_block_outbound_domain import (
    should_block_outbound_domain,
)
from aikido_zen.test_utils import generate_and_set_context
from aikido_zen.thread.thread_cache import get_cache


@pytest.fixture(autouse=True)
def reset_cache():
    yield
    get_cache().reset()
    current_context.set(None)


@pytest.mark.parametrize(
    ("rule", "hostname"),
    [
        ("evil.com", "Evil.com"),
        ("evil.com", "evil.com."),
        ("evil.com", "EVIL.COM."),
        ("bücher.example", "XN--BCHER-KVA.example"),
        ("api.münchen.de", "api.xn--mnchen-3ya.de"),
        ("straße.de", "xn--strae-oqa.de"),
    ],
)
def test_blocks_other_spellings_of_domain(rule, hostname):
    get_cache().config.update_outbound_domains([{"hostname": rule, "mode": "block"}])

    assert should_block_outbound_domain(hostname, 443)


def test_rule_for_exact_spelling_wins():
    config = get_cache().config
    config.set_block_new_outgoing_requests(True)
    config.update_outbound_domains(
        [
            {"hostname": "api.com", "mode": "block"},
            {"hostname": "Api.com.", "mode": "allow"},
        ]
    )

    assert not should_block_outbound_domain("Api.com.", 443)
    assert should_block_outbound_domain("api.com", 443)


@pytest.mark.parametrize(
    ("mode", "punycode_mode", "blocked"),
    [("allow", "block", False), ("block", "allow", True)],
)
def test_rule_with_special_letters_wins_over_punycode(mode, punycode_mode, blocked):
    config = get_cache().config
    config.set_block_new_outgoing_requests(True)
    config.update_outbound_domains(
        [
            {"hostname": "api.münchen.de", "mode": mode},
            {"hostname": "api.xn--mnchen-3ya.de", "mode": punycode_mode},
        ]
    )

    assert should_block_outbound_domain("api.xn--mnchen-3ya.de", 443) is blocked


def test_reports_one_hostname_for_all_spellings():
    for hostname in ["api.com", "Api.com", "api.com."]:
        should_block_outbound_domain(hostname, 443)

    assert get_cache().hostnames.as_array() == [
        {"hostname": "api.com", "port": 443, "hits": 3}
    ]


def test_bypassed_ip_can_connect_to_any_domain():
    config = get_cache().config
    config.set_block_new_outgoing_requests(True)
    config.set_bypassed_ips(["1.2.3.4"])

    generate_and_set_context(ip="5.6.7.8")
    assert should_block_outbound_domain("new.com", 443)

    generate_and_set_context(ip="1.2.3.4")
    assert not should_block_outbound_domain("new.com", 443)
    assert get_cache().hostnames.as_array() == [
        {"hostname": "new.com", "port": 443, "hits": 2}
    ]


def test_route_with_protection_off_can_connect_to_blocked_domain():
    get_cache().config.set_block_new_outgoing_requests(True)
    context = generate_and_set_context()
    assert should_block_outbound_domain("new.com", 443)

    context.protection_forced_off = True
    assert not should_block_outbound_domain("new.com", 443)
