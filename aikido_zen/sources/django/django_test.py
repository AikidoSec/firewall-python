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

from aikido_zen.context import current_context, get_current_context
from aikido_zen.context.users import set_user
from aikido_zen.thread.thread_cache import get_cache

if not settings.configured:
    settings.configure(ALLOWED_HOSTS=["testserver"])
    django.setup()

run_init_stage_module = import_module("aikido_zen.sources.django.run_init_stage")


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


def current_context_view(request):
    context = get_current_context()
    if context is None:
        return JsonResponse({})
    user = context.user["id"] if context.user else None
    return JsonResponse({"user": user, "body": context.body})


urlpatterns = [
    path("limited", ok),
    path("free", ok),
    path("context", current_context_view),
]


@pytest.fixture(autouse=True)
def run_around_tests():
    current_context.set(None)
    get_cache().reset()
    with override_settings(
        ROOT_URLCONF=__name__,
        MIDDLEWARE=[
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
    get_cache().config.endpoints = [
        {
            "method": "GET",
            "route": "/limited",
            "forceProtectionOff": False,
            "rateLimiting": {"enabled": True, "maxRequests": 1, "windowSizeInMS": 1000},
        }
    ]
    ipc = MagicMock()
    ipc.send_message.side_effect = send_message
    return patch("aikido_zen.background_process.ipc.IPCClient.get", return_value=ipc)


def test_rate_limit_applies_to_the_current_request():
    client = Client()
    with rate_limit_limited_route():
        assert client.get("/limited").status_code == 429
        assert client.get("/free").status_code == 200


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
    assert response.json() == {"user": "1", "body": {"name": "alice"}}


def test_previous_context_is_dropped_when_the_context_cannot_be_created():
    client = Client()
    assert client.get("/context", {"user": "1"}).json()["user"] == "1"
    with patch.object(run_init_stage_module, "_create_context", side_effect=Exception):
        assert client.get("/context").json() == {}


async def get_async(path, query_string=b"q=1"):
    # AsyncClient sends an empty query string as str, ASGI servers send bytes.
    return await AsyncClient().get(path, QUERY_STRING=query_string)


@pytest.mark.asyncio
async def test_rate_limit_applies_to_the_current_request_async():
    with rate_limit_limited_route():
        assert (await get_async("/limited")).status_code == 429
        assert (await get_async("/free")).status_code == 200


@pytest.mark.asyncio
async def test_user_set_in_middleware_reaches_the_view_async():
    assert (await get_async("/context", b"user=1")).json()["user"] == "1"
