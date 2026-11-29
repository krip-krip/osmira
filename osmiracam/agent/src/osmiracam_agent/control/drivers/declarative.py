"""Engine of the declarative drivers (ADR 0018): sends what a definition describes.

The definition comes from the Core in the control block (`definition`); it
is checked by definition.parse() when the driver is created. The base
(CameraDriver) keeps what is the same for every brand: rate limit, stop
first, retries, error reporting.
"""

import logging
import time
from typing import Any

import httpx2

from osmiracam_agent.control.drivers.base import (
    CameraDriver,
    CameraError,
    Capabilities,
    ControlParams,
)
from osmiracam_agent.control.drivers.definition import Command, Definition, parse

log = logging.getLogger(__name__)

ENGINE = "http"
ENGINE_VERSION = 1  # announced in the catalog: the Core warns about older agents


class DeclarativeDriver(CameraDriver):
    def __init__(
        self, params: ControlParams, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        if params.definition is None:
            raise ValueError("declarative driver without a definition")
        self.definition: Definition = parse(params.definition)  # ValueError if invalid
        if not params.host:
            raise ValueError(f"{self.definition.name}: the camera address (host) is missing")
        super().__init__(params)
        d = self.definition
        # Per instance: each definition is its own "driver".
        self.name = d.name  # type: ignore[misc]
        self.label = d.label  # type: ignore[misc]
        self.capabilities = Capabilities(  # type: ignore[misc]
            pan_tilt=True,
            zoom="zoom" in d.commands,
            focus="focus" in d.commands,
            autofocus="autofocus" in d.commands,
            presets=d.presets,
        )
        self.min_interval_s = d.transport.min_interval_ms / 1000
        auth: httpx2.Auth | None = None
        if params.username and d.transport.auth != "none":
            password = params.password or ""
            if d.transport.auth == "basic":
                auth = httpx2.BasicAuth(params.username, password)
            else:
                auth = httpx2.DigestAuth(params.username, password)
        connection: dict[str, Any] = {}
        if not d.transport.keep_alive:  # cameras that close every connection
            connection = {
                "limits": httpx2.Limits(max_keepalive_connections=0),
                "headers": {"Connection": "close"},
            }
        self._http = httpx2.AsyncClient(
            base_url=f"http://{params.host}:{params.port or d.transport.port}",
            timeout=d.transport.timeout_ms / 1000,
            auth=auth,
            trust_env=False,  # never through a proxy towards the cameras
            transport=transport,
            **connection,
        )

    async def _run_command(self, name: str, **values: float | int | bool) -> str:
        command = self.definition.commands.get(name)
        if command is None:
            raise CameraError(f"{name.replace('_', ' ')} not supported by this driver")
        try:
            request = self._request(command, values)
        except ValueError as exc:  # e.g. preset out of range
            raise CameraError(f"{name}: {exc}") from None
        started = time.monotonic()
        try:
            response = await self._http.send(request)
        except httpx2.TimeoutException:
            raise CameraError(f"{name}: no answer (timeout)") from None
        except httpx2.HTTPError as exc:
            raise CameraError(f"{name}: camera unreachable ({exc.__class__.__name__})") from exc
        log.debug(
            "%s %s %s: %s in %.0f ms",
            self.params.host,
            name,
            request.url,
            response.status_code,
            (time.monotonic() - started) * 1000,
        )
        if response.status_code == 401:
            raise CameraError(f"{name}: authentication refused (check username, password, auth)")
        if response.status_code not in self.definition.ok_status:
            raise CameraError(f"{name}: HTTP {response.status_code}")
        answer = response.text.strip()
        rule = self.definition.error
        if rule is not None:
            message = rule.message(answer)
            if message is not None:
                raise CameraError(f"{name}: {message} ({answer[:80]})")
        return answer

    def _request(self, command: Command, values: dict[str, float | int | bool]) -> httpx2.Request:
        encodings = self.definition.encodings
        path = command.path.render(values, encodings)
        params = [(key, t.render(values, encodings)) for key, t in command.query]
        content = command.body.render(values, encodings) if command.body else None
        headers = {"Content-Type": command.content_type} if command.content_type else None
        return self._http.build_request(
            command.method, path, params=params, content=content, headers=headers
        )

    async def _send_pan_tilt(self, pan: float, tilt: float) -> None:
        await self._run_command("pan_tilt", pan=pan, tilt=tilt)

    async def _send_zoom(self, speed: float) -> None:
        await self._run_command("zoom", speed=speed)

    async def _send_focus(self, speed: float) -> None:
        await self._run_command("focus", speed=speed)

    async def _send_preset_recall(self, number: int) -> None:
        await self._run_command("preset_recall", number=number)

    async def _send_preset_store(self, number: int) -> None:
        await self._run_command("preset_store", number=number)

    async def _send_autofocus(self, on: bool) -> None:
        await self._run_command("autofocus", on=on)

    async def _send_stop(self) -> None:
        if "stop" in self.definition.commands:
            await self._run_command("stop")
        else:
            await super()._send_stop()

    async def close(self, timeout: float = 2.0, stop: bool = True) -> None:
        await super().close(timeout, stop)
        await self._http.aclose()
