"""Fake input module: emits the events a test gives it, records the feedback."""

import asyncio

from osmiracam_agent.control.inputs import register
from osmiracam_agent.control.inputs.base import Emit, Indicator, InputEvent, InputModule, Pulse


@register
class FakeInput(InputModule):
    name = "fake"
    label = "Fake input (tests)"

    def __init__(self) -> None:
        self._queue: asyncio.Queue[InputEvent] = asyncio.Queue()
        self.indicators: list[tuple[str, Indicator]] = []
        self.pulses: list[tuple[str, Pulse]] = []

    def send(self, *events: InputEvent) -> None:
        for event in events:
            self._queue.put_nowait(event)

    async def run(self, emit: Emit) -> None:
        while True:
            await emit(await self._queue.get())

    def set_indicator(self, source: str, indicator: Indicator) -> None:
        self.indicators.append((source, indicator))

    def pulse(self, source: str, pulse: Pulse) -> None:
        self.pulses.append((source, pulse))
