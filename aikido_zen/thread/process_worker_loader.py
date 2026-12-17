import atexit
import contextvars
import os
import threading

from aikido_zen.background_process.ipc import IPCClient
from aikido_zen.context import get_current_context
from aikido_zen.thread.process_worker import subscribe_to_config

_load_worker_lock = threading.Lock()


def load_worker(cache):
    """Subscribe once per process, on the first request."""
    if get_current_context() is None:
        return
    ipc = IPCClient.get()
    if not ipc or not ipc.key:
        return

    with _load_worker_lock:
        if cache.config_worker and cache.config_worker.is_alive():
            return

        # Imports and logging during setup must not re-enter request handling.
        contextvars.Context().run(_start_worker, ipc, cache)


def _start_worker(ipc, cache):
    ready = threading.Event()
    worker = threading.Thread(
        target=subscribe_to_config,
        args=(ipc, cache, ready),
        name="aikido-process-worker",
        daemon=True,
    )
    worker.start()
    if cache.config_worker is None and hasattr(os, "register_at_fork"):
        os.register_at_fork(after_in_child=cache.after_fork)
    cache.config_worker = worker
    atexit.unregister(IPCClient.shutdown)
    atexit.register(IPCClient.shutdown, cache.flush)
    # Bound the first request's wait even if the agent is unavailable.
    if cache.config.last_updated_at <= 0:
        ready.wait(timeout=5)
