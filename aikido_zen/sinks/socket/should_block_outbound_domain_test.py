import pytest
from aikido_zen.sinks.socket.should_block_outbound_domain import (
    should_block_outbound_domain,
)
from aikido_zen.thread.thread_cache import get_cache


@pytest.fixture(autouse=True)
def reset_cache():
    yield
    get_cache().reset()


@pytest.mark.parametrize(
    ("rule", "hostname"),
    [
        ("evil.com", "Evil.com"),
        ("evil.com", "evil.com."),
        ("evil.com", "EVIL.COM."),
        ("bücher.example", "XN--BCHER-KVA.example"),
        ("api.münchen.de", "api.xn--mnchen-3ya.de"),
        ("api.xn--mnchen-3ya.de", "API.xn--mnchen-3ya.de"),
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


def test_reports_one_hostname_for_all_spellings():
    for hostname in ["api.com", "Api.com", "api.com."]:
        should_block_outbound_domain(hostname, 443)

    assert get_cache().hostnames.as_array() == [
        {"hostname": "api.com", "port": 443, "hits": 3}
    ]


def test_reports_punycode_in_subdomain_unchanged():
    should_block_outbound_domain("api.xn--mnchen-3ya.de", 443)

    assert get_cache().hostnames.as_array() == [
        {"hostname": "api.xn--mnchen-3ya.de", "port": 443, "hits": 1}
    ]


@pytest.mark.parametrize("hostname", ["api.xn--999999999.com", None])
def test_does_not_fail_on_invalid_punycode_or_no_hostname(hostname):
    assert not should_block_outbound_domain(hostname, 443)
