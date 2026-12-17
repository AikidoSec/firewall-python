import json
from threading import Condition, Thread

IDENTIFIER = "SUBSCRIBE_CONFIG"


class ConfigSubscriptions:
    """Share encoded settings and firewall lists. Each worker writes at its own pace."""

    def __init__(self):
        self._changed = Condition()
        self._config = b"null"
        self._firewall_lists = None

    def publish(self, config):
        snapshot = json.dumps(config.to_dict()).encode()
        with self._changed:
            self._config = snapshot
            self._changed.notify_all()

    def publish_firewall_lists(self, lists):
        snapshot = json.dumps({"firewall_lists": lists}).encode()
        with self._changed:
            if snapshot != self._firewall_lists:
                self._firewall_lists = snapshot
                self._changed.notify_all()

    def subscribe(self, conn):
        Thread(target=self._send_updates, args=(conn,), daemon=True).start()

    def _send_updates(self, conn):
        config = lists = None
        try:
            while not conn.poll():
                with self._changed:
                    # The first config frame releases the waiting request.
                    if self._firewall_lists is not lists:
                        lists = message = self._firewall_lists
                    elif self._config is not config:
                        config = message = self._config
                    else:
                        # Wake on publish, or on timeout to check for a disconnected worker.
                        self._changed.wait(timeout=5)
                        continue
                conn.send_bytes(message)
        except OSError:
            pass
        finally:
            conn.close()
