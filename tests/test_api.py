"""The client against a real web server."""

import aiohttp
import pytest
from aiohttp import web
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.lekker import api
from custom_components.lekker.api import (
    LekkerClient,
    LekkerConnectionError,
    LekkerError,
)


@pytest.fixture
async def server(aiohttp_server, socket_enabled):
    """Return a server that misbehaves, and what it was asked for."""
    asked = []

    async def handle(request: web.Request) -> web.Response:
        asked.append(request.path)
        match request.path:
            case "/api/recipes":
                assert request.headers["Authorization"] == "Bearer lk_key"
                return web.json_response([{"id": 1}])
            case "/api/stock":
                raise web.HTTPFound("/elsewhere")
            case "/api/units":
                return web.json_response({"error": "Not today"}, status=400)
        return web.Response(body=b"x" * 200_000)

    app = web.Application()
    app.router.add_route("*", "/{path:.*}", handle)
    return await aiohttp_server(app), asked


async def test_answers(server, monkeypatch) -> None:
    """Ordinary answers work; endless ones and redirects elsewhere are refused."""
    srv, asked = server
    monkeypatch.setattr(api, "MAX_PHOTO", 100_000)
    async with aiohttp.ClientSession() as session:
        client = LekkerClient(session, str(srv.make_url("")), "lk_key")
        assert await client.recipes() == [{"id": 1}]
        with pytest.raises(LekkerError, match="Not today"):
            await client.units()
        with pytest.raises(LekkerConnectionError, match="moved"):
            await client.stock()
        assert "/elsewhere" not in asked
        with pytest.raises(LekkerConnectionError, match="too big"):
            await client.photo(1)


async def test_moves_to_https(hass, aioclient_mock) -> None:
    """A proxy's usual redirect to https is followed, and remembered."""
    aioclient_mock.get(
        "http://lekker.test/api/recipes",
        status=301,
        headers={"Location": "https://lekker.test/api/recipes"},
    )
    aioclient_mock.get("https://lekker.test/api/recipes", json=[{"id": 1}])
    session = async_get_clientsession(hass)
    client = LekkerClient(session, "http://lekker.test", "lk_key")
    assert await client.recipes() == [{"id": 1}]
    assert client.url == "https://lekker.test"
