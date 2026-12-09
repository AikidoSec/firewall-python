import pytest
import requests
import time
from .server.check_events_from_mock import fetch_events_from_mock, validate_started_event, filter_on_event_type, wait_for_heartbeats
# e2e tests for flask_mysql sample app
base_url_fw = "http://localhost:8086"
base_url_nofw = "http://localhost:8087"

def test_firewall_started_okay():
    events = fetch_events_from_mock("http://localhost:5000")
    started_events = filter_on_event_type(events, "started")
    assert len(started_events) == 1
    validate_started_event(started_events[0], ["flask", "pymysql"])

def test_safe_response_with_firewall():
    dog_name = "Bobby Tables"
    res = requests.post(base_url_fw + "/create", data={'dog_name': dog_name})
    assert res.status_code == 200


def test_safe_response_without_firewall():
    dog_name = "Bobby Tables"
    res = requests.post(base_url_nofw + "/create", data={'dog_name': dog_name})
    assert res.status_code == 200


def test_dangerous_response_with_firewall():
    events = fetch_events_from_mock("http://localhost:5000")
    assert len(filter_on_event_type(events, "detected_attack")) == 0
    dog_name = 'Dangerous bobby", 1); -- '
    res = requests.post(base_url_fw + "/create", data={'dog_name': dog_name})
    assert res.status_code == 500

    time.sleep(5) # Wait for attack to be reported
    events = fetch_events_from_mock("http://localhost:5000")
    attacks = filter_on_event_type(events, "detected_attack")
    
    assert len(attacks) == 1
    del attacks[0]["attack"]["stack"]
    assert attacks[0]["attack"]["blocked"] == True
    assert attacks[0]["attack"]["kind"] == "sql_injection"
    assert attacks[0]["attack"]["metadata"]["sql"] == 'INSERT INTO dogs (dog_name, isAdmin) VALUES ("Dangerous bobby", 1); -- ", 0)'
    assert attacks[0]["attack"]["metadata"]["dialect"] == 'mysql'
    assert attacks[0]["attack"]["operation"] == 'pymysql.Cursor.execute'
    assert attacks[0]["attack"]["pathToPayload"] == '.dog_name'
    assert attacks[0]["attack"]["payload"] == '"Dangerous bobby\\", 1); -- "'
    assert attacks[0]["attack"]["source"] == "body"
    assert attacks[0]["attack"]["user"]["id"] == "123"
    assert attacks[0]["attack"]["user"]["name"] == "John Doe"


def test_dangerous_response_with_firewall_route_params():
    events = fetch_events_from_mock("http://localhost:5000")
    assert len(filter_on_event_type(events, "detected_attack")) == 1
    res = requests.get(base_url_fw + "/shell/ls -la")
    assert res.status_code == 500

    time.sleep(5) # Wait for attack to be reported
    events = fetch_events_from_mock("http://localhost:5000")
    attacks = filter_on_event_type(events, "detected_attack")
    
    assert len(attacks) == 2
    del attacks[0]
    assert attacks[0]["attack"]["blocked"] == True
    assert attacks[0]["attack"]["kind"] == "shell_injection"
    assert attacks[0]["attack"]['metadata']['command'] == 'ls -la'
    assert attacks[0]["attack"]["operation"] == 'subprocess.Popen'
    assert attacks[0]["attack"]["pathToPayload"] == '.command'
    assert attacks[0]["attack"]["payload"] == '"ls -la"'
    assert attacks[0]["attack"]["source"] == "route_params"
    assert attacks[0]["attack"]["user"]["id"] == "123"
    assert attacks[0]["attack"]["user"]["name"] == "John Doe"

