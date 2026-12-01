from pathlib import Path

import httpx2
import pytest
from osmira_agent.adapter import InstanceContext


@pytest.fixture
def anyio_backend():
    return "asyncio"


class FakeMediaMTX:
    """MediaMTX v1.21 API: two paths (one pulled over SRT), one reader."""

    def __init__(self) -> None:
        self.down = False
        self.auth: list[str] = []
        self.requests: list[str] = []

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        if self.down:
            raise httpx2.ConnectError("connection refused", request=request)
        self.auth.append(request.headers.get("authorization", ""))
        path = request.url.path
        self.requests.append(path)
        if path == "/v3/info":
            return httpx2.Response(200, json={"version": "v1.21.4"})
        if path == "/v3/config/global/get":
            return httpx2.Response(
                200,
                json={
                    "srt": True,
                    "srtAddress": ":8890",
                    "authInternalUsers": [{"user": "admin", "pass": "do-not-leak"}],
                },
            )
        if path == "/v3/paths/list":
            return httpx2.Response(
                200,
                json={
                    "items": [
                        {"name": "cam1", "ready": True, "source": {"type": "srtSource"}},
                        {"name": "program", "ready": True, "source": {"type": "rtmpConn"}},
                    ]
                },
            )
        if path == "/v3/paths/static-sources/get/cam1":
            return httpx2.Response(200, json={"created": "t0", "typeSpecific": {"msRTT": 1.0}})
        if path == "/v3/srtconns/list":
            return httpx2.Response(
                200, json={"items": [{"id": "r1", "state": "read", "path": "cam1"}]}
            )
        return httpx2.Response(404)


@pytest.fixture
def mediamtx() -> FakeMediaMTX:
    return FakeMediaMTX()


@pytest.fixture
def context(tmp_path: Path) -> InstanceContext:
    async def send_selection(output: int, source_id: str) -> None:
        pass

    return InstanceContext(
        instance_id="mtx",
        state_dir=tmp_path / "state" / "mtx",
        settings_dir=tmp_path,
        report_now=lambda: None,
        send_selection=send_selection,
    )
