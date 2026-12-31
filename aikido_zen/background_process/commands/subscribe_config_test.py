import json
from multiprocessing.connection import Pipe
from unittest.mock import Mock, patch

from ..cloud_connection_manager import CloudConnectionManager


def subscribe(manager):
    worker, agent = Pipe()
    manager.subscriptions.subscribe(agent)
    return worker


def receive(worker):
    assert worker.poll(2)
    return json.loads(worker.recv_bytes())


def test_workers_receive_current_settings_and_successful_updates():
    manager = CloudConnectionManager(False, None, "test-token", None)
    with subscribe(manager) as first, subscribe(manager) as second:
        assert receive(first) is None
        assert receive(second) is None
        manager.update_service_config({"success": False})
        assert not first.poll() and not second.poll()

        for revision in (1, 2):
            manager.update_service_config(
                {"success": True, "configUpdatedAt": revision}
            )
            assert receive(first) == receive(second) == manager.conf.to_dict()

    with subscribe(manager) as late:
        assert receive(late) == manager.conf.to_dict()


def test_workers_receive_lists_before_settings_and_only_when_changed():
    api = Mock()
    manager = CloudConnectionManager(False, api, "test-token", None)
    manager.update_service_config({"success": True})
    lists = {
        "success": True,
        "blockedIPAddresses": [{"ips": ["1.2.3.4"]}],
        "allowedIPAddresses": [],
        "blockedUserAgents": "BadBot",
    }
    api.fetch_firewall_lists.return_value = json.dumps(lists)
    manager.update_firewall_lists()
    with subscribe(manager) as worker:
        initial = receive(worker)
        assert initial == {"firewall_lists": lists}
        assert receive(worker) == manager.conf.to_dict()

        manager.update_firewall_lists()
        manager.update_service_config({"success": True})
        assert receive(worker) == manager.conf.to_dict()

        api.fetch_firewall_lists.return_value = json.dumps({"success": False})
        manager.update_firewall_lists()
        with subscribe(manager) as late:
            assert receive(late) == initial
            assert receive(late) == manager.conf.to_dict()

        api.fetch_firewall_lists.return_value = json.dumps(
            {**lists, "blockedIPAddresses": []}
        )
        manager.update_firewall_lists()
        assert receive(worker)["firewall_lists"]["blockedIPAddresses"] == []


def test_identical_lists_skip_parsing_and_advance_the_version():
    api = Mock()
    manager = CloudConnectionManager(False, api, "test-token", None)
    lists = {
        "success": True,
        "blockedIPAddresses": [{"ips": ["1.2.3.4"], "description": "100% café"}],
        "allowedIPAddresses": [],
        "blockedUserAgents": "BadBot",
    }
    api.fetch_firewall_lists.return_value = json.dumps(lists, ensure_ascii=False)
    manager.update_firewall_lists(1)

    with patch("json.loads", wraps=json.loads) as parse:
        manager.update_firewall_lists(2)
        parse.assert_not_called()
    assert manager.firewall_lists_updated_at == 2

    api.fetch_firewall_lists.return_value = '{"success":'
    manager.update_firewall_lists(3)
    assert manager.firewall_lists_updated_at == 2
    with subscribe(manager) as worker:
        assert receive(worker) == {"firewall_lists": lists}
        assert receive(worker) is None

        lists["blockedUserAgents"] = "NewBot"
        api.fetch_firewall_lists.return_value = json.dumps(lists, ensure_ascii=False)
        manager.update_firewall_lists(3)
        assert manager.firewall_lists_updated_at == 3
        assert receive(worker) == {"firewall_lists": lists}


def test_workers_receive_sidequest_ips_before_settings_and_only_when_changed():
    manager = CloudConnectionManager(False, None, "test-token", None)
    manager.update_service_config({"success": True})
    config = {"updatedAt": 1, "enabled": True, "sidequestIPs": ["1.2.3.4"]}
    manager.sidequest.apply_config(config)
    with subscribe(manager) as worker:
        assert receive(worker) == {"sidequest": ["1.2.3.4"]}
        assert receive(worker) == manager.conf.to_dict()

        change = {"added": ["5.6.7.8"], "removed": ["1.2.3.4"], "updatedAt": 2}
        manager.sidequest.apply_ip_changes(change)
        assert receive(worker) == {"sidequest": ["5.6.7.8"]}

        manager.sidequest.apply_config(
            {**config, "updatedAt": 3, "sidequestIPs": ["5.6.7.8"]}
        )
        manager.update_service_config({"success": True})
        assert receive(worker) == manager.conf.to_dict()

        with subscribe(manager) as late:
            assert receive(late) == {"sidequest": ["5.6.7.8"]}
            assert receive(late) == manager.conf.to_dict()


def test_a_slow_worker_does_not_delay_other_workers():
    manager = CloudConnectionManager(False, None, "test-token", None)
    with subscribe(manager) as slow:
        assert receive(slow) is None
        manager.update_service_config(
            {"success": True, "blockedUserIds": ["x" * 1_000_000]}
        )
        assert slow.poll(2)
        with subscribe(manager) as fast:
            assert receive(fast)["revision"] == 1
            manager.update_service_config({"success": True})
            assert receive(fast)["revision"] == 2
        assert receive(slow)["revision"] == 1
        assert receive(slow)["revision"] == 2
