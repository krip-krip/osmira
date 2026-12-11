"""Pulled paths: the MediaMTX paths Osmira adds and keeps (ADR 0027).

MediaMTX keeps the paths added through its API in memory only: a restart, or
any edit of mediamtx.yml, removes them. The Core gives the list it wants
(`pulled_paths` in the instance configuration); at each status the agent
compares it with the paths configured in MediaMTX and with what it applied
itself last (kept in a file of the instance folder), then adds, replaces or
deletes. It never changes a path it did not add, and never uses `patch`.

The URL may hold a passphrase: it never goes into the status or the logs.
"""

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlsplit

import httpx2

log = logging.getLogger(__name__)

# What MediaMTX may pull from (ADR 0027).
SCHEMES = frozenset({"srt", "rtsp", "rtsps", "rtmp", "rtmps", "udp"})
STATE_FILE = "pulled_paths.json"

State = Literal["ok", "added", "readded", "conflict", "error"]


@dataclass
class Applied:
    """A path this agent added (or replaced) in MediaMTX, as it set it."""

    url: str
    readded: int = 0
    last_readded: str | None = None


@dataclass
class PathState:
    state: State
    error: str | None = None


@dataclass
class Action:
    kind: Literal["add", "replace", "delete"]
    path: str
    url: str | None = None


@dataclass
class Plan:
    actions: list[Action] = field(default_factory=list)
    states: dict[str, PathState] = field(default_factory=dict)
    forget: list[str] = field(default_factory=list)  # applied paths left alone


def wanted_from_config(raw: Any) -> dict[str, str]:  # noqa: ANN401  (JSON)
    """`pulled_paths` of the configuration: [{"path": ..., "url": ...}]."""
    wanted: dict[str, str] = {}
    for item in raw or []:
        if isinstance(item, dict) and item.get("path") and isinstance(item.get("url"), str):
            wanted[str(item["path"])] = item["url"]
    return wanted


def path_conf(url: str) -> dict[str, Any]:
    """The only fields Osmira sets on a path; MediaMTX defaults for the rest."""
    return {"source": url, "sourceOnDemand": False}


def _same(conf: dict[str, Any], url: str) -> bool:
    return conf.get("source") == url and conf.get("sourceOnDemand") is False


def _supported(url: str) -> bool:
    return urlsplit(url).scheme.lower() in SCHEMES


def decide(
    wanted: dict[str, str],
    applied: dict[str, Applied],
    configured: dict[str, dict[str, Any]],
) -> Plan:
    """What to do so that MediaMTX holds the wanted paths, touching only ours."""
    plan = Plan()
    for path, url in sorted(wanted.items()):
        conf = configured.get(path)
        mine = applied.get(path)
        if not _supported(url):
            plan.states[path] = PathState("error", "unsupported URL scheme")
        elif conf is None:
            plan.actions.append(Action("add", path, url))
            plan.states[path] = PathState("readded" if mine else "added")
        elif _same(conf, url):
            plan.states[path] = PathState("ok")
        elif mine is not None and _same(conf, mine.url):
            plan.actions.append(Action("replace", path, url))
            plan.states[path] = PathState("ok")
        else:
            # Written in mediamtx.yml, or changed by hand: never ours to change.
            plan.states[path] = PathState("conflict")
    for path, mine in sorted(applied.items()):
        if path in wanted:
            continue
        conf = configured.get(path)
        if conf is not None and _same(conf, mine.url):
            plan.actions.append(Action("delete", path))
        else:
            plan.forget.append(path)  # gone, or no longer as we set it
    return plan


class AppliedStore:
    """What this agent applied last, in the instance folder (survives a restart)."""

    def __init__(self, state_dir: Path) -> None:
        self._file = state_dir / STATE_FILE

    def load(self) -> dict[str, Applied]:
        try:
            raw = json.loads(self._file.read_text(encoding="utf-8"))
            return {path: Applied(**item) for path, item in raw.items()}
        except FileNotFoundError:
            return {}
        except (ValueError, TypeError, AttributeError) as exc:
            log.warning("pulled paths: %s unreadable (%s), starting empty", self._file, exc)
            return {}

    def save(self, applied: dict[str, Applied]) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        data = {path: vars(item) for path, item in sorted(applied.items())}
        tmp = self._file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self._file)  # atomic, on Windows too


class PulledPaths:
    """Keeps the wanted paths in one MediaMTX; one instance per adapter."""

    def __init__(self, state_dir: Path) -> None:
        self._store = AppliedStore(state_dir)
        self._applied = self._store.load()
        self.wanted: dict[str, str] = {}

    async def reconcile(self, http: httpx2.AsyncClient) -> dict[str, Any]:
        """One pass; returns what goes into the status (states, path names)."""
        try:
            configured = await _configured(http)
        except (httpx2.HTTPError, ValueError, KeyError, TypeError) as exc:
            reason = f"MediaMTX unreachable: {type(exc).__name__}"
            states = {path: PathState("error", reason) for path in self.wanted}
            return self._report(states, None)

        plan = decide(self.wanted, self._applied, configured)
        names = set(configured)
        changed = bool(plan.forget)
        for path in plan.forget:
            del self._applied[path]
        for action in plan.actions:
            try:
                await _apply(http, action)
            except httpx2.HTTPError as exc:
                plan.states[action.path] = PathState("error", _reason(exc))
                log.warning("pulled path %s: %s failed: %s", action.path, action.kind, exc)
                continue
            changed = True
            log.info("pulled path %s: %s", action.path, action.kind)
            if action.kind == "delete":
                del self._applied[action.path]
                names.discard(action.path)
                continue
            names.add(action.path)
            previous = self._applied.get(action.path)
            entry = Applied(action.url or "", *(_counters(previous)))
            if action.kind == "add" and previous is not None:
                entry.readded += 1
                entry.last_readded = datetime.now(UTC).isoformat(timespec="seconds")
            self._applied[action.path] = entry
        if changed:
            self._store.save(self._applied)
        return self._report(plan.states, sorted(names))

    def _report(self, states: dict[str, PathState], names: list[str] | None) -> dict[str, Any]:
        paths = {}
        for path, st in states.items():
            mine = self._applied.get(path)
            paths[path] = {
                "state": st.state,
                "error": st.error,
                "readded": mine.readded if mine else 0,
                "last_readded": mine.last_readded if mine else None,
            }
        return {"pulled_paths": paths, "configured_paths": names}


def _counters(previous: Applied | None) -> tuple[int, str | None]:
    return (previous.readded, previous.last_readded) if previous else (0, None)


def _reason(exc: httpx2.HTTPError) -> str:
    if isinstance(exc, httpx2.HTTPStatusError):
        body = exc.response.text.strip()[:200]
        return f"HTTP {exc.response.status_code}" + (f": {body}" if body else "")
    return type(exc).__name__


async def _configured(http: httpx2.AsyncClient) -> dict[str, dict[str, Any]]:
    response = await http.get("/v3/config/paths/list?itemsPerPage=1000")
    response.raise_for_status()
    return {item["name"]: item for item in response.json()["items"]}


async def _apply(http: httpx2.AsyncClient, action: Action) -> None:
    name = quote(action.path, safe="")
    if action.kind == "delete":
        response = await http.delete(f"/v3/config/paths/delete/{name}")
    else:
        response = await http.post(
            f"/v3/config/paths/{action.kind}/{name}", json=path_conf(action.url or "")
        )
    response.raise_for_status()
