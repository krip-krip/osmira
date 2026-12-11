"""The mediamtx adapter reads the local MediaMTX API and reports it raw."""

import httpx2
import pytest
from osmira_agent.discovery import discover

from osmira_mediamtx.adapter import MediaMtxAdapter

pytestmark = pytest.mark.anyio

CONFIG = {
    "instance": {"id": "mtx", "label": "MediaMTX"},
    "version": "sha256:v1",
    "api_url": "http://127.0.0.1:9997",
    "api_username": None,
    "api_password": None,
}


def adapter(context, mediamtx) -> MediaMtxAdapter:
    return MediaMtxAdapter(context, {}, transport=httpx2.MockTransport(mediamtx.handler))


async def test_status_carries_the_raw_answers(context, mediamtx):
    mtx = adapter(context, mediamtx)
    await mtx.apply_config(CONFIG)
    await mtx.start()

    status = await mtx.status()
    await mtx.stop()

    report = status["mediamtx"]
    assert status["config_version"] == "sha256:v1"
    assert report["reachable"] is True and report["error"] is None
    assert report["info"]["version"] == "v1.21.4"
    assert [p["name"] for p in report["paths"]] == ["cam1", "program"]
    assert list(report["static_sources"]) == ["cam1"]  # only paths pulled over SRT
    assert report["srtconns"][0]["id"] == "r1"


async def test_only_the_srt_settings_leave_the_machine(context, mediamtx):
    mtx = adapter(context, mediamtx)
    await mtx.apply_config(CONFIG)

    report = (await mtx.status())["mediamtx"]
    await mtx.stop()

    assert report["config"] == {"srt": True, "srtAddress": ":8890"}
    assert "do-not-leak" not in str(report)


async def test_unreachable_mediamtx_is_reported_not_raised(context, mediamtx):
    mediamtx.down = True
    mtx = adapter(context, mediamtx)
    await mtx.apply_config(CONFIG)

    report = (await mtx.status())["mediamtx"]
    await mtx.stop()

    assert report["reachable"] is False and "ConnectError" in report["error"]


async def test_credentials_and_address_come_from_the_core(context, mediamtx):
    seen: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(str(request.url))
        return mediamtx.handler(request)

    mtx = MediaMtxAdapter(context, {}, transport=httpx2.MockTransport(handler))
    await mtx.apply_config(
        {
            **CONFIG,
            "api_url": "http://10.0.0.5:9997/",
            "api_username": "osmira",
            "api_password": "s",
        }
    )

    await mtx.status()
    await mtx.stop()

    assert "http://10.0.0.5:9997/v3/info" in seen
    assert all(url.startswith("http://10.0.0.5:9997/v3/") for url in seen)
    assert mediamtx.auth[0].startswith("Basic ")


async def test_the_agent_finds_the_adapter():
    assert discover()["mediamtx"] is MediaMtxAdapter
