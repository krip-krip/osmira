"""Runs a program as a child process: restarts it if it dies, on demand (new
configuration), and stops it cleanly when asked. Used by module adapters
(OsmiraCam runs osmiracam-player with it)."""

import asyncio
import logging
import os
import signal
from collections.abc import Awaitable, Callable, Sequence
from typing import Protocol

log = logging.getLogger(__name__)


class Process(Protocol):
    """What we need from asyncio.subprocess.Process (faked in tests)."""

    returncode: int | None

    async def wait(self) -> int: ...
    def send_signal(self, sig: int) -> None: ...
    def terminate(self) -> None: ...
    def kill(self) -> None: ...


Spawner = Callable[[], Awaitable[Process]]


def spawner(argv: Sequence[str]) -> Spawner:
    """Start `argv` with stdin closed: the program must never wait for keyboard input."""

    async def spawn() -> Process:
        return await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.DEVNULL)

    return spawn


class Supervisor:
    def __init__(
        self,
        spawn: Spawner,
        restart_delay_s: float,
        stop_timeout_s: float,
        name: str = "process",
    ) -> None:
        self._spawn = spawn
        self._restart_delay_s = restart_delay_s
        self._stop_timeout_s = stop_timeout_s
        self._name = name
        self._process: Process | None = None
        self._stopping = False
        self._restart_requested = False
        self._task: asyncio.Task[None] | None = None
        self.starts = 0  # number of launches, useful for tests and logs

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        if not self.running:
            self._stopping = False
            self._task = asyncio.create_task(self._run(), name=f"{self._name}-supervisor")

    async def restart(self) -> None:
        """Stop the current process; the loop starts it again at once."""
        if not self.running:
            self.start()
            return
        self._restart_requested = True
        await self._terminate()

    async def stop(self) -> None:
        self._stopping = True
        await self._terminate()
        if self._task is not None:
            await self._task

    async def _run(self) -> None:
        while not self._stopping:
            try:
                self._process = await self._spawn()
            except OSError as exc:
                log.error("cannot start %s: %s", self._name, exc)
                await asyncio.sleep(self._restart_delay_s)
                continue
            self.starts += 1
            code = await self._process.wait()
            if self._stopping:
                break
            if self._restart_requested:
                self._restart_requested = False
                log.info("%s restarted for a new configuration", self._name)
                continue
            log.warning(
                "%s exited (code %s), restarting in %.0f s", self._name, code, self._restart_delay_s
            )
            await asyncio.sleep(self._restart_delay_s)

    async def _terminate(self) -> None:
        process = self._process
        if process is None or process.returncode is not None:
            return
        if os.name == "nt":
            process.terminate()  # no SIGINT for a child process on Windows
        else:
            # SIGINT = Ctrl+C: the program releases what it holds (screen,
            # decoders...) cleanly.
            process.send_signal(signal.SIGINT)
        try:
            await asyncio.wait_for(process.wait(), self._stop_timeout_s)
        except TimeoutError:
            log.warning(
                "%s did not stop within %.0f s, killing it", self._name, self._stop_timeout_s
            )
            process.kill()
            await process.wait()
