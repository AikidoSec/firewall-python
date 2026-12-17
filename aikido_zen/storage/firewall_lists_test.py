import pytest

from .firewall_lists import FirewallLists
from .statistics import Statistics


def test_monitored_ip_matches_multiple_lists():
    lists = FirewallLists(
        {
            "monitoredIPAddresses": [
                {"key": "list1", "ips": ["1.2.3.0/24"]},
                {"key": "list2", "ips": ["1.2.3.4"]},
            ]
        }
    )
    stats = Statistics()
    assert not lists.get_ip_block_reason("1.2.3.4", stats)
    assert not lists.get_ip_block_reason("9.9.9.9", stats)
    assert stats.ip_addresses_breakdown == {"list1": 1, "list2": 1}


@pytest.mark.parametrize("ua", ["curl/8.0", "", None])
def test_unmatched_user_agent(ua):
    lists = FirewallLists({"monitoredUserAgents": "ClaudeBot|GPTBot"})
    stats = Statistics()
    assert not lists.is_user_agent_blocked(ua, stats)
    assert stats.empty()


@pytest.mark.parametrize(
    "pattern, expected",
    [(None, {}), ("", {}), ("[abc", {}), ("ClaudeBot|GPTBot", {"claudebot": 1})],
)
def test_monitored_user_agent(pattern, expected):
    lists = FirewallLists(
        {
            "monitoredUserAgents": pattern,
            "userAgentDetails": [
                {"key": "broken", "pattern": "["},
                {"key": "claudebot", "pattern": "ClaudeBot"},
                {"key": "gptbot", "pattern": "GPTBot"},
            ],
        }
    )
    stats = Statistics()
    assert not lists.is_user_agent_blocked("claudebot/1.0", stats)
    assert stats.user_agents_breakdown == expected
