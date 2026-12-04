import sqlite3
from importlib import import_module
from unittest.mock import MagicMock, patch

import pytest

pytest.importorskip(
    "django.http", reason="Django 4.0 imports cgi, which Python 3.13 removed"
)

import django
from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.test import AsyncClient, Client, override_settings
from django.urls import path

import aikido_zen.sinks.sqlite3
from aikido_zen.context import Context, current_context, get_current_context
from aikido_zen.context.users import set_user
from aikido_zen.errors import AikidoSQLInjection
from aikido_zen.thread.thread_cache import get_cache

if not settings.configured:
    settings.configure(ALLOWED_HOSTS=["testserver"], SECRET_KEY="test")
    django.setup()

run_init_stage_module = import_module("aikido_zen.sources.django.run_init_stage")


class SqlBeforeRewriteMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        sqlite3.connect(":memory:").cursor().execute("SELECT 1")
        return self.get_response(request)


META_REWRITES = {
    "HTTP_X_REAL_IP": "REMOTE_ADDR",
    "HTTP_X_REWRITE_QUERY": "QUERY_STRING",
    "HTTP_X_REWRITE_COOKIE": "HTTP_COOKIE",
    "HTTP_X_REWRITE_USER_AGENT": "HTTP_USER_AGENT",
}


class RewriteMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        for header, key in META_REWRITES.items():
            if header in request.META:
                request.META[key] = request.META[header]
        client = request.META.get("HTTP_X_SCOPE_CLIENT")
        if client:
            request.scope["client"] = (client, 0)
        forwarded_for = request.META.get("HTTP_X_SCOPE_FORWARDED_FOR")
        if forwarded_for:
            request.scope["headers"].append(
                (b"x-forwarded-for", forwarded_for.encode())
            )
        path = request.META.get("HTTP_X_REWRITE_PATH")
        if path:
            request.META["PATH_INFO"] = request.path_info = path
        return self.get_response(request)


class SetUserMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user_id = request.GET.get("user")
        if user_id:
            set_user({"id": user_id, "name": f"User {user_id}"})
        return self.get_response(request)


def ok(request):
    return HttpResponse("ok")


def sql_view(request):
    sqlite3.connect(":memory:").cursor().execute("SELECT '" + request.GET["q"] + "'")
    return HttpResponse("ok")


def request_view(request):
    context = get_current_context()
    return JsonResponse(
        {
            "app_cookie": request.COOKIES.get("lang"),
            "zen_user_agent": context.get_user_agent(),
        }
    )


def current_context_view(request):
    context = get_current_context()
    if context is None:
        return JsonResponse({})
    user = context.user["id"] if context.user else None
    return JsonResponse(
        {"user": user, "ip": context.remote_address, "body": context.body}
    )


urlpatterns = [
    path("limited", ok),
    path("free", ok),
    path("context", current_context_view),
    path("sql", sql_view),
    path("request", request_view),
]


@pytest.fixture(autouse=True)
def run_around_tests():
    current_context.set(None)
    get_cache().reset()
    with override_settings(
        ROOT_URLCONF=__name__,
        MIDDLEWARE=[
            f"{__name__}.RewriteMiddleware",
            f"{__name__}.SetUserMiddleware",
            "aikido_zen.middleware.AikidoDjangoMiddleware",
        ],
    ):
        yield
    current_context.set(None)
    get_cache().reset()


def send_message(message):
    if message.identifier != "SHOULD_RATELIMIT":
        return {"success": False}
    route = message.request["route_metadata"]["route"]
    return {"success": True, "data": {"block": route == "/limited", "trigger": "ip"}}


def rate_limit_limited_route():
    get_cache().config.set_endpoints(
        [
            {
                "method": "GET",
                "route": "/limited",
                "forceProtectionOff": False,
                "rateLimiting": {
                    "enabled": True,
                    "maxRequests": 1,
                    "windowSizeInMS": 1000,
                },
            }
        ]
    )
    ipc = MagicMock()
    ipc.send_message.side_effect = send_message
    return patch("aikido_zen.background_process.ipc.IPCClient.get", return_value=ipc)


def test_rate_limit_applies_to_the_current_request():
    client = Client()
    with rate_limit_limited_route():
        assert client.get("/limited").status_code == 429
        assert client.get("/free").status_code == 200


def test_rate_limit_checks_the_path_and_ip_set_by_a_middleware():
    with rate_limit_limited_route():
        response = Client().get(
            "/free", HTTP_X_REWRITE_PATH="/limited", HTTP_X_REAL_IP="9.9.9.9"
        )
    assert response.status_code == 429
    assert response.content == b"You are rate limited by Zen. (Your IP: 9.9.9.9)"


def test_user_set_in_middleware_reaches_the_view():
    client = Client()
    assert client.get("/context", {"user": "1"}).json()["user"] == "1"
    assert client.get("/context", {"user": "2"}).json()["user"] == "2"


def test_blocked_user_does_not_carry_over_to_the_next_request():
    get_cache().config.blocked_uids = ["2"]
    client = Client()
    assert client.get("/free", {"user": "2"}).status_code == 403
    assert client.get("/free").status_code == 200


