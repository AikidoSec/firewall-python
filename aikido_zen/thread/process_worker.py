import json
import time
from multiprocessing.connection import Client

from aikido_zen.background_process.commands import subscribe_config
from aikido_zen.background_process.ipc import IPCClient
from aikido_zen.helpers.logging import logger

TELEMETRY_INTERVAL_SECONDS = 5


def subscribe_to_config(ipc, cache, ready):
    """Keep one subscription open for the lifetime of the worker."""
    while IPCClient.get() is ipc:
        try:
            with Client(ipc.address) as conn:
                conn.send_bytes(
                    json.dumps((subscribe_config.IDENTIFIER, None)).encode()
                )
                _receive_updates(conn, ipc, cache, ready)
        except Exception as error:
            ready.set()
            logger.debug("Config subscription disconnected: %s", error)
            time.sleep(1)


def _receive_updates(conn, ipc, cache, ready):
    next_flush = time.monotonic() + TELEMETRY_INTERVAL_SECONDS
    while True:
        remaining = next_flush - time.monotonic()
        if remaining > 0 and conn.poll(remaining):
            update = json.loads(conn.recv_bytes())
            if update and "firewall_lists" in update:
                cache.apply_firewall_lists(update.pop("firewall_lists"))
                continue
            if update and "sidequest" in update:
                cache.apply_sidequest(update.pop("sidequest"))
                continue
            if update is not None:
                cache.apply_config(update)
            ready.set()
            continue

        ipc.enqueue(cache.flush)
        next_flush = time.monotonic() + TELEMETRY_INTERVAL_SECONDS