def test_dangerous_response_with_firewall_query_params():
    res = requests.get(base_url_fw + "/create/via_query?dog_name=Malicious%20dog%22%2C%201)%3B%20--%20%ff")
    assert res.status_code == 500
    time.sleep(5) # Wait for attack to be reported
    events = fetch_events_from_mock("http://localhost:5000")
    attacks = filter_on_event_type(events, "detected_attack")
    assert attacks[2]["attack"]["blocked"] == True
    assert attacks[2]["attack"]["kind"] == "sql_injection"
    assert attacks[0]["attack"]["operation"] == 'pymysql.Cursor.execute'
    assert attacks[2]["attack"]["pathToPayload"] == '.dog_name.[0]'
    assert attacks[2]["attack"]["payload"] == '"Malicious dog\\", 1); -- %FF"'
    assert attacks[2]["attack"]["source"] == "query"


def test_direct_imds_ips_are_still_ssrf_ips():
    imds_url = "http://169.254.169.254/metadata/test"
    res = requests.post(base_url_fw + "/request", data={'url': imds_url})
    assert res.status_code == 500

    time.sleep(5)  # Wait for attack to be reported
    events = fetch_events_from_mock("http://localhost:5000")
    attacks = filter_on_event_type(events, "detected_attack")

    assert len(attacks) == 4
    print(attacks[3]["attack"])
    assert attacks[3]["attack"]["blocked"] == True
    assert attacks[3]["attack"]["kind"] == "ssrf"
    assert attacks[3]["attack"]['metadata']['hostname'] == '169.254.169.254'
    assert attacks[3]["attack"]['metadata']['port'] == '80'
    assert attacks[3]["attack"]["operation"] == 'socket.getaddrinfo'
    assert attacks[3]["attack"]["path"] == '.url'
    assert attacks[3]["attack"]["payload"] == '"http://169.254.169.254/metadata/test"'
    assert attacks[3]["attack"]["source"] == "body"
    assert attacks[3]["attack"]["user"]["id"] == "123"
    assert attacks[3]["attack"]["user"]["name"] == "John Doe"

def test_dangerous_response_without_firewall():
    dog_name = 'Dangerous bobby", 1); -- '
    res = requests.post(base_url_nofw + "/create", data={'dog_name': dog_name})
    assert res.status_code == 200

def test_ratelimiting_1_route():
    # First request :
    res = requests.get(base_url_fw + "/test_ratelimiting_1")
    assert res.status_code == 200
    assert "Retry-After" not in res.headers
    time.sleep(2)
    # Second request :
    res = requests.get(base_url_fw + "/test_ratelimiting_1")
    assert res.status_code == 200
    # Third request :
    res = requests.get(base_url_fw + "/test_ratelimiting_1")
    assert res.status_code == 429
    assert int(res.headers["Retry-After"]) >= 1
    # Fourth request :
    res = requests.get(base_url_fw + "/test_ratelimiting_1")
    assert res.status_code == 429

    time.sleep(int(res.headers["Retry-After"]))

    # Fifth request :
    res = requests.get(base_url_fw + "/test_ratelimiting_1")
    assert res.status_code == 200


def test_set_ip_forwarded_for():
    # IP allowed :
    res = requests.get(base_url_fw + "/", headers={
        "X-Forwarded-For": "1.1.1.1"
    })
    assert res.status_code == 200
    # IP Geo-blocked :
    res = requests.get(base_url_fw + "/", headers={
        "X-Forwarded-For": "1.2.3.4"
    })
    assert res.status_code == 403
    assert res.text == "Your IP address is blocked due to geo restrictions (Your IP: 1.2.3.4)"


def test_firewall_list_hits_in_heartbeat():
    res = requests.get(base_url_fw + "/", headers={
        "X-Forwarded-For": "9.9.9.9",
        "User-Agent": "MonitoredTestBot/1.0",
    })
    assert res.status_code == 200
    res = requests.get(base_url_fw + "/", headers={
        "X-Forwarded-For": "1.2.3.4"
    })
    assert res.status_code == 403

    def check(heartbeats):
        ip_hits, user_agent_hits = {}, {}
        for heartbeat in heartbeats:
            for key, count in heartbeat["stats"]["ipAddresses"]["breakdown"].items():
                ip_hits[key] = ip_hits.get(key, 0) + count
            for key, count in heartbeat["stats"]["userAgents"]["breakdown"].items():
                user_agent_hits[key] = user_agent_hits.get(key, 0) + count
        assert ip_hits.get("tor/exit_nodes", 0) >= 2
        assert ip_hits.get("geoip/blocked", 0) >= 1
        assert user_agent_hits.get("monitoredtestbot", 0) >= 1

    wait_for_heartbeats("http://localhost:5000", check)


