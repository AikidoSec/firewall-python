import json
from multiprocessing.connection import Pipe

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
