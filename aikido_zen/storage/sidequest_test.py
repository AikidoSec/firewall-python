import threading

import pytest

from aikido_zen.thread.thread_cache import ThreadCache
from .sidequest import Sidequest


def config(**overrides):
    return {
        "updatedAt": 1000,
        "enabled": True,
        "sidequestIPs": ["1.2.3.4", "2001:db8::1"],
        **overrides,
    }


def sidequest_and_worker():
    worker = ThreadCache()
    return Sidequest(worker.apply_sidequest), worker


def test_config_applies_its_ips():
    sidequest, worker = sidequest_and_worker()
    sidequest.apply_config(config())
    assert worker.sidequest.has("1.2.3.4")
    assert not worker.sidequest.has("5.6.7.8")


@pytest.mark.parametrize(
    "ip",
    ["1.2.3.4", "::ffff:1.2.3.4", "::FFFF:1.2.3.4", "2001:DB8::1", "2001:db8:0::1"],
)
def test_ips_match_in_any_notation(ip):
    sidequest, worker = sidequest_and_worker()
    sidequest.apply_config(config())
    assert worker.sidequest.has(ip)


def test_config_with_a_boolean_timestamp_is_ignored():
    sidequest, worker = sidequest_and_worker()
    sidequest.apply_config(config(updatedAt=True))
    assert not worker.sidequest.has("1.2.3.4")


def test_no_sidequest_ips_before_the_first_config():
    assert not ThreadCache().sidequest.has("1.2.3.4")


def test_disabled_config_removes_the_sidequest_ips():
    sidequest, worker = sidequest_and_worker()
    sidequest.apply_config(config())
    sidequest.apply_config(config(updatedAt=2000, enabled=False))
    assert not worker.sidequest.has("1.2.3.4")


@pytest.mark.parametrize(
    "overrides",
    [
        {"updatedAt": 0},
        {"enabled": "yes"},
        {"sidequestIPs": ["1.2.3.4", "not-an-ip"]},
        {"sidequestIPs": ["1.2.3.4/32"]},
        {"sidequestIPs": ["1.2.3"]},
        {"sidequestIPs": "1.2.3.4"},
    ],
)
def test_invalid_config_keeps_the_last_valid_one(overrides):
    sidequest, worker = sidequest_and_worker()
    sidequest.apply_config(config())
    sidequest.apply_config({**config(updatedAt=2000, enabled=False), **overrides})
    assert worker.sidequest.has("1.2.3.4")


def test_older_config_is_ignored():
    sidequest, worker = sidequest_and_worker()
    sidequest.apply_config(config(updatedAt=2000))
    sidequest.apply_config(config(updatedAt=2000, enabled=False))
    sidequest.apply_config(config(updatedAt=1500, enabled=False))
    assert worker.sidequest.has("1.2.3.4")


def test_ip_changes_add_and_remove_ips():
    sidequest, worker = sidequest_and_worker()
    sidequest.apply_config(config())
    sidequest.apply_ip_changes(
        {"added": ["5.6.7.8"], "removed": ["1.2.3.4"], "updatedAt": 2000}
    )
    assert worker.sidequest.has("5.6.7.8")
    assert not worker.sidequest.has("1.2.3.4")

    sidequest.apply_config(config(updatedAt=1500))
    assert worker.sidequest.has("5.6.7.8")
    assert not worker.sidequest.has("1.2.3.4")


@pytest.mark.parametrize(
    "change",
    [
        {"added": ["5.6.7.8"], "removed": [], "updatedAt": 1000},
        {"added": ["5.6.7.8"], "removed": ["5.6.7.8"], "updatedAt": 2000},
        {"added": ["not-an-ip"], "removed": [], "updatedAt": 2000},
        {"added": ["5.6.7.8"], "updatedAt": 2000},
        {"added": ["5.6.7.8"], "removed": []},
    ],
)
def test_invalid_or_older_ip_changes_are_ignored(change):
    sidequest, worker = sidequest_and_worker()
    sidequest.apply_config(config())
    sidequest.apply_ip_changes(change)
    assert not worker.sidequest.has("5.6.7.8")


def test_ip_changes_before_the_first_config_are_ignored_and_ask_for_a_fetch():
    sidequest, worker = sidequest_and_worker()
    sidequest.apply_ip_changes({"added": ["5.6.7.8"], "removed": [], "updatedAt": 1})
    assert sidequest.refresh.is_set()
    sidequest.apply_config(config())
    assert not worker.sidequest.has("5.6.7.8")


def test_updates_from_the_poll_and_the_stream_apply_one_at_a_time():
    sidequest, worker = sidequest_and_worker()
    sidequest.apply_config(config())
    change = {"added": ["5.6.7.8"], "removed": [], "updatedAt": 2000}
    thread = threading.Thread(target=sidequest.apply_ip_changes, args=(change,))
    with sidequest.lock:
        thread.start()
        thread.join(0.1)
        assert not worker.sidequest.has("5.6.7.8")
    thread.join(1)
    assert worker.sidequest.has("5.6.7.8")
