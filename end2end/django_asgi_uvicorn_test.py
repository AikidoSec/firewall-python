import pytest
import requests
import time
from .server.check_events_from_mock import fetch_events_from_mock, validate_started_event, filter_on_event_type, \
    clear_events_from_mock
from .server.check_sidequest import check_decoy_is_served, check_form_submit_serves_the_next_decoy, check_form_miss_still_blocks_sql_injection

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
            res = session.get(f"http://localhost:8114/wp-login-{i}.php", headers={"X-Forwarded-For": "5.6.7.8"})
            assert res.status_code == 404

    time.sleep(5)  # Wait for the attack wave to be reported
    waves = filter_on_event_type(fetch_events_from_mock("http://localhost:5000"), "detected_attack_wave")
    assert [wave["request"]["ipAddress"] for wave in waves].count("5.6.7.8") == 1


def test_a_blocked_ip_is_blocked_on_a_path_that_matches_no_route():
    res = requests.get("http://localhost:8114/no-route-here", headers={"X-Forwarded-For": "1.2.3.4"})
    assert res.status_code == 403
    assert res.text == "Your IP address is blocked due to geo restrictions (Your IP: 1.2.3.4)"


def test_sidequest_serves_a_decoy_to_a_sidequest_ip():
    check_decoy_is_served("http://localhost:8114")


def test_sidequest_form_submit_serves_the_next_decoy():
    check_form_submit_serves_the_next_decoy(post_url_fw)


def test_sidequest_form_miss_still_blocks_sql_injection_in_the_body():
    attack = check_form_miss_still_blocks_sql_injection(post_url_fw, "Sidequest bobby', TRUE); -- ")
    assert attack["pathToPayload"] == ".dog_name.[0]"
    assert attack["payload"] == "\"Sidequest bobby', TRUE); -- \""
