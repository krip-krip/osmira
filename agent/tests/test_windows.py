"""Windows node figures and facts (ADR 0025): a fake psutil and a fake registry
everywhere, the real ones on a Windows runner."""

import os
import socket
import sys
import time
from types import SimpleNamespace

import pytest

from osmira_agent import node_info_windows
from osmira_agent.metrics_windows import WindowsMetrics

MB = 1024 * 1024
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="real Windows only")


class FakePsutilError(Exception):
    pass


def nic(rx: int, tx: int, errin: int = 0, errout: int = 0, dropin: int = 0) -> SimpleNamespace:
    return SimpleNamespace(bytes_recv=rx, bytes_sent=tx, errin=errin, errout=errout, dropin=dropin)


class FakeProcess:
    def __init__(self, ps: "FakePsutil", pid: int) -> None:
        if pid not in ps.processes:
            raise FakePsutilError(f"no process {pid}")
        self.pid = pid
        self._ps = ps
        self.info = {"name": ps.processes[pid]["name"]}

    def name(self) -> str:
        return self._ps.processes[self.pid]["name"]

    def memory_info(self) -> SimpleNamespace:
        return SimpleNamespace(rss=self._ps.processes[self.pid]["rss"])

    def cpu_times(self) -> SimpleNamespace:
        return SimpleNamespace(user=self._ps.processes[self.pid]["cpu_s"], system=0.0)


class FakePsutil:
    Error = FakePsutilError

    def __init__(self) -> None:
        self.cpu = 42.0
        self.counters = {
            "Ethernet": nic(1_000_000, 500_000),
            "Loopback Pseudo-Interface 1": nic(100, 100),
            "Teredo": nic(0, 0),
        }
        self.processes = {
            4242: {"name": "mediamtx.exe", "rss": 50 * MB, "cpu_s": 10.0},
            os.getpid(): {"name": "python.exe", "rss": 35 * MB, "cpu_s": 1.0},
        }
        self.iterations = 0

    def cpu_percent(self, interval: float | None = None, percpu: bool = False):
        return [self.cpu, 97.5, 12.0] if percpu else self.cpu

    def cpu_freq(self) -> SimpleNamespace:
        return SimpleNamespace(current=3600.0)

    def virtual_memory(self) -> SimpleNamespace:
        return SimpleNamespace(total=16384 * MB, available=8192 * MB)

    def swap_memory(self) -> SimpleNamespace:
        return SimpleNamespace(used=512 * MB)

    def boot_time(self) -> float:
        return time.time() - 3600

    def net_io_counters(self, pernic: bool = False) -> dict:
        return self.counters

    def net_if_stats(self) -> dict:
        return {
            "Ethernet": SimpleNamespace(isup=True),
            "Loopback Pseudo-Interface 1": SimpleNamespace(isup=True),
            "Teredo": SimpleNamespace(isup=False),
        }

    def process_iter(self, attrs: list[str]) -> list[FakeProcess]:
        self.iterations += 1
        return [FakeProcess(self, pid) for pid in self.processes]

    def Process(self, pid: int) -> FakeProcess:  # noqa: N802 (psutil's name)
        return FakeProcess(self, pid)

    def net_if_addrs(self) -> dict:
        def addr(family: int, address: str) -> SimpleNamespace:
            return SimpleNamespace(family=family, address=address)

        return {
            "Ethernet": [addr(socket.AF_INET, "192.168.104.20"), addr(socket.AF_INET6, "fe80::1")],
            "NetBird": [addr(socket.AF_INET, "100.92.3.4")],
            "Loopback Pseudo-Interface 1": [addr(socket.AF_INET, "127.0.0.1")],
            "Wi-Fi": [addr(socket.AF_INET, "169.254.10.2")],
        }


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def test_windows_figures_use_the_same_report_as_linux(tmp_path):
    ps, clock = FakePsutil(), Clock()
    metrics = WindowsMetrics(ps, clock, disk_root=str(tmp_path))
    first = metrics.sample(None, {"mediamtx": "mediamtx"})
    # Rates need two samples, as on Linux.
    assert first["cpu_pct"] is None
    assert first["net"] == {
        "Ethernet": {"rx_mbps": None, "tx_mbps": None, "rx_dropped": None, "errors": None}
    }
    ps.counters["Ethernet"] = nic(11_000_000, 1_750_000, errin=1, errout=1, dropin=3)
    ps.processes[4242]["cpu_s"] = 12.5  # +2.5 s of CPU in 5 s = 50 % of a core
    clock.now += 5
    second = metrics.sample(None, {"mediamtx": "mediamtx"})
    assert second["cpu_pct"] == 42.0
    assert first["cpu_core_max_pct"] is None
    assert second["cpu_core_max_pct"] == 97.5
    assert second["cpu_mhz"] == 3600
    assert (second["mem_total_mb"], second["mem_available_mb"]) == (16384, 8192)
    assert second["swap_used_mb"] == 512
    assert 3590 <= second["uptime_s"] <= 3610
    assert second["disk_used_pct"] is not None
    # Loopback and interfaces that are down are left out.
    assert second["net"] == {
        "Ethernet": {"rx_mbps": 16.0, "tx_mbps": 2.0, "rx_dropped": 3, "errors": 2}
    }
    assert second["processes"]["mediamtx"] == {"cpu_pct": 50.0, "rss_mb": 50.0}
    assert second["processes"]["agent"]["rss_mb"] == 35.0
    # Proper to Linux or the Pi.
    for key in ("load1", "temp_c", "throttled", "cma_total_mb", "cma_free_mb"):
        assert second[key] is None


