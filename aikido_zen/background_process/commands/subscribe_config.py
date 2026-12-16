import json
from threading import Condition, Thread

IDENTIFIER = "SUBSCRIBE_CONFIG"


class ConfigSubscriptions:
    """Share one encoded snapshot. Each worker writes at its own pace."""

    def __init__(self):
        self._changed = Condition()
        self._snapshot = b"null"

    def publish(self, config):
        snapshot = json.dumps(config.to_dict()).encode()
        with self._changed:
            self._snapshot = snapshot
            self._changed.notify_all()

    def subscribe(self, conn):
        Thread(target=self._send_updates, args=(conn,), daemon=True).start()

    def _send_updates(self, conn):
        sent = None
        try:
            while not conn.poll():
                with self._changed:
                    if self._snapshot is sent:
                        # Wake on publish, or on timeout to check for a disconnected worker.
                        self._changed.wait(timeout=5)
                        continue
                    sent = self._snapshot
                conn.send_bytes(sent)
        except OSError:
            pass
        finally:
            conn.close()
