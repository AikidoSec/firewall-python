import base64
import time
from urllib.parse import urlsplit

import requests

from .check_events_from_mock import fetch_events_from_mock, filter_on_event_type

MOCK_URL = "http://localhost:5000"
SIDEQUEST_IP = {"X-Forwarded-For": "45.33.32.156"}
FORM = {"kind": "form", "continuationId": "c1", "bodyFields": ["answer"]}


def set_decoys(decoys):
    requests.post(MOCK_URL + "/mock/sidequest/decoys", json=decoys)


def get_lookups():
    return requests.get(MOCK_URL + "/mock/sidequest/lookups").json()


def check_decoy_is_served(origin):
    decoy = {
        "kind": "decoy",
        "status": 200,
        "headers": {"Content-Type": "text/plain", "Content-Length": "999", "Transfer-Encoding": "chunked"},
        "bodyBase64": base64.b64encode(b"backup index").decode(),
    }
    set_decoys({"/backups.zip": decoy})

    res = requests.get(origin + "/backups.zip?x=1", headers=SIDEQUEST_IP)
    assert res.status_code == 200
    assert res.text == "backup index"
    assert res.headers["Cache-Control"] == "no-store"
    assert res.headers["Content-Length"] == str(len("backup index"))
    assert "Transfer-Encoding" not in res.headers

    res = requests.head(origin + "/backups.zip", headers=SIDEQUEST_IP)
    assert res.status_code == 200
    assert res.headers["Content-Length"] == str(len("backup index"))

    res = requests.get(origin + "/backups.zip", headers={"X-Forwarded-For": "45.33.32.157"})
    assert res.status_code == 404

    lookups = get_lookups()
    assert {"ipAddress": "45.33.32.156", "method": "GET", "path": "/backups.zip"} in lookups
    assert all(lookup["ipAddress"] == "45.33.32.156" for lookup in lookups)


def check_form_submit_serves_the_next_decoy(post_url):
    download = {"kind": "decoy", "status": 200, "headers": {}, "bodyBase64": base64.b64encode(b"download").decode()}
    set_decoys({urlsplit(post_url).path: FORM, "c1": download})

    res = requests.post(post_url, data={"answer": "AB12", "dog_name": "not sent"}, headers=SIDEQUEST_IP)
    assert res.status_code == 200
    assert res.text == "download"
    assert get_lookups()[-1] == {"ipAddress": "45.33.32.156", "continuationId": "c1", "bodyFields": {"answer": "AB12"}}


def check_form_miss_still_blocks_sql_injection(post_url, dog_name):
    set_decoys({urlsplit(post_url).path: FORM})
    attacks_before = len(filter_on_event_type(fetch_events_from_mock(MOCK_URL), "detected_attack"))

    res = requests.post(post_url, data={"answer": "AB12", "dog_name": dog_name}, headers=SIDEQUEST_IP)
    assert res.status_code == 500

    time.sleep(5)  # Wait for attack to be reported
    attacks = filter_on_event_type(fetch_events_from_mock(MOCK_URL), "detected_attack")
    assert len(attacks) == attacks_before + 1
    assert get_lookups()[-1]["continuationId"] == "c1"
    return attacks[-1]["attack"]
