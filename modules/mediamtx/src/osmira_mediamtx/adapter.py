"""Adapter of the mediamtx module for the Osmira agent (ADR 0019).

A MediaMTX server whose Core reads it "through an agent": the agent of the
MediaMTX machine reads the local API at each status and sends the answers to
the Core, which turns them into SRT statistics (ADR 0010). The agent opens
the connection, so the Core may be far (VPS) and the API may stay local.

It also keeps the pulled paths the Core asks for (ADR 0027, `pulled.py`):
added through the API, added again when a restart or an edit of mediamtx.yml
removed them. Any other path is never changed. stop() removes nothing: the
video goes on while the agent is stopped or updated.
"""

import asyncio
from typing import Any, ClassVar

import httpx2
from osmira_agent.adapter import Event, InstanceContext

from osmira_mediamtx import __version__, reader
from osmira_mediamtx.pulled import PulledPaths, wanted_from_config

DEFAULT_API_URL = "http://127.0.0.1:9997"


class MediaMtxAdapter:
    module: ClassVar[str] = "mediamtx"
    version: ClassVar[str] = __version__
    # The node reports the CPU and memory of MediaMTX under this name.
    processes: ClassVar[dict[str, str]] = {"mediamtx": "mediamtx"}

    def __init__(
        self,
        context: InstanceContext,
        module_settings: dict[str, Any],
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        """`transport`: a fake MediaMTX in tests."""
        self._context = context
        self._transport = transport
        self._http: httpx2.AsyncClient | None = None
        self._version: str | None = None
        self._pulled = PulledPaths(context.state_dir)
        self._pulled_lock = asyncio.Lock()
        self._started = False

    @staticmethod
    def catalog() -> dict[str, Any]:
        return {}

    async def apply_config(self, config: dict[str, Any]) -> None:
        """API address and credentials, as the Core gives them."""
        username = config.get("api_username")
        client = httpx2.AsyncClient(
            base_url=str(config.get("api_url") or DEFAULT_API_URL).rstrip("/"),
            auth=(username, config.get("api_password") or "") if username else None,
            timeout=reader.TIMEOUT_S,
            trust_env=False,  # a local API: never through an HTTP proxy
            transport=self._transport,
        )
        old, self._http = self._http, client
        self._version = config.get("version")
        if old is not None:
            await old.aclose()
        wanted = wanted_from_config(config.get("pulled_paths"))
        if wanted != self._pulled.wanted:
            self._pulled.wanted = wanted
            if self._started:  # apply now, not at the next status
                await self._reconcile()
                self._context.report_now()

    async def start(self) -> None:
        self._started = True

    async def handle_event(self, event: Event) -> None:
        pass  # tally, UMD, selections: not for a media server

    async def status(self) -> dict[str, Any]:
        result: dict[str, Any] = {"config_version": self._version}
        if self._http is not None:
            result.update(await self._reconcile())
            result["mediamtx"] = await reader.read(self._http)
        return result

    async def _reconcile(self) -> dict[str, Any]:
        if self._http is None:
            return {}
        async with self._pulled_lock:
            return await self._pulled.reconcile(self._http)

    async def stop(self) -> None:
        self._started = False
        if self._http is not None:
            await self._http.aclose()
            self._http = None
