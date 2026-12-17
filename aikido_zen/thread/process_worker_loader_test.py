import threading
from unittest.mock import Mock, patch

import pytest

from aikido_zen.thread import process_worker_loader as loader
from aikido_zen.thread.thread_cache import ThreadCache


@pytest.fixture
def startup(monkeypatch):
    monkeypatch.setattr(loader, "atexit", Mock())
    monkeypatch.setattr(loader, "os", Mock())
    context = object()
    monkeypatch.setattr(loader, "get_current_context", lambda: context)
    monkeypatch.setattr(loader.IPCClient, "get", Mock(return_value=Mock()))
    worker = Mock()
    worker.is_alive.return_value = True
    monkeypatch.setattr(threading, "Thread", Mock(return_value=worker))
    ready = Mock()
    monkeypatch.setattr(threading, "Event", lambda: ready)
    return worker, ready


def test_first_request_waits_once_even_if_the_agent_is_unavailable(startup):
    worker, ready = startup
    ready.wait.return_value = False
    cache = ThreadCache()
    for _ in range(20):
        loader.load_worker(cache)
    worker.start.assert_called_once()
    ready.wait.assert_called_once_with(timeout=5)
    loader.atexit.register.assert_called_once_with(
        loader.IPCClient.shutdown, cache.flush
    )
    loader.os.register_at_fork.assert_called_once_with(after_in_child=cache.after_fork)


def test_forked_worker_resubscribes_without_waiting_for_new_settings(startup):
    worker, ready = startup
    cache = ThreadCache()
    cache.config.last_updated_at = 1
    cache.config_worker = Mock()
    cache.config_worker.is_alive.return_value = False
    cache.stats.increment_total_hits()
    cache.routes.increment_route({"method": "GET", "route": "/"})

    with patch("atexit.unregister") as unregister:
        cache.after_fork()
    unregister.assert_called_once_with(loader.IPCClient.shutdown)
    assert cache.stats.empty()
    assert not cache.routes

    loader.load_worker(cache)
    worker.start.assert_called_once()
    assert cache.config_worker is worker
    ready.wait.assert_not_called()


def test_no_worker_outside_requests(startup, monkeypatch):
    worker, _ = startup
    monkeypatch.setattr(loader, "get_current_context", lambda: None)
    loader.load_worker(ThreadCache())
    worker.start.assert_not_called()


def test_startup_cannot_reenter_the_loader(startup, monkeypatch):
    worker, _ = startup
    context = loader.contextvars.ContextVar("request", default=None)
    monkeypatch.setattr(loader, "get_current_context", context.get)
    cache = ThreadCache()
    worker.start.side_effect = lambda: loader.load_worker(cache)
    with patch.object(loader, "_load_worker_lock") as lock:
        lock.__enter__.side_effect = [None, AssertionError("recursive startup")]
        context.set(object())
        loader.load_worker(cache)
    worker.start.assert_called_once()


def test_load_worker_can_retry_after_thread_start_fails(startup):
    worker, _ = startup
    worker.start.side_effect = [RuntimeError("thread start failed"), None]
    cache = ThreadCache()
    with pytest.raises(RuntimeError, match="thread start failed"):
        loader.load_worker(cache)
    loader.load_worker(cache)
    assert worker.start.call_count == 2
