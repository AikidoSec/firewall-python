from types import SimpleNamespace

import aikido_zen.sources.functions.sidequest as sidequest
from aikido_zen.thread.thread_cache import get_cache


def fake_sidequest(monkeypatch, ips):
    lookups = []
    answers = []

    def post(url, json, headers, timeout):
        lookups.append(json if url.endswith("/response") else {"submit": json})
        data = answers.pop(0)
        return SimpleNamespace(status_code=200 if data else 204, json=lambda: data)

    monkeypatch.setenv("AIKIDO_TOKEN", "AIK_test")
    monkeypatch.setattr(sidequest.requests, "post", post)
    get_cache().apply_sidequest(
        {
            "ips": ips,
            "settings": {
                "responseTimeoutMs": 500,
                "maxBodySizeBytes": 4096,
                "maxInflightRequests": 2,
            },
        }
    )
    return lookups, answers
