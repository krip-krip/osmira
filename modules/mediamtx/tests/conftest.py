import copy
import json
from pathlib import Path
from urllib.parse import unquote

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
        # The paths of mediamtx.yml, and the live path configuration (the file's,
        # changed by the API calls below).
        self.file: dict[str, dict] = {
            "cam1": {"name": "cam1", "source": "srt://10.0.0.51:2020", "sourceOnDemand": False},
            "program": {"name": "program", "source": "publisher", "sourceOnDemand": False},
        }
        self.config_paths: dict[str, dict] = copy.deepcopy(self.file)
        self.writes: list[tuple[str, str]] = []  # (method, path) of every change asked
        self.refuse: set[str] = set()  # path names whose changes fail (HTTP 500)

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        if self.down:
            raise httpx2.ConnectError("connection refused", request=request)
        self.auth.append(request.headers.get("authorization", ""))
        path = request.url.path
        self.requests.append(path)
        if request.method != "GET":
            return self._write(request, path)
        if path == "/v3/config/paths/list":
            return httpx2.Response(200, json={"items": list(self.config_paths.values())})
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

    def _write(self, request: httpx2.Request, path: str) -> httpx2.Response:
        self.writes.append((request.method, path))
        prefix, _, name = path.rpartition("/")
        name = unquote(name)
        if name in self.refuse:
            return httpx2.Response(500, json={"error": "refused by the test"})
        if request.method == "POST" and prefix == "/v3/config/paths/add":
            if name in self.config_paths:
                return httpx2.Response(400, json={"error": "path already exists"})
            self.config_paths[name] = {"name": name, **json.loads(request.content)}
            return httpx2.Response(200)
        if request.method == "POST" and prefix == "/v3/config/paths/replace":
            if name not in self.config_paths:
                return httpx2.Response(404, json={"error": "path not found"})
            self.config_paths[name] = {"name": name, **json.loads(request.content)}
            return httpx2.Response(200)
        if request.method == "DELETE" and prefix == "/v3/config/paths/delete":
            if self.config_paths.pop(name, None) is None:
                return httpx2.Response(404, json={"error": "path not found"})
            return httpx2.Response(200)
        if request.method == "PATCH" and name in self.config_paths:
            self.config_paths[name].update(json.loads(request.content))
            return httpx2.Response(200)
        return httpx2.Response(404)

    def reload_file(self) -> None:
        """An edit of mediamtx.yml (or a restart): every path added by the API is gone."""
        self.config_paths = copy.deepcopy(self.file)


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
