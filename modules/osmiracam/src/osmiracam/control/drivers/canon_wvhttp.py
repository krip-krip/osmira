"""Canon CR-N cameras (CR-N300...) over the WebView HTTP API of their web app.

Protocol: docs/drivers/Canon_CR-N300.md (read in the camera's web app and
checked on a CR-N300, firmware 1.1.1, protocol 5.0.0).
- GET /-wvhttp-01-/control.cgi?<param>=<value>&..., several parameters in one
  request; Digest auth (no session needed). The answer is 200 in every case:
  "c.1.<param>:=<value>" per line when taken ("==" when unchanged), or a body
  starting with "--- WebView Livescope Http Server Error ---" when refused;
- pan=left|right|stop with pan.speed.dir, tilt=up|down|stop with
  tilt.speed.dir: speeds in 1/100 degree per second, 20..10000 (exact);
- zoom=tele|wide|stop with zoom.speed.dir 0..15;
- focus.action=near|far|stop with focus.speed 0..2 (works in autofocus too:
  the lens moves, then the autofocus takes over again); focus=auto|manual;
- p=<n>: preset recall, at the speed stored with the preset. Storing a preset
  is not supported (not found in the web app);
- no watchdog: a move goes on until a stop, even if the client goes.
"""

import logging
import time

import httpx2

from osmiracam.control.drivers import register
from osmiracam.control.drivers.base import (
    CameraDriver,
    CameraError,
    Capabilities,
    ControlParams,
    OptionSpec,
)

log = logging.getLogger(__name__)

PRESETS = 100
PAN_TILT_MIN = 20  # 0.2 deg/s
PAN_TILT_MAX = 10000  # 100 deg/s
ZOOM_MAX = 15
FOCUS_MAX = 2
ERROR = "--- WebView Livescope Http Server Error ---"
STOP_ALL = {"pan": "stop", "tilt": "stop", "zoom": "stop", "focus.action": "stop"}


def speed(value: float, maximum: int, minimum: int = 0) -> int:
    """|value| in 0..1 to minimum..maximum (proportional, at least minimum)."""
    return max(minimum, min(maximum, round(min(1.0, abs(value)) * maximum)))


def pan_tilt_params(pan: float, tilt: float, maximum: int) -> dict[str, str]:
    """control.cgi parameters for pan > 0 = right, tilt > 0 = up (0 = stop)."""
    params: dict[str, str] = {}
    if pan == 0:
        params["pan"] = "stop"
    else:
        params["pan"] = "right" if pan > 0 else "left"
        params["pan.speed.dir"] = str(speed(pan, maximum, PAN_TILT_MIN))
    if tilt == 0:
        params["tilt"] = "stop"
    else:
        params["tilt"] = "up" if tilt > 0 else "down"
        params["tilt.speed.dir"] = str(speed(tilt, maximum, PAN_TILT_MIN))
    return params


@register
class CanonWvhttp(CameraDriver):
    name = "canon_wvhttp"
    label = "Canon CR-N (WebView HTTP)"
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
        OptionSpec(
            "pan_tilt_max_speed",
            "int",
            "Pan/tilt speed at full stick (1/100 degree per second, 20 to 10000)",
            default=PAN_TILT_MAX,
        ),
    )
    min_interval_s = 0.04

    def __init__(
        self, params: ControlParams, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        if not params.host:
            raise ValueError("canon_wvhttp: the camera address (host) is missing")
        super().__init__(params)
        options = params.options
        self.min_interval_s = int(options.get("min_interval_ms", 40)) / 1000
        wanted = int(options.get("pan_tilt_max_speed", PAN_TILT_MAX))
        self.pan_tilt_max = max(PAN_TILT_MIN, min(PAN_TILT_MAX, wanted))
        auth: httpx2.Auth | None = None
        if params.username:
            password = params.password or ""
            if options.get("auth", "digest") == "basic":
                auth = httpx2.BasicAuth(params.username, password)
            else:
                auth = httpx2.DigestAuth(params.username, password)
        self._http = httpx2.AsyncClient(
            base_url=f"http://{params.host}:{params.port or 80}/-wvhttp-01-/",
            timeout=int(options.get("timeout_ms", 1000)) / 1000,
            auth=auth,
            trust_env=False,  # never through a proxy towards the cameras
            transport=transport,
        )

    async def _control(self, params: dict[str, str]) -> None:
        what = "&".join(f"{k}={v}" for k, v in params.items())
        started = time.monotonic()
        try:
            response = await self._http.get("control.cgi", params=params)
        except httpx2.TimeoutException:
            raise CameraError(f"{what}: no answer (timeout)") from None
        except httpx2.HTTPError as exc:
            raise CameraError(f"{what}: camera unreachable ({exc.__class__.__name__})") from exc
        log.debug(
            "%s %s: %s in %.0f ms",
            self.params.host,
            what,
            response.status_code,
            (time.monotonic() - started) * 1000,
        )
        if response.status_code == 401:
            raise CameraError(f"{what}: authentication refused (check username, password, auth)")
        if response.status_code != 200:
            raise CameraError(f"{what}: HTTP {response.status_code}")
        if response.text.startswith(ERROR):
            reason = response.text[len(ERROR) :].strip().splitlines()
            raise CameraError(f"{what}: refused by the camera ({reason[0] if reason else '?'})")

    async def _send_pan_tilt(self, pan: float, tilt: float) -> None:
        await self._control(pan_tilt_params(pan, tilt, self.pan_tilt_max))

    async def _send_zoom(self, value: float) -> None:
        if value == 0:
            await self._control({"zoom": "stop"})
            return
        direction = "tele" if value > 0 else "wide"
        await self._control({"zoom": direction, "zoom.speed.dir": str(speed(value, ZOOM_MAX))})

    async def _send_focus(self, value: float) -> None:
        if value == 0:
            await self._control({"focus.action": "stop"})
            return
        action = "far" if value > 0 else "near"
        await self._control({"focus.action": action, "focus.speed": str(speed(value, FOCUS_MAX))})

    async def _send_preset_recall(self, number: int) -> None:
        if not 1 <= number <= PRESETS:
            raise CameraError(f"preset {number} out of range (1 to {PRESETS})")
        await self._control({"p": str(number)})

    async def _send_preset_store(self, number: int) -> None:
        raise CameraError("storing a preset is not supported by this driver")

    async def _send_autofocus(self, on: bool) -> None:
        await self._control({"focus": "auto" if on else "manual"})

    async def _send_stop(self) -> None:
        await self._control(STOP_ALL)  # every axis in one request

    async def close(self, timeout: float = 2.0, stop: bool = True) -> None:
        await super().close(timeout, stop)
        await self._http.aclose()
