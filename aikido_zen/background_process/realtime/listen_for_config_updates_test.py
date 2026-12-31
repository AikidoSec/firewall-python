import json
import logging
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from aikido_zen.helpers.token import Token
from ..cloud_connection_manager import CloudConnectionManager, on_start
from .listen_for_config_updates import listen_for_config_updates
from .start_polling_for_changes import poll_for_changes


def make_event(event="config-updated", data=None):
    return SimpleNamespace(
        event=event, data=json.dumps(data) if data is not None else ""
    )


@pytest.fixture
def connection_manager():
    return MagicMock(
        token=Token("123"),
        serverless=None,
        firewall_lists_updated_at=0,
    )


@pytest.fixture
def manager():
    api = MagicMock()
    api.fetch_firewall_lists.return_value = json.dumps(
        {
            "success": True,
            "blockedIPAddresses": [],
            "allowedIPAddresses": [],
            "blockedUserAgents": "",
        }
    )
    return CloudConnectionManager(False, api, Token("123"), False)


def test_no_token(caplog):
    with patch(
        "aikido_zen.background_process.realtime.listen_for_config_updates.connect_to_sse"
    ) as mock_connect:
        listen_for_config_updates(
            connection_manager=MagicMock(token=None, serverless=None),
            event_scheduler=MagicMock(),
        )

    assert "No token provided, not listening for config updates" in caplog.text
    mock_connect.assert_not_called()


def test_serverless_environment(caplog):
    with patch(
        "aikido_zen.background_process.realtime.listen_for_config_updates.connect_to_sse"
    ) as mock_connect:
        listen_for_config_updates(
            connection_manager=MagicMock(token=Token("123"), serverless=True),
            event_scheduler=MagicMock(),
        )

    assert (
        "Running in serverless environment, not listening for config updates"
        in caplog.text
    )
    mock_connect.assert_not_called()


def test_connects_to_sse_with_token(connection_manager):
    with patch(
        "aikido_zen.background_process.realtime.listen_for_config_updates.connect_to_sse"
    ) as mock_connect:
        listen_for_config_updates(
            connection_manager=connection_manager, event_scheduler=MagicMock()
        )

    mock_connect.assert_called_once()
    assert mock_connect.call_args.kwargs["token"] is connection_manager.token
    assert callable(mock_connect.call_args.kwargs["on_event"])


def get_on_event(connection_manager, event_scheduler=None):
    if event_scheduler is None:
        event_scheduler = MagicMock()
    with patch(
        "aikido_zen.background_process.realtime.listen_for_config_updates.connect_to_sse"
    ) as mock_connect:
        listen_for_config_updates(
            connection_manager=connection_manager, event_scheduler=event_scheduler
        )
    return mock_connect.call_args.kwargs["on_event"]


def make_inline_scheduler():
    scheduler = MagicMock()
    scheduler.enter.side_effect = lambda delay, priority, action, argument=(): action(
        *argument
    )
    return scheduler


def test_ignores_events_that_are_not_config_updated(connection_manager):
    on_event = get_on_event(connection_manager)

    with patch("aikido_zen.background_process.realtime.get_config") as mock_get_config:
        on_event(make_event(event="ping"))

    mock_get_config.assert_not_called()
    connection_manager.update_service_config.assert_not_called()


def test_ignores_config_updated_event_with_invalid_json(connection_manager, caplog):
    caplog.set_level(logging.DEBUG, logger="Zen")
    on_event = get_on_event(connection_manager)

    with patch("aikido_zen.background_process.realtime.get_config") as mock_get_config:
        on_event(SimpleNamespace(event="config-updated", data="not json"))

    mock_get_config.assert_not_called()
    connection_manager.update_service_config.assert_not_called()
    assert "SSE config-updated event has invalid payload" in caplog.text


def test_ignores_config_updated_event_missing_config_updated_at(connection_manager):
    on_event = get_on_event(connection_manager)

    with patch("aikido_zen.background_process.realtime.get_config") as mock_get_config:
        on_event(make_event(data={"foo": "bar"}))

    mock_get_config.assert_not_called()
    connection_manager.update_service_config.assert_not_called()


def test_ignores_config_updated_event_that_is_not_newer(connection_manager):
    connection_manager.firewall_lists_updated_at = 100
    on_event = get_on_event(connection_manager)

    with patch("aikido_zen.background_process.realtime.get_config") as mock_get_config:
        on_event(make_event(data={"configUpdatedAt": 100}))

    mock_get_config.assert_not_called()
    connection_manager.update_service_config.assert_not_called()


