import time
import pytest
import http.client
import requests
from .server.check_events_from_mock import fetch_events_from_mock, validate_started_event, filter_on_event_type, \
    clear_events_from_mock
from .server.check_sidequest import check_decoy_is_served, check_form_submit_serves_the_next_decoy, check_form_miss_still_blocks_sql_injection

# e2e tests for flask_postgres sample app
post_url_fw = "http://localhost:8102/create"
post_url_nofw = "http://localhost:8103/create"
sync_route_fw = "http://localhost:8102/sync_route"
sync_route_nofw = "http://localhost:8103/sync_route"
track_url_fw = "http://localhost:8102/track_event"
track_url_nofw = "http://localhost:8103/track_event"

def test_firewall_started_okay():
    events = fetch_events_from_mock("http://localhost:5000")
    started_events = filter_on_event_type(events, "started")
    assert len(started_events) == 1
    validate_started_event(started_events[0], None) # Don't assert stack

def test_safe_response_with_firewall():
    dog_name = "Bobby Tables"
    res = requests.post(post_url_fw, data={'dog_name': dog_name})
    assert res.status_code == 201

def test_safe_response_without_firewall():
    dog_name = "Bobby Tables"
    res = requests.post(post_url_nofw, data={'dog_name': dog_name})
    assert res.status_code == 201


def test_dangerous_response_with_firewall():
    dog_name = "Dangerous Bobby', TRUE); -- "
    res = requests.post(post_url_fw, data={'dog_name': dog_name})
    assert res.status_code == 500
    
    time.sleep(5) # Wait for attack to be reported
    events = fetch_events_from_mock("http://localhost:5000")
    attacks = filter_on_event_type(events, "detected_attack")
    
    assert len(attacks) == 1
    del attacks[0]["attack"]["stack"]
    assert attacks[0]["attack"]["blocked"] == True
    assert attacks[0]["attack"]["kind"] == "sql_injection"
    assert attacks[0]["attack"]["metadata"]["sql"] == "INSERT INTO dogs (dog_name, isAdmin) VALUES ('Dangerous Bobby', TRUE); -- ', FALSE)"
    assert attacks[0]["attack"]["metadata"]["dialect"] == "postgres"
    assert attacks[0]["attack"]["operation"] == "asyncpg.connection.Connection.execute"
    assert attacks[0]["attack"]["pathToPayload"] == ".dog_name"
    assert attacks[0]["attack"]["payload"] == "\"Dangerous Bobby', TRUE); -- \""
    assert attacks[0]["attack"]["source"] == "body"
    assert attacks[0]["attack"]["user"]["id"] == "user123"
    assert attacks[0]["attack"]["user"]["name"] == "John Doe"

    assert attacks[0]["request"]["source"] == "starlette"
    assert attacks[0]["request"]["route"] == "/create"
    assert attacks[0]["request"]["userAgent"] == "python-requests/2.32.3"


def test_dangerous_response_without_firewall():
    dog_name = "Dangerous Bobby', TRUE); -- "
    res = requests.post(post_url_nofw, data={'dog_name': dog_name})
    assert res.status_code == 201


def test_dangerous_response_with_firewall_via_headers():
    conn = http.client.HTTPConnection("localhost", 8102)
    conn.putrequest("GET", "/create_dog_from_headers")
    conn.putheader("X-Dog-Name", "Dangerous Bobby', TRUE); --")
    conn.putheader("X-Dog-Name", "safe dog name")
    conn.endheaders()
    res = conn.getresponse()
    assert res.status == 500
    conn.close()

    time.sleep(5)

    events = fetch_events_from_mock("http://localhost:5000")
    attacks = filter_on_event_type(events, "detected_attack")

    assert len(attacks) == 2
    del attacks[0]
    del attacks[0]["attack"]["stack"]
    assert attacks[0]["attack"]["blocked"] == True
    assert attacks[0]["attack"]["kind"] == "sql_injection"
    assert attacks[0]["attack"]["metadata"][
               "sql"] == "INSERT INTO dogs (dog_name, isAdmin) VALUES ('Dangerous Bobby', TRUE); --', FALSE)"
    assert attacks[0]["attack"]["metadata"]["dialect"] == "postgres"
    assert attacks[0]["attack"]["operation"] == "asyncpg.connection.Connection.execute"
    assert attacks[0]["attack"]["pathToPayload"] == ".X_DOG_NAME.[0]"
    assert attacks[0]["attack"]["payload"] == "\"Dangerous Bobby', TRUE); --\""
    assert attacks[0]["attack"]["source"] == "headers"
    assert attacks[0]["attack"]["user"]["id"] == "user123"
    assert attacks[0]["attack"]["user"]["name"] == "John Doe"

    assert attacks[0]["request"]["source"] == "starlette"
    assert attacks[0]["request"]["route"] == "/create_dog_from_headers"


