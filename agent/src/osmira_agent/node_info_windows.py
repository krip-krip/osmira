"""What a Windows node is (ADR 0025): machine model, processor, RAM, Windows
edition and build, IPv4 addresses. Registry read with winreg (stdlib), the
rest with psutil (Windows only)."""

import ipaddress
import platform
import socket
from collections.abc import Callable
from types import ModuleType
from typing import Any

BIOS = r"HARDWARE\DESCRIPTION\System\BIOS"
CPU = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
WINDOWS = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
WINDOWS_11_BUILD = 22000

# Reads a value under HKEY_LOCAL_MACHINE: (key, name) -> value or None.
RegistryReader = Callable[[str, str], object]


def read_registry(key: str, name: str) -> object:
    import winreg  # Windows only

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as handle:
            return winreg.QueryValueEx(handle, name)[0]
    except OSError:
        return None


def _psutil() -> ModuleType:
    import psutil  # Windows only (pyproject.toml)

    return psutil


def _text(read: RegistryReader, key: str, name: str) -> str:
    value = read(key, name)
    return " ".join(str(value).split()) if value is not None else ""


def windows_name(read: RegistryReader) -> str:
    """For instance "Windows 11 Pro 23H2 (build 22631)". The registry still
    says "Windows 10" on Windows 11: the build tells them apart."""
    product = _text(read, WINDOWS, "ProductName")
    build = _text(read, WINDOWS, "CurrentBuildNumber")
    if not product:
        return f"Windows {platform.release()}".strip()
    if build.isdigit() and int(build) >= WINDOWS_11_BUILD:
        product = product.replace("Windows 10", "Windows 11")
    # DisplayVersion ("23H2") exists since 20H2; ReleaseId ("1607") before.
    version = _text(read, WINDOWS, "DisplayVersion") or _text(read, WINDOWS, "ReleaseId")
    name = f"{product} {version}" if version and version not in product else product
    return f"{name} (build {build})" if build else name


def hardware(read: RegistryReader = read_registry, psutil: Any = None) -> dict[str, object]:  # noqa: ANN401
    """Fixed facts, read once at start (same keys as node_info.hardware(), plus cpu)."""
    ps = psutil or _psutil()
    maker = _text(read, BIOS, "SystemManufacturer")
    product = _text(read, BIOS, "SystemProductName")
    model = " ".join(part for part in (maker, product) if part) or platform.machine()
    try:
        ram_mb = ps.virtual_memory().total // (1024 * 1024)
    except (OSError, ps.Error):
        ram_mb = 0
    return {
        "model": model,
        "cpu": _text(read, CPU, "ProcessorNameString") or platform.processor(),
        "arch": platform.machine(),
        "ram_mb": ram_mb,
        "os": windows_name(read),
        "kernel": platform.version(),
        "python": platform.python_version(),
    }


def addresses(psutil: Any = None) -> list[str]:  # noqa: ANN401
    """IPv4 addresses of every interface, without loopback and link-local
    (169.254.x.x, given by Windows to an interface without DHCP answer)."""
    ps = psutil or _psutil()
    try:
        interfaces = ps.net_if_addrs()
    except (OSError, ps.Error):
        return []
    found = set()
    for entries in interfaces.values():
        for entry in entries:
            if entry.family != socket.AF_INET:
                continue
            try:
                address = ipaddress.IPv4Address(entry.address)
            except ValueError:
                continue
            if not (address.is_loopback or address.is_link_local):
                found.add(str(address))
    return sorted(found, key=ipaddress.IPv4Address)