def test_sidequest_serves_a_decoy_to_a_sidequest_ip():
    import base64

    decoy = {
        "kind": "decoy",
        "status": 200,
        "headers": {"Content-Type": "text/plain", "Content-Length": "999", "Transfer-Encoding": "chunked"},
        "bodyBase64": base64.b64encode(b"backup index").decode(),
    }
    requests.post("http://localhost:5000/mock/sidequest/decoys", json={"/backups.zip": decoy})

    res = requests.get(base_url_fw + "/backups.zip?x=1", headers={"X-Forwarded-For": "45.33.32.156"})
    assert res.status_code == 200
    assert res.text == "backup index"
    assert res.headers["Cache-Control"] == "no-store"
    assert res.headers["Content-Length"] == str(len("backup index"))
    assert "Transfer-Encoding" not in res.headers

    res = requests.head(base_url_fw + "/backups.zip", headers={"X-Forwarded-For": "45.33.32.156"})
    assert res.status_code == 200
    assert res.text == ""
    assert res.headers["Content-Length"] == str(len("backup index"))

    res = requests.get(base_url_fw + "/backups.zip", headers={"X-Forwarded-For": "45.33.32.157"})
    assert res.status_code == 404

    lookups = requests.get("http://localhost:5000/mock/sidequest/lookups").json()
    assert {"ipAddress": "45.33.32.156", "method": "GET", "path": "/backups.zip"} in lookups
    assert all(lookup["ipAddress"] == "45.33.32.156" for lookup in lookups)


def test_sidequest_form_submit_serves_the_next_decoy():
    import base64

    form = {"kind": "form", "continuationId": "c1", "bodyFields": ["answer"]}
    download = {"kind": "decoy", "status": 200, "headers": {}, "bodyBase64": base64.b64encode(b"download").decode()}
    requests.post("http://localhost:5000/mock/sidequest/decoys", json={"/create": form, "c1": download})

    res = requests.post(
        base_url_fw + "/create",
        data={"answer": "AB12", "dog_name": "not sent"},
        headers={"X-Forwarded-For": "45.33.32.156"},
    )
    assert res.status_code == 200
    assert res.text == "download"

    lookups = requests.get("http://localhost:5000/mock/sidequest/lookups").json()
    assert lookups[-1] == {"ipAddress": "45.33.32.156", "continuationId": "c1", "bodyFields": {"answer": "AB12"}}


def test_sidequest_form_miss_still_blocks_sql_injection_in_the_body():
    form = {"kind": "form", "continuationId": "c1", "bodyFields": ["answer"]}
    requests.post("http://localhost:5000/mock/sidequest/decoys", json={"/create": form})
    attacks_before = len(filter_on_event_type(fetch_events_from_mock("http://localhost:5000"), "detected_attack"))

    dog_name = 'Sidequest bobby", 1); -- '
    res = requests.post(
        base_url_fw + "/create",
        data={"answer": "AB12", "dog_name": dog_name},
        headers={"X-Forwarded-For": "45.33.32.156"},
    )
    assert res.status_code == 500

    time.sleep(5)  # Wait for attack to be reported
    attacks = filter_on_event_type(fetch_events_from_mock("http://localhost:5000"), "detected_attack")
    assert len(attacks) == attacks_before + 1
    assert attacks[-1]["attack"]["pathToPayload"] == ".dog_name"
    assert attacks[-1]["attack"]["payload"] == '"Sidequest bobby\\", 1); -- "'