def test_fetches_and_applies_new_config_on_newer_event(connection_manager):
    connection_manager.firewall_lists_updated_at = 100
    event_scheduler = make_inline_scheduler()
    on_event = get_on_event(connection_manager, event_scheduler)

    new_config = {"endpoints": [], "configUpdatedAt": 200}
    with patch(
        "aikido_zen.background_process.realtime.get_config", return_value=new_config
    ) as mock_get_config:
        on_event(make_event(data={"configUpdatedAt": 200}))

    mock_get_config.assert_called_once_with(connection_manager.token)
    connection_manager.update_service_config.assert_called_once_with(
        {**new_config, "success": True}
    )
    connection_manager.update_firewall_lists.assert_called_once()


def test_applying_the_new_config_is_scheduled_on_the_event_scheduler(
    connection_manager,
):
    connection_manager.firewall_lists_updated_at = 100
    event_scheduler = MagicMock()
    on_event = get_on_event(connection_manager, event_scheduler)

    new_config = {"endpoints": [], "configUpdatedAt": 200}
    with patch(
        "aikido_zen.background_process.realtime.get_config", return_value=new_config
    ):
        on_event(make_event(data={"configUpdatedAt": 200}))

    connection_manager.update_service_config.assert_not_called()
    connection_manager.update_firewall_lists.assert_not_called()
    event_scheduler.enter.assert_called_once()
    args, _kwargs = event_scheduler.enter.call_args
    assert args[0] == 0  # run as soon as possible
    assert callable(args[2])


def test_stale_event_after_successful_refresh_is_ignored(manager):
    on_event = get_on_event(manager, make_inline_scheduler())

    new_config = {"endpoints": [], "configUpdatedAt": 200}
    with patch(
        "aikido_zen.background_process.realtime.get_config", return_value=new_config
    ) as mock_get_config, patch(
        "aikido_zen.background_process.realtime.listen_for_config_updates.CONFIG_REFRESH_THROTTLE_SECONDS",
        0,
    ):
        on_event(make_event(data={"configUpdatedAt": 200}))
        on_event(make_event(data={"configUpdatedAt": 150}))

    mock_get_config.assert_called_once()


def test_throttles_newer_events(connection_manager):
    connection_manager.firewall_lists_updated_at = 100
    event_scheduler = make_inline_scheduler()
    on_event = get_on_event(connection_manager, event_scheduler)

    new_config = {"endpoints": [], "configUpdatedAt": 200}
    with patch(
        "aikido_zen.background_process.realtime.get_config", return_value=new_config
    ) as mock_get_config:
        on_event(make_event(data={"configUpdatedAt": 200}))
        on_event(make_event(data={"configUpdatedAt": 300}))

    mock_get_config.assert_called_once_with(connection_manager.token)
    connection_manager.update_firewall_lists.assert_called_once()


def test_handles_get_config_failure_gracefully(connection_manager, caplog):
    connection_manager.firewall_lists_updated_at = 100
    on_event = get_on_event(connection_manager)

    with patch(
        "aikido_zen.background_process.realtime.get_config",
        side_effect=ValueError("Request timed out"),
    ):
        on_event(make_event(data={"configUpdatedAt": 200}))

    connection_manager.update_service_config.assert_not_called()
    assert "Failed to fetch config after SSE event" in caplog.text


def test_applies_sidequest_ip_changes_without_waiting_for_the_scheduler(
    connection_manager,
):
    event_scheduler = MagicMock()
    on_event = get_on_event(connection_manager, event_scheduler)
    change = {"added": ["1.2.3.4"], "removed": [], "updatedAt": 5}

    on_event(make_event(event="sidequest-ips-changed", data=change))

    connection_manager.sidequest.apply_ip_changes.assert_called_once_with(change)
    event_scheduler.enter.assert_not_called()
    connection_manager.update_service_config.assert_not_called()
    connection_manager.update_sidequest.assert_not_called()


def test_ignores_sidequest_ip_changes_with_invalid_json(connection_manager):
    on_event = get_on_event(connection_manager)

    on_event(SimpleNamespace(event="sidequest-ips-changed", data="not json"))

    connection_manager.sidequest.apply_ip_changes.assert_not_called()


