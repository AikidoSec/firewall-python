import importlib
import json
import socket
from multiprocessing import connection
from queue import Queue
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from aikido_zen.background_process.aikido_background_process import ReportingScheduler
from aikido_zen.background_process.commands import process_incoming_command


def test_config_update_wakes_scheduler_waiting_for_a_later_event():
    reporting = ReportingScheduler()
    scheduler = reporting.scheduler
    waiting = Event()
    applied = Event()
    wait = scheduler.delayfunc

    def signal_wait(seconds):
        waiting.set()
        wait(seconds)

    def apply_config():
        scheduler.cancel(later)
        applied.set()

    scheduler.delayfunc = signal_wait
    later = scheduler.enter(10, 1, lambda: None)
    thread = Thread(target=reporting.run, daemon=True)
    thread.start()
    assert waiting.wait(1)
    reporting.enter(0, 1, apply_config)
    assert applied.wait(1)
    thread.join(1)


def test_event_is_acknowledged_after_enqueueing():
    operations = []
    events = Mock()
    events.put.side_effect = lambda event: operations.append(("queued", event))
    connection = Mock()
    connection.send_bytes.side_effect = lambda data: operations.append(("reply", data))
    event = {"name": "login.failed"}

    process_incoming_command(None, ("PUT_EVENT", event), connection, events)

    assert operations == [("queued", event), ("reply", b"null")]
    connection.send_bytes.assert_called_once_with(b"null")


def test_event_is_not_acknowledged_when_enqueueing_fails():
    events = Mock()
    events.put.side_effect = RuntimeError("Queue unavailable")
    connection = Mock()

    with pytest.raises(RuntimeError, match="Queue unavailable"):
        process_incoming_command(
            None,
            ("PUT_EVENT", {"name": "login.failed"}),
            connection,
            events,
        )

    connection.send_bytes.assert_not_called()


def test_event_queued_before_the_connection_manager_exists_is_reported(monkeypatch):
    background = importlib.import_module(
        "aikido_zen.background_process.aikido_background_process"
    )
    reported = []

    class ConnectionManager:
        def __init__(self, **kwargs):
            pass

        def start(self, event_scheduler):
            reported.append("started")

        def report_api_event(self, event):
            reported.append(event)

    scheduler = Mock()
    monkeypatch.setattr(background, "CloudConnectionManager", ConnectionManager)
    monkeypatch.setattr(background, "ReportingApiHTTP", lambda **kwargs: None)
    monkeypatch.setattr(background, "ReportingScheduler", lambda: scheduler)
    monkeypatch.setattr(background, "time", SimpleNamespace(sleep=lambda seconds: None))
    process = object.__new__(background.AikidoBackgroundProcess)
    process.queue = Queue()
    process.connection_manager = None
    event = {"type": "detected_attack"}
    process.queue.put(event)

    process.reporting_thread()

    assert reported == ["started", event]
    scheduler.run.assert_called_once()


@pytest.mark.parametrize("failure", ["receive", "reply", "command"])
def test_receiver_closes_failed_connection_before_accepting_next(monkeypatch, failure):
    background = importlib.import_module(
        "aikido_zen.background_process.aikido_background_process"
    )

    class ListenerFinished(Exception):
        pass

    failed_socket, failed_client_socket = socket.socketpair()
    next_socket, next_client_socket = socket.socketpair()
    failed = connection.Connection(failed_socket.detach())
    failed_client = connection.Connection(failed_client_socket.detach())
    next_peer = connection.Connection(next_socket.detach())
    next_client = connection.Connection(next_client_socket.detach())
    accepted = []

    def accept():
        if accepted:
            assert accepted[-1].closed
        if len(accepted) == 2:
            raise ListenerFinished
        peer = (failed, next_peer)[len(accepted)]
        accepted.append(peer)
        return peer

    monkeypatch.setattr(
        background.con,
        "Listener",
        lambda *args, **kwargs: SimpleNamespace(accept=accept),
    )
    monkeypatch.setattr(
        background,
        "Thread",
        lambda *args, **kwargs: SimpleNamespace(start=lambda: None),
    )
    monkeypatch.setattr(background, "add_exit_handlers", lambda: None)
    monkeypatch.setattr(background, "set_agent_session_id", lambda value: None)
    try:
        if failure != "receive":
            request = None if failure == "command" else ["PING", []]
            failed_client.send_bytes(json.dumps(request).encode())
        failed_client.close()
        next_client.send_bytes(b'["PING", []]')

        with pytest.raises(ListenerFinished):
            background.AikidoBackgroundProcess(("127.0.0.1", 0), b"fixture", "fixture")

        assert next_client.recv_bytes() == b'"Received"'
        assert failed.closed and next_peer.closed
    finally:
        for peer in (failed, failed_client, next_peer, next_client):
            peer.close()
