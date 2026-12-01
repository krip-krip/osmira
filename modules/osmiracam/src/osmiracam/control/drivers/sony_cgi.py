"""Sony ILME-FR7 over the HTTP CGI of its web app.

Protocol: docs/drivers/Sony_ILME-FR7.md (not published by Sony: read in the
camera's web app and in its /home/l4/capability.json).
- GET /command/<cgi>?<Param>=<value>, Digest auth, and a Referer header (the
  camera answers 403 without it); 204 = taken, 400 = refused;
- ptzf.cgi: PanTiltMove=<direction>,<pan speed>,<tilt speed> (direction left,
  up-right... or stop; speeds 1..24, or 1..50 with the "extended" speed step),
  ZoomMove=tele|wide,<0..32766>, FocusMode=auto|manual;
- focus speed emulated with AbsoluteFocus=<0000..ffff> (0000 far, ffff near),
  the only focus control of the camera's web app: Move=near|far,<speed> is
  taken (204) but the lens does not move (firmware 4.00, tried with a
  picture). While the focus speed is held, a small step is sent at every
  repeat of the base (about 4 per second, the camera answers in ~0.23 s);
  the position is read at the start of each press, as the autofocus may have
  moved it. In autofocus the press is ignored (the operator switches to
  manual first: the driver never changes the focus mode by itself);
- presetposition.cgi: PresetCall=<n>,<speed 1..25>, PresetSet=<n>,<name>,on;
- inquiry.cgi?inq=ptzf: PanTiltSpeedStep (normal / extended) among others.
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
ZOOM_MAX = 32766
FOCUS_MAX = 0xFFFF  # AbsoluteFocus: 0000 = far, ffff = near
# Highest pan/tilt speed per speed step (inquiry PanTiltSpeedStep).
SPEED_STEP_MAX = {"normal": 24, "extended": 50}
PRESET_SPEED_MAX = 25


def magnitude(value: float, maximum: int) -> int:
    """|value| in 0..1 to 0..maximum; never 0 when the value is not 0."""
    size = min(1.0, abs(value))
    if size == 0:
        return 0
    return max(1, round(size * maximum))


def pan_tilt_param(pan: float, tilt: float, maximum: int) -> str:
    """PanTiltMove value: pan > 0 = right, tilt > 0 = up."""
    pan_speed, tilt_speed = magnitude(pan, maximum), magnitude(tilt, maximum)
    vertical = "" if tilt_speed == 0 else ("up" if tilt > 0 else "down")
    horizontal = "" if pan_speed == 0 else ("right" if pan > 0 else "left")
    direction = "-".join(d for d in (vertical, horizontal) if d) or "stop"
    return f"{direction},{pan_speed},{tilt_speed}"


@register
class SonyCGI(CameraDriver):
    name = "sony_cgi"
    label = "Sony FR7 (HTTP CGI)"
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
            "choice",
            "Highest pan/tilt speed (auto: read from the camera's speed step)",
            default="auto",
            choices=("auto", "24", "50"),
        ),
        OptionSpec("preset_speed", "int", "Preset recall speed (1 to 25)", default=25),
        OptionSpec(
            "focus_max_step",
            "int",
            "Focus step at full speed (AbsoluteFocus units, range 0 to 65535)",
            default=5120,
        ),
    )
    min_interval_s = 0.04
    # Each AbsoluteFocus takes ~0.23 s to be answered: repeats follow at that pace.
    focus_repeat_s = 0.1

    def __init__(
        self, params: ControlParams, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        if not params.host:
            raise ValueError("sony_cgi: the camera address (host) is missing")
        super().__init__(params)
        options = params.options
        self.min_interval_s = int(options.get("min_interval_ms", 40)) / 1000
        fixed = str(options.get("pan_tilt_max_speed", "auto"))
        self._fixed_max = int(fixed) if fixed.isdigit() else None
        self._max_speed: int | None = self._fixed_max
        self.preset_speed = max(1, min(PRESET_SPEED_MAX, int(options.get("preset_speed", 25))))
        self.focus_max_step = max(1, min(FOCUS_MAX, int(options.get("focus_max_step", 5120))))
        # Focus position during a press (None: read it at the next press).
        self._focus: int | None = None
        self._focus_ignored = False  # this press came in autofocus
        auth: httpx2.Auth | None = None
        if params.username:
            password = params.password or ""
            if options.get("auth", "digest") == "basic":
                auth = httpx2.BasicAuth(params.username, password)
            else:
                auth = httpx2.DigestAuth(params.username, password)
        port = params.port or 80
        origin = f"http://{params.host}" + ("" if port == 80 else f":{port}")
        self._http = httpx2.AsyncClient(
            base_url=f"http://{params.host}:{port}",
            timeout=int(options.get("timeout_ms", 1000)) / 1000,
            auth=auth,
            trust_env=False,  # never through a proxy towards the cameras
            # Without a Referer from the camera itself, every CGI answers 403.
            headers={"Referer": f"{origin}/"},
            transport=transport,
        )

    async def _get(self, cgi: str, param: str, value: str) -> httpx2.Response:
        what = f"{param}={value}"
        started = time.monotonic()
        try:
            response = await self._http.get(f"/command/{cgi}", params={param: value})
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
        if response.status_code == 403:
            raise CameraError(f"{what}: access refused (HTTP 403)")
        if response.status_code == 400:
            raise CameraError(f"{what}: refused by the camera (HTTP 400)")
        if response.status_code not in (200, 204):
            raise CameraError(f"{what}: HTTP {response.status_code}")
        return response

    async def _command(self, cgi: str, param: str, value: str) -> None:
        await self._get(cgi, param, value)

    async def _inquiry(self, group: str) -> dict[str, str]:
        """inquiry.cgi?inq=<group>, answer "A=1&B=2" as a dict."""
        response = await self._get("inquiry.cgi", "inq", group)
        pairs = (item.partition("=") for item in response.text.strip().split("&") if item)
        return {key: value for key, _, value in pairs}

    def start(self) -> None:
        super().start()
        if self._max_speed is None:
            # Read the speed step now (200-400 ms), not at the first move.
            self._oneshot(self._read_speed_step)

    async def _read_speed_step(self) -> None:
        await self._pan_tilt_max()

    async def _pan_tilt_max(self) -> int:
        if self._max_speed is None:
            step = (await self._inquiry("ptzf")).get("PanTiltSpeedStep", "normal")
            self._max_speed = SPEED_STEP_MAX.get(step, SPEED_STEP_MAX["normal"])
            log.debug("%s: pan/tilt speed step %s, max %d", self.params.host, step, self._max_speed)
        return self._max_speed

    async def _send_pan_tilt(self, pan: float, tilt: float) -> None:
        if pan == 0 and tilt == 0:
            await self._command("ptzf.cgi", "PanTiltMove", "stop,0,0")
            return
        value = pan_tilt_param(pan, tilt, await self._pan_tilt_max())
        try:
            await self._command("ptzf.cgi", "PanTiltMove", value)
        except CameraError:
            if self._fixed_max is None:
                self._max_speed = None  # the speed step may have changed: read it again
            raise

    async def _send_zoom(self, speed: float) -> None:
        size = magnitude(speed, ZOOM_MAX)
        value = "stop,0" if size == 0 else f"{'tele' if speed > 0 else 'wide'},{size}"
        await self._command("ptzf.cgi", "ZoomMove", value)

    async def _send_focus(self, speed: float) -> None:
        if speed == 0:  # released: nothing moves, nothing to send
            self._focus = None
            self._focus_ignored = False
            return
        if self._focus_ignored:
            return
        if self._focus is None:
            state = await self._inquiry("ptzf")
            if state.get("FocusMode", "manual") != "manual":
                self._focus_ignored = True
                log.warning(
                    "%s: focus ignored, the camera is in autofocus (switch it to manual)",
                    self.params.host,
                )
                return
            self._focus = _focus_position(state)
            await self._paced()
        step = magnitude(speed, self.focus_max_step)
        # Generic focus > 0 = far = lower AbsoluteFocus.
        target = max(0, min(FOCUS_MAX, self._focus - step if speed > 0 else self._focus + step))
        if target == self._focus:
            return  # at the end of the range
        await self._command("ptzf.cgi", "AbsoluteFocus", f"{target:04x}")
        self._focus = target

    async def _send_preset_recall(self, number: int) -> None:
        _check_preset(number)
        await self._command("presetposition.cgi", "PresetCall", f"{number},{self.preset_speed}")

    async def _send_preset_store(self, number: int) -> None:
        _check_preset(number)
        await self._command("presetposition.cgi", "PresetSet", f"{number},,on")

    async def _send_autofocus(self, on: bool) -> None:
        await self._command("ptzf.cgi", "FocusMode", "auto" if on else "manual")

    async def _send_stop(self) -> None:
        await self._command("ptzf.cgi", "PanTiltMove", "stop,0,0")
        await self._paced()
        await self._command("ptzf.cgi", "ZoomMove", "stop,0")

    async def close(self, timeout: float = 2.0, stop: bool = True) -> None:
        await super().close(timeout, stop)
        await self._http.aclose()


def _focus_position(state: dict[str, str]) -> int:
    """Focus position from inquiry ptzf: AbsoluteFocus, else the 4th field of AbsolutePTZF."""
    value = state.get("AbsoluteFocus")
    if value is None:
        fields = state.get("AbsolutePTZF", "").split(",")
        value = fields[3] if len(fields) == 4 else None
    try:
        return int(value or "", 16)
    except ValueError:
        raise CameraError(f"focus position unreadable ({value!r})") from None


def _check_preset(number: int) -> None:
    if not 1 <= number <= PRESETS:
        raise CameraError(f"preset {number} out of range (1 to {PRESETS})")
