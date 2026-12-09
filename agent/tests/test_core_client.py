import httpx2
import pytest
from conftest import node_config

from osmira_agent.core_client import (
    CoreClient,
    CoreEvent,
    CoreRefused,
    CoreUnavailable,
    CoreUnknownNode,
    parse_sse,
)

pytestmark = pytest.mark.anyio


def client_with(handler) -> CoreClient:
    http = httpx2.AsyncClient(base_url="http://core.test", transport=httpx2.MockTransport(handler))
    return CoreClient(http, "panelTest")


async def test_fetch_config():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx2.Response(200, json=node_config([("cam1", 1, True)]))

    data = await client_with(handler).fetch_config(None)

    assert data["version"] == "sha256:v1"
    assert data["instances"][0]["id"] == "panelTest"
    assert seen[0].url.path == "/api/nodes/panelTest/config"
    assert "if-none-match" not in seen[0].headers


async def test_announce_tells_label_hostname_and_hardware():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx2.Response(201, json={})

    created = await client_with(handler).announce("Pi", "paneltest", {"model": "m"})

    assert created is True
    assert seen[0].url.path == "/api/nodes/panelTest/announce"
    assert seen[0].read() == b'{"label":"Pi","hostname":"paneltest","hardware":{"model":"m"}}'


async def test_announce_refused_gives_the_reason():
    def handler(request):
        return httpx2.Response(409, json={"detail": "label 'Pi' is already used by another node"})

    with pytest.raises(CoreRefused, match="already used by another node"):
        await client_with(handler).announce("Pi", "h", {})


async def test_unknown_node_is_told_apart():
    def handler(request):
        return httpx2.Response(404, json={"detail": "node 'panelTest' not found"})

    with pytest.raises(CoreUnknownNode):
        await client_with(handler).fetch_config(None)


async def test_unchanged_config_returns_none():
    def handler(request):
        assert request.headers["if-none-match"] == '"sha256:v1"'
        return httpx2.Response(304)

    assert await client_with(handler).fetch_config("sha256:v1") is None


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: httpx2.Response(404, json={"detail": "station 'panelTest' not found"}),
        lambda r: httpx2.Response(500),
        lambda r: httpx2.Response(200, text="not json"),
    ],
)
async def test_bad_answers_raise(handler):
    with pytest.raises(CoreUnavailable):
        await client_with(handler).fetch_config(None)


async def test_unreachable_core_raises():
    def handler(request):
        raise httpx2.ConnectError("connection refused")

    with pytest.raises(CoreUnavailable):
        await client_with(handler).fetch_config(None)


async def lines(*items):
    for item in items:
        yield item


async def collect(iterator):
    return [event async for event in iterator]


async def test_parse_sse_events_and_comments():
    events = await collect(
        parse_sse(
            lines(
                "event: state",
                'data: {"config_version": "sha256:v1", "selections": []}',
                "",
                ": ping",
                "",
                "event: select",
                'data: {"output": 1, "source_id": "cam2"}',
                "",
                "event: broken",
                "data: not json",
                "",
            )
        )
    )

    assert events == [
        CoreEvent("state", {"config_version": "sha256:v1", "selections": []}),
        CoreEvent("select", {"output": 1, "source_id": "cam2"}),
    ]


async def test_event_stream():
    body = b'event: select\ndata: {"output": 1, "source_id": "cam1"}\n\n: ping\n\n'

    def handler(request):
        assert request.url.path == "/api/nodes/panelTest/events"
        return httpx2.Response(200, content=body, headers={"Content-Type": "text/event-stream"})

    events = await collect(client_with(handler).events())

    assert events == [CoreEvent("select", {"output": 1, "source_id": "cam1"})]


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: httpx2.Response(404, json={"detail": "station 'panelTest' not found"}),
        lambda r: (_ for _ in ()).throw(httpx2.ConnectError("connection refused")),
    ],
)
async def test_event_stream_errors_raise(handler):
    with pytest.raises(CoreUnavailable):
        await collect(client_with(handler).events())
