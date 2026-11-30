import asyncio
from pathlib import Path

import pytest
from osmira_agent.settings import Settings
from osmira_agent.store import NodeConfigStore

from osmiracam import settings as cam_settings
from osmiracam.adapter import OsmiraCamAdapter
from osmiracam.settings import PlayerSettings

STATION = "panelTest"  # node id and instance id in these tests


@pytest.fixture
def anyio_backend():
    return "asyncio"


def core_config(sources: list[tuple[str, int, bool]], version: str = "sha256:v1") -> dict:
    """Configuration of the OsmiraCam instance as the Core sends it (inside the
    node configuration): sources = [(id, position, view), ...]."""
    return {
        "instance": {"id": STATION, "label": "Cadreur 1", "outputs": 1},
        "version": version,
        "sources": [
            {
                "id": source_id,
                "label": source_id.upper(),
                "position": position,
                "rights": {"decode": True, "view": view, "control": False},
                "media": {
                    "srt_url": f"srt://192.168.104.253:8890?mode=caller&streamid=read:{source_id}",
                    "latency_ms": 20,
                    "codec": "hevc",
                    "width": 1920,
                    "height": 1080,
                    "fps": 50,
                },
            }
            for source_id, position, view in sources
        ],
    }


# Local settings of OsmiraCam in the tests (the [osmiracam] table of agent.toml).
MODULE_SETTINGS = {
    "player": {
        "binary": "osmiracam-player",
        "restart_delay_s": 0.01,
        "stop_timeout_s": 0.2,
        "select_retry_s": 1.0,
        "general": {"hdmi_mode": "1920x1080@50"},
    }
}


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Agent settings with OsmiraCam on the node."""
    return Settings(
        core_url="http://core.test",
        node_id=STATION,
        state_dir=tmp_path / "state",
        settings_dir=tmp_path,
        poll_interval_s=0.01,
        events_retry_s=0.01,
        status_interval_s=0.01,
        restart_delay_s=0.01,
        modules={"osmiracam": MODULE_SETTINGS},
    )


@pytest.fixture
def player_settings(tmp_path: Path) -> PlayerSettings:
    return cam_settings.load(MODULE_SETTINGS, tmp_path, tmp_path / "state" / STATION).player


def instance_dir(settings: Settings) -> Path:
    return settings.state_dir / STATION


def conf_path(settings: Settings) -> Path:
    """osmiracam-player.conf of the instance."""
    return instance_dir(settings) / "osmiracam-player.conf"


def node_config(data: dict) -> dict:
    """The node configuration carrying one instance configuration."""
    return {
        "node": {"id": STATION, "label": "Pi 1"},
        "version": data["version"],
        "instances": [
            {"id": STATION, "module": "osmiracam", "version": data["version"], "config": data}
        ],
    }


def node_state(data: dict) -> dict:
    """A "state" event of the node from the instance's view of it
    (config_version, selections, sources)."""
    state = {
        "config_version": data.get("config_version"),
        "instances": {STATION: {"selections": data.get("selections", [])}},
    }
    if "sources" in data:  # absent: a Core older than tally and UMD
        state["sources"] = data["sources"]
    return state


def instance_status(status: dict) -> dict:
    """What the OsmiraCam instance reports in the node status."""
    [instance] = [i for i in status["instances"] if i["id"] == STATION]
    return instance["status"]


def save_config(settings: Settings, data: dict) -> None:
    """Store an instance configuration as the agent keeps it (a node configuration)."""
    NodeConfigStore(settings.state_dir).save(node_config(data))


def stored_version(settings: Settings) -> str:
    stored = NodeConfigStore(settings.state_dir).load()
    assert stored is not None
    return stored["version"]


def adapter_with(spawn, player_http, pilot=None) -> type[OsmiraCamAdapter]:
    """OsmiraCamAdapter with a fake player process, a fake player API and an
    optional pilot (fake gamepad, fake cameras)."""

    class TestAdapter(OsmiraCamAdapter):
        def __init__(self, context, module_settings):
            super().__init__(
                context, module_settings, spawn=spawn, player_http=player_http, pilot=pilot
            )

    return TestAdapter


def cam(agent):
    """The OsmiraCam instance the agent runs."""
    adapter = agent.instances[STATION].adapter
    assert adapter is not None, "instance not running"
    return adapter.instance


class FakeProcess:
    """Stands for a running player. Ends on SIGINT unless told to ignore it."""

    def __init__(self, ignore_sigint: bool = False) -> None:
        self.returncode: int | None = None
        self.signals: list[int] = []
        self.killed = False
        self._ignore_sigint = ignore_sigint
        self._done = asyncio.Event()

    async def wait(self) -> int:
        await self._done.wait()
        assert self.returncode is not None
        return self.returncode

    def send_signal(self, sig: int) -> None:
        self.signals.append(sig)
        if not self._ignore_sigint:
            self.exit(0)

    def kill(self) -> None:
        self.killed = True
        self.exit(-9)

    def exit(self, code: int) -> None:
        """Simulate player ending on its own (crash, or clean exit)."""
        if self.returncode is None:
            self.returncode = code
            self._done.set()


class FakeSpawner:
    def __init__(self, ignore_sigint: bool = False) -> None:
        self.processes: list[FakeProcess] = []
        self._ignore_sigint = ignore_sigint

    async def __call__(self) -> FakeProcess:
        process = FakeProcess(self._ignore_sigint)
        self.processes.append(process)
        return process


async def until(condition, timeout: float = 2.0) -> None:
    """Wait for a condition set by background tasks."""
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.005)