def test_refreshes_sidequest_on_config_updated_at_most_every_9_seconds(
    connection_manager,
):
    connection_manager.firewall_lists_updated_at = 100
    with patch(
        "aikido_zen.background_process.realtime.listen_for_config_updates.time.monotonic",
        side_effect=[1000, 1005, 1010],
    ):
        on_event = get_on_event(connection_manager)
        on_event(make_event(data={"configUpdatedAt": 100}))
        connection_manager.sidequest.refresh.set.assert_not_called()

        on_event(make_event(data={"configUpdatedAt": 100}))
        connection_manager.sidequest.refresh.set.assert_called_once_with()
    connection_manager.update_sidequest.assert_not_called()


@pytest.mark.parametrize("first", ["sse", "poll"])
def test_sse_and_poll_refresh_the_same_version_once(manager, first):
    on_event = get_on_event(manager, make_inline_scheduler())
    config = {"configUpdatedAt": 200}
    with patch(
        "aikido_zen.background_process.realtime.get_config_last_updated_at",
        return_value=200,
    ), patch(
        "aikido_zen.background_process.realtime.get_config", return_value=config
    ) as fetch:
        if first == "sse":
            on_event(make_event(data=config))
        poll_for_changes(manager, manager.token, MagicMock())
        if first == "poll":
            on_event(make_event(data=config))

    fetch.assert_called_once_with(manager.token)
    manager.api.fetch_firewall_lists.assert_called_once_with(manager.token)
    assert manager.conf.revision == 1


@pytest.mark.parametrize(
    "failure",
    [json.dumps({"success": False}), json.dumps({"success": True}), OSError()],
)
def test_failed_list_refresh_is_retried_by_poll(manager, failure):
    fetch = manager.api.fetch_firewall_lists
    fetch.side_effect = [failure, fetch.return_value]
    on_event = get_on_event(manager, make_inline_scheduler())
    config = {"configUpdatedAt": 200}
    with patch(
        "aikido_zen.background_process.realtime.get_config_last_updated_at",
        return_value=200,
    ), patch("aikido_zen.background_process.realtime.get_config", return_value=config):
        on_event(make_event(data=config))
        assert manager.firewall_lists_updated_at == -1
        poll_for_changes(manager, manager.token, MagicMock())
        poll_for_changes(manager, manager.token, MagicMock())

    assert manager.firewall_lists_updated_at == 200
    assert fetch.call_count == 2


@pytest.mark.parametrize("version", [200, 300])
def test_poll_can_finish_while_an_sse_update_is_queued(manager, version):
    scheduler = MagicMock()
    on_event = get_on_event(manager, scheduler)
    with patch(
        "aikido_zen.background_process.realtime.get_config_last_updated_at",
        return_value=version,
    ), patch(
        "aikido_zen.background_process.realtime.get_config",
        side_effect=[{"configUpdatedAt": 200}, {"configUpdatedAt": version}],
    ):
        on_event(make_event(data={"configUpdatedAt": 200}))
        apply_sse = scheduler.enter.call_args.args[2]
        manager.update_service_config({"success": True, "configUpdatedAt": version})
        poll_for_changes(manager, manager.token, scheduler)
        apply_sse()

    assert manager.conf.last_updated_at == version
    assert manager.firewall_lists_updated_at == version
    assert manager.conf.revision == 2
    manager.api.fetch_firewall_lists.assert_called_once_with(manager.token)


@pytest.mark.parametrize("version", [None, 100])
def test_first_poll_after_successful_start_skips_loaded_lists(manager, version):
    response = {"success": True}
    if version is not None:
        response["configUpdatedAt"] = version
    manager.api.report.return_value = response
    on_start(manager)
    with patch(
        "aikido_zen.background_process.realtime.get_config_last_updated_at",
        return_value=version or 0,
    ), patch("aikido_zen.background_process.realtime.get_config") as fetch:
        poll_for_changes(manager, manager.token, MagicMock())
    fetch.assert_not_called()
    manager.api.fetch_firewall_lists.assert_called_once_with(manager.token)


def test_failed_config_fetch_is_retried_and_newer_config_is_accepted(manager):
    with patch(
        "aikido_zen.background_process.realtime.get_config_last_updated_at",
        side_effect=[100, 100, 200, 300],
    ), patch(
        "aikido_zen.background_process.realtime.get_config",
        side_effect=[
            {"success": False},
            {"configUpdatedAt": 200},
            {"configUpdatedAt": 300},
        ],
    ) as fetch:
        for _ in range(4):
            poll_for_changes(manager, manager.token, MagicMock())
    assert fetch.call_count == 3
    assert manager.api.fetch_firewall_lists.call_count == 2
    assert manager.firewall_lists_updated_at == 300
