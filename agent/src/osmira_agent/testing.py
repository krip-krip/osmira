"""A fake module adapter, for the tests of the agent and of modules (no
hardware, no module installed)."""

from typing import Any, ClassVar

from osmira_agent.adapter import Event, InstanceContext


class FakeAdapter:
    """Records what the agent asks; can be told to fail."""

    module: ClassVar[str] = "fake"
    version: ClassVar[str] = "0"
    processes: ClassVar[dict[str, str]] = {}
    created: ClassVar[list["FakeAdapter"]] = []
    # Name of the call that raises (e.g. "apply_config"), for every new adapter.
    fail_on: ClassVar[str | None] = None

    def __init__(self, context: InstanceContext, settings: dict[str, Any]) -> None:
        self.context = context
        self.settings = settings
        self.configs: list[dict[str, Any]] = []
        self.events: list[Event] = []
        self.started = False
        self.stopped = False
        self.extra_status: dict[str, Any] = {}
        FakeAdapter.created.append(self)
        self._maybe_fail("__init__")

    @staticmethod
    def catalog() -> dict[str, Any]:
        return {"fake": True}

    def _maybe_fail(self, call: str) -> None:
        if FakeAdapter.fail_on == call:
            raise RuntimeError(f"{call} failed on purpose")

    async def apply_config(self, config: dict[str, Any]) -> None:
        self._maybe_fail("apply_config")
        self.configs.append(config)

    async def start(self) -> None:
        self._maybe_fail("start")
        self.started = True

    async def handle_event(self, event: Event) -> None:
        self._maybe_fail("handle_event")
        self.events.append(event)

    async def status(self) -> dict[str, Any]:
        self._maybe_fail("status")
        return {"fake_instance": self.context.instance_id, **self.extra_status}

    async def stop(self) -> None:
        self.stopped = True
