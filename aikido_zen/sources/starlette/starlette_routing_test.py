import pytest
from unittest.mock import AsyncMock, MagicMock

from . import starlette_routing


@pytest.mark.asyncio
async def test_the_route_runs_when_the_body_cannot_be_read(monkeypatch):
    monkeypatch.setattr(
        starlette_routing,
        "extract_data_from_request",
        AsyncMock(side_effect=ValueError("Expected boundary character")),
    )
    route = AsyncMock(return_value="response")

    response = await starlette_routing.aik_route_func_wrapper(route)(MagicMock())

    route.assert_awaited_once()
    assert response == "response"
