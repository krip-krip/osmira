import asyncio
import os
from pathlib import Path

import pytest

from osmira_agent.settings import Settings


@pytest.fixture
def anyio_backend():
    return "asyncio"


def core_config(sources: list[tuple[str, int, bool]], version: str = "sha256:v1") -> dict:
    """Station configuration as sent by OsmiraCore today (ADR 0019 step 4 will
    change it): sources = [(id, position, view), ...]."""
    return {
        "station": {"id": "panelTest", "label": "Cadreur 1", "max_decoders": 4, "outputs": 1},
        "version": version,
        "sources": [
            {
                "id": source_id,
                "label": source_id.upper(),
                "position": position,
                "rights": {"decode": True, "view": view, "control": False},
                "media": {"srt_url": f"srt://mtx:8890?streamid=read:{source_id}"},
            }
            for source_id, position, view in sources
        ],
    }


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        core_url="http://core.test",
        node_id="panelTest",
        state_dir=tmp_path / "state",
        settings_dir=tmp_path,
        poll_interval_s=0.01,
        events_retry_s=0.01,
        status_interval_s=0.01,
        restart_delay_s=0.01,
        modules={"fake": {"answer": 42}},
    )


class FakeProcess:
    """Stands for a running program. Ends when asked to stop (SIGINT on
    Linux, terminate() on Windows) unless told to ignore it."""

    def __init__(self, ignore_stop: bool = False) -> None:
        self.returncode: int | None = None
        self.signals: list[int] = []
        self.terminated = False
        self.killed = False
        self._ignore_stop = ignore_stop
        self._done = asyncio.Event()

    async def wait(self) -> int:
        await self._done.wait()
        assert self.returncode is not None
        return self.returncode

    def send_signal(self, sig: int) -> None:
        self.signals.append(sig)
        if not self._ignore_stop:
            self.exit(0)

    def terminate(self) -> None:
        self.terminated = True
        if not self._ignore_stop:
            self.exit(0)

    def kill(self) -> None:
        self.killed = True
        self.exit(-9)

    def exit(self, code: int) -> None:
        """Simulate the program ending on its own (crash, or clean exit)."""
        if self.returncode is None:
            self.returncode = code
            self._done.set()

    @property
    def asked_to_stop(self) -> bool:
        return bool(self.signals) if os.name != "nt" else self.terminated


class FakeSpawner:
    def __init__(self, ignore_stop: bool = False) -> None:
        self.processes: list[FakeProcess] = []
        self._ignore_stop = ignore_stop

    async def __call__(self) -> FakeProcess:
        process = FakeProcess(self._ignore_stop)
        self.processes.append(process)
        return process


async def until(condition, timeout: float = 2.0) -> None:
    """Wait for a condition set by background tasks."""
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.005)


def node_config(sources: list[tuple[str, int, bool]], version: str = "sha256:v1") -> dict:
    """Configuration of node panelTest as the Core sends it: one OsmiraCam
    instance, panelTest, whose configuration is core_config(sources)."""
    instance = core_config(sources, version)
    instance["instance"] = instance.pop("station")
    return {
        "node": {"id": "panelTest", "label": "Pi 1"},
        "version": version,
        "instances": [
            {"id": "panelTest", "module": "osmiracam", "version": version, "config": instance}
        ],
    }
