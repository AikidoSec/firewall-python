import threading
import time

import pytest
from unittest.mock import MagicMock, patch
from aikido_zen.helpers.token import Token
from .start_polling_for_changes import start_polling_for_changes, poll_for_sidequest


@pytest.fixture
def event_scheduler():
    class EventScheduler:
        def __init__(self):
            self.events = []

        def enter(self, delay, priority, action, argument):
            self.events.append((delay, priority, action, argument))

        def run(self):
            if self.events:
                self.events[0][2](*self.events[0][3])

    return EventScheduler()


def make_connection_manager(**attributes):
    connection_manager = MagicMock(**attributes)
    connection_manager.sidequest.refresh = threading.Event()
    return connection_manager


def test_no_token(event_scheduler, caplog):
    start_polling_for_changes(
        connection_manager=MagicMock(token=None, serverless=None),
        event_scheduler=event_scheduler,
    )

    assert "No token provided, not polling for config updates" in caplog.text


def test_serverless_environment(event_scheduler, caplog):
    start_polling_for_changes(
        connection_manager=MagicMock(token=Token("123"), serverless=True),
        event_scheduler=event_scheduler,
    )

    assert (
        "Running in serverless environment, not polling for config updates"
        in caplog.text
    )


def test_check_for_config_updates(event_scheduler):
    calls = []
    config_updated_at = 0

    def mock_get_config_last_updated_at(token):
        return config_updated_at

    def mock_get_config(token):
        return {"endpoints": [], "heartbeatIntervalInMS": 600000}

    with patch(
        "aikido_zen.background_process.realtime.get_config_last_updated_at",
        side_effect=mock_get_config_last_updated_at,
    ), patch(
        "aikido_zen.background_process.realtime.get_config",
        side_effect=mock_get_config,
    ):
        config_updates = []

        connection_manager = make_connection_manager(
            update_service_config=lambda config: config_updates.append(config),
            token=Token("123"),
            conf=MagicMock(last_updated_at=config_updated_at),
            serverless=None,
        )

        start_polling_for_changes(
            connection_manager=connection_manager,
            event_scheduler=event_scheduler,
        )

        # Run the event scheduler to simulate the polling
        event_scheduler.run()

        assert config_updates == []

        # Simulate a config update
        config_updated_at = 1
        connection_manager.conf.last_updated_at = config_updated_at
        event_scheduler.run()

        assert config_updates == [
            {
                "endpoints": [],
                "heartbeatIntervalInMS": 600000,
                "success": True,
            },
        ]


def test_api_error_handling(event_scheduler, caplog):
    def mock_get_config_last_updated_at(token):
        raise ValueError("Request timed out")

    with patch(
        "aikido_zen.background_process.realtime.get_config_last_updated_at",
        side_effect=mock_get_config_last_updated_at,
    ):
        config_updates = []

        connection_manager = make_connection_manager(
            update_service_config=lambda config: config_updates.append(config),
            token=Token("123"),
            conf=MagicMock(last_updated_at=0),
            serverless=None,
        )

        start_polling_for_changes(
            connection_manager=connection_manager,
            event_scheduler=event_scheduler,
        )

        # Run the event scheduler to simulate the polling
        event_scheduler.run()

        assert config_updates == []
        assert (
            "Failed to check for config updates due to error : Request timed out"
            in caplog.text
        )


def test_sidequest_poll_does_not_wait_for_the_regular_config_fetch(event_scheduler):
    release = threading.Event()
    connection_manager = make_connection_manager(
        token=Token("123"), conf=MagicMock(last_updated_at=0), serverless=None
    )

    with patch(
        "aikido_zen.background_process.realtime.get_config_last_updated_at",
        side_effect=lambda token: release.wait(5) and 0,
    ):
        regular_poll = threading.Thread(
            target=start_polling_for_changes, args=(connection_manager, event_scheduler)
        )
        regular_poll.start()
        try:
            deadline = time.monotonic() + 2
            while not connection_manager.update_sidequest.called:
                assert time.monotonic() < deadline, "Sidequest waited for the config"
                time.sleep(0.01)
        finally:
            release.set()
            regular_poll.join(5)


def test_sidequest_poll_repeats_every_minute():
    connection_manager = MagicMock()
    connection_manager.sidequest.refresh.wait.side_effect = [False, StopIteration]
    with pytest.raises(StopIteration):
        poll_for_sidequest(connection_manager)

    assert connection_manager.update_sidequest.call_count == 2
    connection_manager.sidequest.refresh.wait.assert_called_with(60)


def test_sidequest_poll_fetches_once_more_per_refresh_request():
    connection_manager = make_connection_manager()
    refresh = connection_manager.sidequest.refresh
    fetches = []
    fetched = threading.Semaphore(0)

    def update_sidequest():
        fetches.append(1)
        if len(fetches) == 1:
            refresh.set()
        fetched.release()

    connection_manager.update_sidequest.side_effect = update_sidequest
    threading.Thread(
        target=poll_for_sidequest, args=(connection_manager,), daemon=True
    ).start()

    assert fetched.acquire(timeout=2)
    assert fetched.acquire(timeout=2)
    refresh.set()
    assert fetched.acquire(timeout=2)
    assert not fetched.acquire(timeout=0.2)
