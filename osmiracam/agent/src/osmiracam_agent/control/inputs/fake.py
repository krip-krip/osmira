"""Fake input module: emits the events a test gives it."""

import asyncio

from osmiracam_agent.control.inputs import register
from osmiracam_agent.control.inputs.base import Emit, InputEvent, InputModule


@register
class FakeInput(InputModule):
    name = "fake"
    label = "Fake input (tests)"

    def __init__(self) -> None:
        self._queue: asyncio.Queue[InputEvent] = asyncio.Queue()

    def send(self, *events: InputEvent) -> None:
        for event in events:
            self._queue.put_nowait(event)

    async def run(self, emit: Emit) -> None:
        while True:
            await emit(await self._queue.get())
