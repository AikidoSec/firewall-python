import pytest
import requests
import time
from .server.check_events_from_mock import fetch_events_from_mock, validate_started_event, filter_on_event_type, \
    clear_events_from_mock

# e2e tests for django-asgi-uvicorn sample app
post_url_fw = "http://localhost:8114/create"
post_url_nofw = "http://localhost:8115/create"


def test_firewall_started_okay():
    events = fetch_events_from_mock("http://localhost:5000")
    started_events = filter_on_event_type(events, "started")
    assert len(started_events) == 1
    validate_started_event(started_events[0], ["gunicorn", "django", "psycopg"])


def test_safe_response_with_firewall():
    dog_name = "Bobby Tables"
    res = requests.post(post_url_fw, data={"dog_name": dog_name})
    assert res.status_code == 200


def test_safe_response_without_firewall():
    dog_name = "Bobby Tables"
    res = requests.post(post_url_nofw, data={"dog_name": dog_name})
    assert res.status_code == 200


def test_dangerous_response_with_firewall():
    clear_events_from_mock("http://localhost:5000")
    dog_name = "Dangerous bobby', TRUE); -- "
    res = requests.post(post_url_fw, data={"dog_name": dog_name})
    assert res.status_code == 500

    time.sleep(5)  # Wait for attack to be reported
    events = fetch_events_from_mock("http://localhost:5000")
    attacks = filter_on_event_type(events, "detected_attack")

    assert len(attacks) == 1
    del attacks[0]["attack"]["stack"]
    assert attacks[0]["attack"] == {
        "blocked": True,
        "kind": "sql_injection",
        "metadata": {
            "dialect": "postgres",
            "sql": "INSERT INTO sample_app_dogs (dog_name, is_admin) VALUES ('Dangerous bobby', TRUE); -- ', FALSE)",
        },
        "operation": "psycopg.AsyncCursor.execute",
        "pathToPayload": ".dog_name.[0]",
        "payload": "\"Dangerous bobby', TRUE); -- \"",
        "source": "body",
        "user": None,
    }


def test_dangerous_response_without_firewall():
    dog_name = "Dangerous bobby', TRUE); -- "
    res = requests.post(post_url_nofw, data={"dog_name": dog_name})
    assert res.status_code == 200


def test_attack_wave_from_requests_that_get_a_404():
    # One connection stays on one of the app's workers, and each worker counts its own scanner requests.
    with requests.Session() as session:
        for i in range(20):
            res = session.get(f"http://localhost:8114/wp-login-{i}.php", headers={"X-Forwarded-For": "203.0.113.9"})
            assert res.status_code == 404

    time.sleep(5)  # Wait for the attack wave to be reported
    waves = filter_on_event_type(fetch_events_from_mock("http://localhost:5000"), "detected_attack_wave")
    assert [wave["request"]["ipAddress"] for wave in waves].count("203.0.113.9") == 1
