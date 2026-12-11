"""System figures of a Windows node, read with psutil (ADR 0025).

Same report as metrics.SystemMetrics, so that neither the Core nor the web
interface changes; the figures proper to Linux or the Pi (load, temperature,
throttling, CMA) stay empty. Rates (CPU %, Mb/s) are computed between two
calls. psutil is installed on Windows only: it is imported here, never on
the Pi.
"""

import os
import shutil
import time
from types import ModuleType
from typing import Any

MB = 1024 * 1024


def _system_drive() -> str:
    return os.environ.get("SystemDrive", "C:") + "\\"


def is_loopback(name: str) -> bool:
    """ "Loopback Pseudo-Interface 1" on Windows, "lo" elsewhere."""
    return name == "lo" or name.lower().startswith("loopback")


class WindowsMetrics:
    def __init__(
        self,
        psutil_module: ModuleType | Any | None = None,  # noqa: ANN401
        clock: Any = time.monotonic,  # noqa: ANN401
        disk_root: str | None = None,
    ) -> None:
        if psutil_module is None:
            import psutil as psutil_module  # Windows only (pyproject.toml)
        self._ps = psutil_module
        self._clock = clock
        self._disk_root = disk_root or _system_drive()
        self._cpu_started = False
        self._cores_started = False
        self._prev_net: dict[str, tuple[int, int, int, int, int]] = {}
        self._prev_proc: dict[int, float] = {}
        self._pids: dict[str, int] = {}  # process name -> pid found last time
        self._prev_t: float | None = None

    def sample(
        self, throttled: int | None = None, processes: dict[str, str] | None = None
    ) -> dict[str, Any]:
        """Figures of the node; `processes` = {report key: process name} to
        follow besides the agent (given by the module adapters)."""
        now = self._clock()
        dt = now - self._prev_t if self._prev_t is not None else None
        self._prev_t = now
        memory = self._call(self._ps.virtual_memory)
        swap = self._call(self._ps.swap_memory)
        return {
            "cpu_pct": self._cpu_pct(),
            "cpu_core_max_pct": self._cpu_core_max_pct(),
            "load1": None,
            "cpu_mhz": self._cpu_mhz(),
            "temp_c": None,
            "throttled": throttled,
            "mem_total_mb": memory.total // MB if memory else None,
            "mem_available_mb": memory.available // MB if memory else None,
            "swap_used_mb": swap.used // MB if swap else None,
            "cma_total_mb": None,
            "cma_free_mb": None,
            "disk_used_pct": self._disk_used_pct(),
            "uptime_s": self.uptime_s(),
            "net": self._net(dt),
            "processes": {
                **{
                    key: self._process(self._pid_of(name), dt)
                    for key, name in (processes or {}).items()
                },
                "agent": self._process(os.getpid(), dt),
            },
        }

    def uptime_s(self) -> int | None:
        boot = self._call(self._ps.boot_time)
        return int(time.time() - boot) if boot else None

    # --- readers -------------------------------------------------------------------

    def _call(self, function: Any, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        """A failing reading gives an empty figure, never a failed status."""
        try:
            return function(*args, **kwargs)
        except (OSError, self._ps.Error):
            return None

    def _cpu_pct(self) -> float | None:
        # The first call only starts the count (psutil answers 0.0): empty, as on Linux.
        value = self._call(self._ps.cpu_percent, interval=None)
        started, self._cpu_started = self._cpu_started, value is not None
        return round(value, 1) if started and value is not None else None

    def _cpu_core_max_pct(self) -> float | None:
        """CPU % of the busiest core (psutil counts per core apart from the total)."""
        values = self._call(self._ps.cpu_percent, interval=None, percpu=True)
        started, self._cores_started = self._cores_started, bool(values)
        return round(max(values), 1) if started and values else None

    def _cpu_mhz(self) -> int | None:
        freq = self._call(self._ps.cpu_freq)
        return int(freq.current) if freq and freq.current else None

    def _disk_used_pct(self) -> float | None:
        try:
            usage = shutil.disk_usage(self._disk_root)
        except OSError:
            return None
        if not usage.total:
            return None
        return round(100 * (1 - usage.free / usage.total), 1)

    def _net(self, dt: float | None) -> dict[str, dict[str, float | int | None]]:
        """Per interface that is up: Mb/s received and sent, dropped and error
        packets since the last sample. Windows lists many idle virtual
        interfaces: those that are down are left out."""
        counters = self._call(self._ps.net_io_counters, pernic=True) or {}
        stats = self._call(self._ps.net_if_stats) or {}
        found: dict[str, dict[str, float | int | None]] = {}
        current: dict[str, tuple[int, int, int, int, int]] = {}
        for name, c in counters.items():
            if is_loopback(name) or (name in stats and not stats[name].isup):
                continue
            current[name] = (c.bytes_recv, c.errin, c.dropin, c.bytes_sent, c.errout)
            prev = self._prev_net.get(name)
            if prev is None or not dt:
                found[name] = {"rx_mbps": None, "tx_mbps": None, "rx_dropped": None, "errors": None}
                continue
            found[name] = {
                "rx_mbps": round(max(0, c.bytes_recv - prev[0]) * 8 / dt / 1e6, 2),
                "tx_mbps": round(max(0, c.bytes_sent - prev[3]) * 8 / dt / 1e6, 2),
                "rx_dropped": max(0, c.dropin - prev[2]),
                "errors": max(0, c.errin - prev[1]) + max(0, c.errout - prev[4]),
            }
        self._prev_net = current
        return found

    def _name_of(self, pid: int) -> str | None:
        name = self._call(lambda: self._ps.Process(pid).name())
        return _bare(name) if name else None

    def _pid_of(self, name: str) -> int | None:
        """Pid of the process named `name` ("mediamtx" matches "mediamtx.exe")."""
        wanted = _bare(name)
        known = self._pids.get(wanted)
        if known is not None and self._name_of(known) == wanted:
            return known
        self._pids.pop(wanted, None)
        for process in self._call(self._ps.process_iter, ["name"]) or []:
            if _bare(process.info.get("name") or "") == wanted:
                self._pids[wanted] = process.pid
                return process.pid
        return None

    def _process(self, pid: int | None, dt: float | None) -> dict[str, float | None]:
        """CPU % (100 = one core) and resident memory of a process."""
        if pid is None:
            return {"cpu_pct": None, "rss_mb": None}
        process = self._call(self._ps.Process, pid)
        if process is None:
            return {"cpu_pct": None, "rss_mb": None}
        memory = self._call(process.memory_info)
        times = self._call(process.cpu_times)
        cpu_pct = None
        if times is not None:
            seconds = times.user + times.system
            prev = self._prev_proc.get(pid)
            self._prev_proc[pid] = seconds
            if prev is not None and dt:
                cpu_pct = round(100 * max(0.0, seconds - prev) / dt, 1)
        return {"cpu_pct": cpu_pct, "rss_mb": round(memory.rss / MB, 1) if memory else None}


def _bare(name: str) -> str:
    """Process name compared without case nor ".exe"."""
    name = name.lower()
    return name.removesuffix(".exe")
