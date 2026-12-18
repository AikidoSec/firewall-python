import json
import socket
import threading
from multiprocessing.connection import Connection
from unittest.mock import MagicMock, Mock, call, patch

import pytest

from aikido_zen.api_discovery.get_data_schema import get_data_schema
from aikido_zen.background_process.ipc import IPCClient
from aikido_zen.background_process.cloud_connection_manager import (
    CloudConnectionManager,
)
from aikido_zen.background_process.commands import (
    process_incoming_command,
    subscribe_config,
)
from aikido_zen.background_process.routes import Routes
import aikido_zen.thread.process_worker as process_worker
import aikido_zen.thread.thread_cache as thread_cache


def test_subscriber_reconnects_after_disconnect_and_applies_pushed_config():
    cache = thread_cache.ThreadCache()
    manager = CloudConnectionManager(False, MagicMock(), "test-token", None)
    manager.update_service_config({"success": True, "blockedUserIds": ["user"]})
    ready = threading.Event()
    ipc = Mock()
    first, second = MagicMock(), MagicMock()
    first.recv_bytes.side_effect = [b"null", EOFError()]
    lists = {
        "blockedIPAddresses": [{"ips": ["1.2.3.4"]}],
        "allowedIPAddresses": [],
        "blockedUserAgents": "BadBot",
    }
    settings = {"responseTimeoutMs": 500, "maxInflightRequests": 10}
    second.recv_bytes.side_effect = [
        json.dumps({"firewall_lists": lists}),
        json.dumps({"firewall_lists": {**lists, "userAgentDetails": [None]}}),
        json.dumps({"sidequest": {"ips": ["5.6.7.8"], "settings": settings}}),
        json.dumps(manager.conf.to_dict()),
        EOFError(),
    ]

    with patch.object(IPCClient, "get", side_effect=[ipc, ipc, None]), patch.object(
        process_worker, "Client"
    ) as client, patch.object(process_worker.time, "sleep") as retry:
        client.return_value.__enter__.side_effect = [first, second]
        process_worker.subscribe_to_config(ipc, cache, ready)

    for conn in (first, second):
        conn.send_bytes.assert_called_once()
        command, _ = json.loads(conn.send_bytes.call_args.args[0])
        assert command == subscribe_config.IDENTIFIER
    assert retry.call_count == 2
    assert ready.is_set()
    assert cache.is_user_blocked("user")
    assert cache.firewall_lists.get_ip_block_reason("1.2.3.4", cache.stats)
    assert cache.firewall_lists.is_user_agent_blocked("BadBot", cache.stats)
    assert cache.sidequest.settings_for_ip("5.6.7.8") == settings


def test_settings_are_applied_immediately_without_postponing_telemetry(monkeypatch):
    ipc, conn = Mock(), Mock()
    monkeypatch.setattr(IPCClient, "_instance", ipc)
    cache = thread_cache.ThreadCache()
    cache.stats.increment_total_hits()
    interval = process_worker.TELEMETRY_INTERVAL_SECONDS
    conn.poll.side_effect = [True, False, True, EOFError()]

    def reject_flush(task):
        assert cache.config.revision == 1
        return {"success": False, "error": "queue_full"}

    ipc.enqueue.side_effect = reject_flush
    with patch.object(process_worker, "time") as clock:
        clock.monotonic.return_value = 0

        def receive_update():
            clock.monotonic.return_value += 1
            return json.dumps(
                {**cache.config.to_dict(), "revision": conn.recv_bytes.call_count}
            )

        conn.recv_bytes.side_effect = receive_update
        with pytest.raises(EOFError):
            process_worker._receive_updates(conn, ipc, cache, threading.Event())

    assert conn.poll.call_args_list[:2] == [call(interval), call(interval - 1)]
    ipc.enqueue.assert_called_once_with(cache.flush)
    assert cache.config.revision == 2
    ipc.send_message.assert_not_called()

    cache.stats.increment_total_hits()
    cache.flush()
    assert ipc.send_message.call_args.args[0].request["stats"]["requests"]["total"] == 2


def test_async_flush_delivers_large_batch_after_receiver_stall(monkeypatch):
    cache = thread_cache.ThreadCache()
    for index in range(1000):
        metadata = {"method": "POST", "route": f"/api/resource/{index}/update"}
        cache.routes.increment_route(metadata)
        cache.stats.increment_total_hits()
        body = {f"property_{field:03d}": "value" for field in range(50)}
        cache.routes.update_route_with_apispec(
            metadata, {"body": {"type": "json", "schema": get_data_schema(body)}}
        )
    manager = CloudConnectionManager(False, MagicMock(), "test-token", None)
    manager.routes = Routes(1000)
    errors = []
    monkeypatch.setattr(IPCClient, "_instance", None)

    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(2)
        ipc = IPCClient(listener.getsockname(), b"fixture")

        def receive():
            try:
                peer, _ = listener.accept()
                with peer, Connection(peer.dup().detach()) as connection:
                    threading.Event().wait(0.3)
                    request = json.loads(connection.recv_bytes())
                    assert request[0] == "SYNC_DATA"
                    process_incoming_command(manager, request, connection, None)
            except (OSError, EOFError, AssertionError) as error:
                errors.append(error)

        server = threading.Thread(target=receive, daemon=True)
        server.start()
        ipc.enqueue(cache.flush)
        server.join(5)
        assert not server.is_alive()
        assert not errors
        assert manager.statistics.get_record()["requests"]["total"] == 1000
        assert sum(route["hits"] for route in manager.routes) == 1000
        assert all(
            len(route["apispec"]["body"]["schema"]["properties"]) == 50
            for route in manager.routes
        )