def test_body_is_added_to_the_context_the_middleware_used():
    response = Client().post(
        "/context?user=1", data={"name": "alice"}, content_type="application/json"
    )
    assert response.json() == {
        "user": "1",
        "ip": "127.0.0.1",
        "body": {"name": "alice"},
    }


def test_ip_set_by_a_middleware_reaches_the_view():
    response = Client().get("/context", {"user": "1"}, HTTP_X_REAL_IP="9.9.9.9")
    assert response.json() == {"user": "1", "ip": "9.9.9.9", "body": None}


def test_route_allowlist_checks_the_ip_set_by_a_middleware():
    get_cache().config.set_endpoints(
        [
            {
                "method": "GET",
                "route": "/free",
                "forceProtectionOff": False,
                "allowedIPAddresses": ["10.1.1.1"],
                "rateLimiting": {"enabled": False},
            }
        ]
    )
    client = Client()
    assert client.get("/free", HTTP_X_REAL_IP="10.1.1.1").status_code == 200
    assert client.get("/free", HTTP_X_REAL_IP="9.9.9.9").status_code == 403


def test_cookie_changed_by_a_middleware_reaches_the_view():
    client = Client()
    client.cookies["lang"] = "en"
    response = client.get("/request", HTTP_X_REWRITE_COOKIE="lang=fr")
    assert response.json()["app_cookie"] == "fr"


def test_user_agent_changed_by_a_middleware_reaches_the_checks():
    response = Client().get(
        "/request",
        HTTP_USER_AGENT="original",
        HTTP_X_REWRITE_USER_AGENT="rewritten",
    )
    assert response.json()["zen_user_agent"] == "rewritten"


def test_csrf_cookie_does_not_read_the_request_again():
    client = Client()
    client.cookies["csrftoken"] = "a" * 32
    with override_settings(
        MIDDLEWARE=["django.middleware.csrf.CsrfViewMiddleware"]
    ), patch.object(
        Context, "set_request", autospec=True, side_effect=Context.set_request
    ) as set_request:
        assert client.get("/free").status_code == 200
    assert set_request.call_count == 1


def rewrite_after_a_query():
    return override_settings(
        MIDDLEWARE=[
            f"{__name__}.SqlBeforeRewriteMiddleware",
            f"{__name__}.RewriteMiddleware",
        ]
    )


def test_query_rewritten_after_a_query_is_scanned(monkeypatch):
    monkeypatch.setenv("AIKIDO_BLOCK", "1")
    with rewrite_after_a_query(), pytest.raises(AikidoSQLInjection):
        Client().get("/sql", {"q": "alice"}, HTTP_X_REWRITE_QUERY="q=x' OR '1'='1")


def test_path_rewritten_after_a_query_decides_if_protection_is_off(monkeypatch):
    monkeypatch.setenv("AIKIDO_BLOCK", "1")
    get_cache().config.set_endpoints(
        [
            {
                "method": "*",
                "route": "/internal",
                "forceProtectionOff": True,
                "rateLimiting": {"enabled": False},
            }
        ]
    )
    with rewrite_after_a_query(), pytest.raises(AikidoSQLInjection):
        Client().get("/internal", {"q": "x' OR '1'='1"}, HTTP_X_REWRITE_PATH="/sql")


def test_previous_context_is_dropped_when_the_context_cannot_be_created():
    client = Client()
    assert client.get("/context", {"user": "1"}).json()["user"] == "1"
    with patch.object(run_init_stage_module, "_create_context", side_effect=Exception):
        assert client.get("/context").json() == {}


async def get_async(path, query_string=b"q=1", **headers):
    # AsyncClient sends an empty query string as str, ASGI servers send bytes.
    return await AsyncClient().get(path, QUERY_STRING=query_string, **headers)


@pytest.mark.asyncio
async def test_rate_limit_applies_to_the_current_request_async():
    with rate_limit_limited_route():
        assert (await get_async("/limited")).status_code == 429
        assert (await get_async("/free")).status_code == 200


@pytest.mark.asyncio
async def test_rate_limit_checks_the_ip_a_middleware_set_in_the_scope():
    with rate_limit_limited_route():
        response = await get_async("/limited", **{"x-scope-client": "9.9.9.9"})
    assert response.status_code == 429
    assert response.content == b"You are rate limited by Zen. (Your IP: 9.9.9.9)"


@pytest.mark.asyncio
async def test_user_set_in_middleware_reaches_the_view_async():
    assert (await get_async("/context", b"user=1")).json()["user"] == "1"


@pytest.mark.asyncio
@pytest.mark.parametrize("header", ["x-scope-client", "x-scope-forwarded-for"])
async def test_route_allowlist_checks_the_ip_a_middleware_set_in_the_scope(header):
    get_cache().config.set_endpoints(
        [
            {
                "method": "GET",
                "route": "/free",
                "forceProtectionOff": False,
                "allowedIPAddresses": ["10.1.1.1"],
                "rateLimiting": {"enabled": False},
            }
        ]
    )
    assert (await get_async("/free", **{header: "10.1.1.1"})).status_code == 200
    assert (await get_async("/free", **{header: "9.9.9.9"})).status_code == 403
