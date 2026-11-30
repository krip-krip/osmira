"""Fake camera: records what it receives. For tests and demonstrations."""

import asyncio
from dataclasses import dataclass
from typing import ClassVar

from osmiracam_agent.control.drivers import register
from osmiracam_agent.control.drivers.base import (
    CameraDriver,
    CameraError,
    Capabilities,
    ControlParams,
    OptionSpec,
)


@dataclass(frozen=True)
class Sent:
    at: float  # loop time
    command: str  # "pan_tilt", "zoom", "focus", "preset_recall", "preset_store", "autofocus"
    args: tuple[object, ...]


@register
class FakeCamera(CameraDriver):
    name = "fake"
    label = "Fake camera (tests)"
    capabilities = Capabilities(pan_tilt=True, zoom=True, focus=True, autofocus=True, presets=100)
    options: ClassVar[tuple[OptionSpec, ...]] = (
        OptionSpec("fail", "int", "Commands to refuse first", default=0),
    )
    min_interval_s = 0.02
    retry_s = 0.02

    def __init__(self, params: ControlParams) -> None:
        super().__init__(params)
        self.sent: list[Sent] = []
        self.fail = int(params.options.get("fail", 0))  # next commands to refuse

    def commands(self, name: str | None = None) -> list[tuple[object, ...]]:
        """Arguments of the commands received, optionally of one kind only."""
        return [s.args for s in self.sent if name is None or s.command == name]

    async def _record(self, command: str, *args: object) -> None:
        if self.fail > 0:
            self.fail -= 1
            raise CameraError(f"fake camera refused {command}")
        self.sent.append(Sent(asyncio.get_running_loop().time(), command, args))

    async def _send_pan_tilt(self, pan: float, tilt: float) -> None:
        await self._record("pan_tilt", pan, tilt)

    async def _send_zoom(self, speed: float) -> None:
        await self._record("zoom", speed)

    async def _send_focus(self, speed: float) -> None:
        await self._record("focus", speed)

    async def _send_preset_recall(self, number: int) -> None:
        await self._record("preset_recall", number)

    async def _send_preset_store(self, number: int) -> None:
        await self._record("preset_store", number)

    async def _send_autofocus(self, on: bool) -> None:
        await self._record("autofocus", on)
