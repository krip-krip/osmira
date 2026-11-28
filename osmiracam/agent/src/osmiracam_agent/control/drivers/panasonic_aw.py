"""Panasonic AW PTZ cameras (AW-UE150, AW-HE145...) over HTTP CGI.

Protocol: docs/PTZ_manuals/AW-UE150HE145_InterfaceSpecification_E.pdf.
- GET /cgi-bin/aw_ptz?cmd=%23<command>&res=1, answer 200 with an echo
  ("pTS5050", "zS50", "s00"...) or an error "eR1:" (unsupported command),
  "eR2:" (busy, standby), "eR3:" (value out of range);
- speeds 01..99, 50 = stop: #PTS[pan][tilt] (pan 01 = left, tilt 01 = down),
  #Z (01 = wide), #F (01 = near);
- presets #R / #M, 00 = preset 1 ... 99 = preset 100; #D1 focus auto/manual;
- at least 40 ms between two commands; no keep-alive (one connection each).
"""

import logging
import time

import httpx2

from osmiracam_agent.control.drivers import register
from osmiracam_agent.control.drivers.base import (
    CameraDriver,
    CameraError,
    Capabilities,
    ControlParams,
    OptionSpec,
)

log = logging.getLogger(__name__)

PRESETS = 100
_ERRORS = {
    "1": "command not supported by the camera",
    "2": "camera busy or in standby",
    "3": "value out of range",
}


def speed_code(value: float) -> str:
    """-1..1 to the camera's 01..99 (50 = stop)."""
    return f"{50 + round(max(-1.0, min(1.0, value)) * 49):02d}"


@register
class PanasonicAW(CameraDriver):
    name = "panasonic_aw"
    label = "Panasonic AW (HTTP)"
    capabilities = Capabilities(
        pan_tilt=True, zoom=True, focus=True, autofocus=True, presets=PRESETS
    )
    options = (
        OptionSpec("min_interval_ms", "int", "Minimum gap between commands (ms)", default=40),
        OptionSpec("timeout_ms", "int", "Answer timeout (ms)", default=1000),
        OptionSpec(
            "auth",
            "choice",
            "Authentication (when a username is set)",
            default="digest",
            choices=("digest", "basic"),
        ),
    )
    min_interval_s = 0.04

    def __init__(
        self, params: ControlParams, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        if not params.host:
            raise ValueError("panasonic_aw: the camera address (host) is missing")
        super().__init__(params)
        options = params.options
        self.min_interval_s = int(options.get("min_interval_ms", 40)) / 1000
        auth: httpx2.Auth | None = None
        if params.username:
            password = params.password or ""
            if options.get("auth", "digest") == "basic":
                auth = httpx2.BasicAuth(params.username, password)
            else:
                auth = httpx2.DigestAuth(params.username, password)
        self._http = httpx2.AsyncClient(
            base_url=f"http://{params.host}:{params.port or 80}",
            timeout=int(options.get("timeout_ms", 1000)) / 1000,
            auth=auth,
            trust_env=False,  # never through a proxy towards the cameras
            # The camera closes every connection: do not try to reuse them.
            limits=httpx2.Limits(max_keepalive_connections=0),
            headers={"Connection": "close"},
            transport=transport,
        )

    async def _command(self, command: str) -> str:
        """Send one PTZ command ("#PTS5050"), return the camera's answer."""
        started = time.monotonic()
        try:
            response = await self._http.get("/cgi-bin/aw_ptz", params={"cmd": command, "res": "1"})
        except httpx2.TimeoutException:
            raise CameraError(f"{command}: no answer (timeout)") from None
        except httpx2.HTTPError as exc:
            raise CameraError(f"{command}: camera unreachable ({exc.__class__.__name__})") from exc
        log.debug(
            "%s %s: %s in %.0f ms",
            self.params.host,
            command,
            response.status_code,
            (time.monotonic() - started) * 1000,
        )
        if response.status_code == 401:
            raise CameraError(f"{command}: authentication refused (check username, password, auth)")
        if response.status_code != 200:
            raise CameraError(f"{command}: HTTP {response.status_code}")
        answer = response.text.strip()
        if answer[:2].lower() == "er":
            reason = _ERRORS.get(answer[2:3], "error")
            raise CameraError(f"{command}: {reason} ({answer})")
        return answer

    async def _send_pan_tilt(self, pan: float, tilt: float) -> None:
        await self._command(f"#PTS{speed_code(pan)}{speed_code(tilt)}")

    async def _send_zoom(self, speed: float) -> None:
        await self._command(f"#Z{speed_code(speed)}")

    async def _send_focus(self, speed: float) -> None:
        await self._command(f"#F{speed_code(speed)}")

    async def _send_preset_recall(self, number: int) -> None:
        await self._command(f"#R{_preset_code(number)}")

    async def _send_preset_store(self, number: int) -> None:
        await self._command(f"#M{_preset_code(number)}")

    async def _send_autofocus(self, on: bool) -> None:
        await self._command(f"#D1{1 if on else 0}")

    async def close(self, timeout: float = 2.0, stop: bool = True) -> None:
        await super().close(timeout, stop)
        await self._http.aclose()


def _preset_code(number: int) -> str:
    if not 1 <= number <= PRESETS:
        raise CameraError(f"preset {number} out of range (1 to {PRESETS})")
    return f"{number - 1:02d}"