def test_a_followed_process_is_found_again_only_when_it_changed():
    ps = FakePsutil()
    metrics = WindowsMetrics(ps, Clock())
    metrics.sample(None, {"mediamtx": "mediamtx"})
    metrics.sample(None, {"mediamtx": "mediamtx"})
    assert ps.iterations == 1  # pid kept while it is still mediamtx
    ps.processes[5151] = ps.processes.pop(4242)  # restarted with another pid
    report = metrics.sample(None, {"mediamtx": "mediamtx"})
    assert ps.iterations == 2
    assert report["processes"]["mediamtx"]["rss_mb"] == 50.0
    del ps.processes[5151]
    report = metrics.sample(None, {"mediamtx": "mediamtx"})
    assert report["processes"]["mediamtx"] == {"cpu_pct": None, "rss_mb": None}


def test_a_failing_reading_gives_an_empty_figure():
    ps = FakePsutil()

    def broken(*args, **kwargs):
        raise FakePsutilError("access denied")

    ps.virtual_memory = broken
    ps.net_io_counters = broken
    report = WindowsMetrics(ps, Clock()).sample()
    assert report["mem_total_mb"] is None
    assert report["net"] == {}


def registry(values: dict[str, object]):
    return lambda key, name: values.get(name)


LTSB_2016 = {
    "ProductName": "Windows 10 Enterprise 2016 LTSB",
    "ReleaseId": "1607",
    "CurrentBuildNumber": "14393",
}


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (LTSB_2016, "Windows 10 Enterprise 2016 LTSB 1607 (build 14393)"),
        (
            # Windows 11: the registry still says "Windows 10".
            {
                "ProductName": "Windows 10 Pro",
                "DisplayVersion": "23H2",
                "ReleaseId": "2009",
                "CurrentBuildNumber": "22631",
            },
            "Windows 11 Pro 23H2 (build 22631)",
        ),
        (
            {
                "ProductName": "Windows 10 Pro",
                "DisplayVersion": "22H2",
                "CurrentBuildNumber": "19045",
            },
            "Windows 10 Pro 22H2 (build 19045)",
        ),
    ],
)
def test_windows_name_tells_10_from_11_by_the_build(values, expected):
    assert node_info_windows.windows_name(registry(values)) == expected


def test_windows_hardware_reads_bios_cpu_and_ram():
    values = {
        **LTSB_2016,
        "SystemManufacturer": "Dell Inc.",
        "SystemProductName": "OptiPlex  7090",
        "ProcessorNameString": "Intel(R) Core(TM) i7-10700 CPU @ 2.90GHz   ",
    }
    facts = node_info_windows.hardware(registry(values), FakePsutil())
    assert facts["model"] == "Dell Inc. OptiPlex 7090"
    assert facts["cpu"] == "Intel(R) Core(TM) i7-10700 CPU @ 2.90GHz"
    assert facts["ram_mb"] == 16384
    assert facts["os"].startswith("Windows 10 Enterprise 2016 LTSB")


def test_windows_addresses_skip_loopback_and_link_local():
    assert node_info_windows.addresses(FakePsutil()) == ["100.92.3.4", "192.168.104.20"]


@windows_only
def test_real_windows_figures_are_not_empty():
    metrics = WindowsMetrics()
    metrics.sample()
    time.sleep(0.5)
    report = metrics.sample(None, {"agent_again": "python"})
    assert report["cpu_pct"] is not None
    assert report["cpu_core_max_pct"] is not None
    assert report["mem_total_mb"] and report["mem_available_mb"]
    assert report["uptime_s"] and report["uptime_s"] > 0
    assert report["net"]
    assert report["processes"]["agent"]["rss_mb"]


@windows_only
def test_real_windows_facts():
    facts = node_info_windows.hardware()
    assert facts["ram_mb"] > 0
    assert facts["os"].startswith("Windows")
    assert "build" in facts["os"]
    assert facts["model"] and facts["cpu"]
    assert node_info_windows.addresses()