def test_dangerous_response_with_firewall_via_headers_with_latin1_byte():
    # http.client sends str header values as latin-1, so É goes out as the raw byte 0xC9
    conn = http.client.HTTPConnection("localhost", 8102)
    conn.putrequest("GET", "/create_dog_from_headers")
    conn.putheader("X-Dog-Name", "Dangerous Bobby', TRUE); -- É")
    conn.endheaders()
    res = conn.getresponse()
    assert res.status == 500
    conn.close()

    time.sleep(5)

    events = fetch_events_from_mock("http://localhost:5000")
    attacks = filter_on_event_type(events, "detected_attack")

    assert len(attacks) == 3
    del attacks[0]
    del attacks[0]
    del attacks[0]["attack"]["stack"]
    assert attacks[0]["attack"]["blocked"] == True
    assert attacks[0]["attack"]["kind"] == "sql_injection"
    assert attacks[0]["attack"]["metadata"][
               "sql"] == "INSERT INTO dogs (dog_name, isAdmin) VALUES ('Dangerous Bobby', TRUE); -- É', FALSE)"
    assert attacks[0]["attack"]["metadata"]["dialect"] == "postgres"
    assert attacks[0]["attack"]["operation"] == "asyncpg.connection.Connection.execute"
    assert attacks[0]["attack"]["pathToPayload"] == ".X_DOG_NAME.[0]"
    assert attacks[0]["attack"]["payload"] == "\"Dangerous Bobby', TRUE); -- \\u00c9\""
    assert attacks[0]["attack"]["source"] == "headers"
    assert attacks[0]["attack"]["user"]["id"] == "user123"
    assert attacks[0]["attack"]["user"]["name"] == "John Doe"

    assert attacks[0]["request"]["source"] == "starlette"
    assert attacks[0]["request"]["route"] == "/create_dog_from_headers"


def test_sync_route_with_firewall():
    res = requests.get(sync_route_fw)
    assert res.status_code == 200

def test_sync_route_without_firewall():
    res = requests.get(sync_route_nofw)
    assert res.status_code == 200


def test_track_sends_a_custom_event_with_firewall():
    clear_events_from_mock("http://localhost:5000")
    res = requests.get(track_url_fw, headers={"User-Agent": "e2e-test"})
    assert res.status_code == 200

    time.sleep(5)  # Wait for the event to be reported
    events = fetch_events_from_mock("http://localhost:5000")
    custom_events = filter_on_event_type(events, "custom")

    assert len(custom_events) == 1
    assert custom_events[0]["name"] == "user.login_failed"
    assert custom_events[0]["user"]["id"] == "user123"
    assert custom_events[0]["user"]["name"] == "John Doe"
    assert "lastIpAddress" not in custom_events[0]["user"]
    assert custom_events[0]["request"] == {
        "method": "GET",
        "ipAddress": "127.0.0.1",
        "userAgent": "e2e-test",
        "source": "starlette",
        "route": "/track_event",
    }
    # The custom event schema has no url, unlike a detected attack event
    assert "url" not in custom_events[0]["request"]


def test_track_sends_no_event_without_firewall():
    clear_events_from_mock("http://localhost:5000")
    res = requests.get(track_url_nofw, headers={"User-Agent": "e2e-test"})
    assert res.status_code == 200

    time.sleep(5)  # Wait, in case an event would be reported
    events = fetch_events_from_mock("http://localhost:5000")
    assert filter_on_event_type(events, "custom") == []


def test_attack_wave_from_requests_that_get_a_404():
    # One connection stays on one of the app's workers, and each worker counts its own scanner requests.
    with requests.Session() as session:
        for i in range(20):
            res = session.get(f"http://localhost:8102/wp-login-{i}.php", headers={"X-Forwarded-For": "203.0.113.7"})
            assert res.status_code == 404

    time.sleep(5)  # Wait for the attack wave to be reported
    waves = filter_on_event_type(fetch_events_from_mock("http://localhost:5000"), "detected_attack_wave")
    assert [wave["request"]["ipAddress"] for wave in waves].count("203.0.113.7") == 1


def test_a_blocked_ip_is_blocked_on_a_path_that_matches_no_route():
    res = requests.get("http://localhost:8102/no-route-here", headers={"X-Forwarded-For": "1.2.3.4"})
    assert res.status_code == 403
    assert res.text == "Your IP address is blocked due to geo restrictions (Your IP: 1.2.3.4)"


def test_sidequest_serves_a_decoy_to_a_sidequest_ip():
    check_decoy_is_served("http://localhost:8102")


def test_sidequest_form_submit_serves_the_next_decoy():
    check_form_submit_serves_the_next_decoy(post_url_fw)


def test_sidequest_form_miss_still_blocks_sql_injection_in_the_body():
    attack = check_form_miss_still_blocks_sql_injection(post_url_fw, "Sidequest bobby', TRUE); -- ")
    assert attack["pathToPayload"] == ".dog_name"
    assert attack["payload"] == "\"Sidequest bobby', TRUE); -- \""
