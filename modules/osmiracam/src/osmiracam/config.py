"""Configuration of an OsmiraCam instance (its part of the node configuration,
GET /api/nodes/{id}/config, handed over by the agent, which keeps the local
copy), and the instance's own saved state: selection per output, sources per
player input."""

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from osmiracam.control.drivers.base import ControlParams

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Source:
    id: str
    label: str
    position: int
    view: bool
    srt_url: str
    latency_ms: int
    # Declared codec ("hevc", "h264"), None: auto (the player tells, ADR 0022).
    codec: str | None = None
    # How to drive it: only for sources with the "control" right (None otherwise).
    control: ControlParams | None = None


@dataclass(frozen=True)
class InstanceConfig:
    version: str
    instance_id: str
    outputs: int
    sources: list[Source]  # sorted by position, as sent by the Core
    # Gamepad: the output whose source it drives, and the profile from the
    # Core (None: the built-in one). Older configurations have neither.
    input_output: int = 1
    input_profile: dict[str, Any] | None = None

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "InstanceConfig":
        # "station": configuration saved before ADR 0019 (taken over once).
        header = data["instance"] if "instance" in data else data["station"]
        sources = [
            Source(
                id=c["id"],
                label=c["label"],
                position=c["position"],
                view=c["rights"]["view"],
                srt_url=c["media"]["srt_url"],
                latency_ms=c["media"]["latency_ms"],
                codec=c["media"].get("codec"),
                control=_control(c.get("control")),
            )
            # "cameras": configuration saved from a Core older than ADR 0017.
            for c in (data["sources"] if "sources" in data else data["cameras"])
        ]
        gamepad = data.get("input") or {}
        return cls(
            version=data["version"],
            instance_id=header["id"],
            outputs=header.get("outputs", 1),
            sources=sorted(sources, key=lambda c: c.position),
            input_output=int(gamepad.get("output", 1)),
            input_profile=gamepad.get("profile"),
        )


def _control(block: dict[str, Any] | None) -> ControlParams | None:
    if not block:
        return None
    return ControlParams(
        driver=block["driver"],
        host=block.get("host"),
        port=block.get("port"),
        username=block.get("username"),
        password=block.get("password"),
        options=dict(block.get("options") or {}),
        definition=block.get("definition"),
    )


class SelectionStore:
    """Keeps the source last chosen by the Core for each output, to show it
    again after a restart even if the Core is unreachable."""

    def __init__(self, state_dir: Path) -> None:
        self.path = state_dir / "selection.json"

    def load(self) -> dict[int, str | None]:
        """{output: source id}; reads the older format (one source = output 1)."""
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            return {}
        except ValueError as exc:
            log.warning("ignoring unreadable stored selection %s: %s", self.path, exc)
            return {}
        if not isinstance(data, dict):
            return {}
        if "outputs" not in data:  # {"camera_id": ...}, before several outputs
            source_id = data.get("camera_id")
            return {1: source_id} if isinstance(source_id, str) else {}
        outputs = data["outputs"]
        if not isinstance(outputs, dict):
            return {}
        return {
            int(output): source_id
            for output, source_id in outputs.items()
            if output.isdigit() and (source_id is None or isinstance(source_id, str))
        }

    def save(self, selections: dict[int, str | None]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        outputs = {str(output): source_id for output, source_id in sorted(selections.items())}
        tmp.write_text(json.dumps({"outputs": outputs}))
        os.replace(tmp, self.path)


class SlotsStore:
    """Keeps which source is in which player input, so that a restart of the
    agent does not move the sources around."""

    def __init__(self, state_dir: Path) -> None:
        self.path = state_dir / "slots.json"

    def load(self) -> list[str | None] | None:
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            return None
        except ValueError as exc:
            log.warning("ignoring unreadable stored slots %s: %s", self.path, exc)
            return None
        if isinstance(data, list) and all(x is None or isinstance(x, str) for x in data):
            return data
        return None

    def save(self, assignment: list[str | None]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(assignment))
        os.replace(tmp, self.path)
