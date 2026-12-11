"""SRT statistics collected from the media servers (ADR 0010).

Media servers are instances of module mediamtx (ADR 0019), read in one of two
ways: every few seconds the collector reads the MediaMTX API of each enabled
server the Core reaches itself (no node, "direct"); for a server on a node,
the agent of that node reads its local API and sends the answers in each
status ("through an agent", see ingest_report). The same code parses both
(parse_report) and stores one sample per SRT link:

- source link (source -> media server): the static source of a path pulled
  from the source (MediaMTX caller), or a connection publishing to a path;
- instance link (media server -> instance): each connection reading a path.
  The agent adds instance=<id> to its streamid; MediaMTX shows it as the
  connection "query", even behind NAT.

Nothing real time depends on this: if a server is unreachable, only its
statistics stop.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl, quote, urlsplit

import httpx2
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from osmiracore.models import InstanceSample, NodeMetric, Source, SrtSample
from osmiracore.schemas import (
    ExposedMedia,
    ExposedPath,
    MediaMtxState,
    PulledPathOut,
    ServerStream,
    SrtLink,
)
from osmiracore.services import mediamtx
from osmiracore.services.mediamtx import MediaMtxServer

if TYPE_CHECKING:
    from osmiracore.services.sources import PulledPath

log = logging.getLogger(__name__)

# MediaMTX track codec names -> names used in the source media block.
CODECS = {"H265": "hevc", "H264": "h264", "AV1": "av1", "VP9": "vp9", "MPEG-2 Video": "mpeg2"}
PURGE_EVERY_S = 3600.0


# --- matching streams to sources and instances ------------------------------------


def stream_path(srt_url: str) -> tuple[str, str] | None:
    """(host, MediaMTX path) of an SRT URL like srt://h:8890?streamid=read:cam1."""
    parts = urlsplit(srt_url)
    if parts.hostname is None:
        return None
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key == "streamid":
            fields = value.split(":")
            if len(fields) >= 2 and fields[0] in ("read", "publish") and fields[1]:
                return parts.hostname, fields[1]
    return None


def instance_from_query(query: str | None) -> str | None:
    """instance=<id> added by the agent to its streamid (MediaMTX "query")."""
    for key, value in parse_qsl(query or "", keep_blank_values=True):
        if key == "instance" and value:
            return value
    return None


def _host(url: str) -> str:
    return urlsplit(url).hostname or ""


# --- collector state -----------------------------------------------------------------


@dataclass
class PathInfo:
    ready: bool
    source_type: str | None
    codec: str | None
    width: int | None
    height: int | None


@dataclass
class ServerState:
    # "core" (read directly) or "agent" (sent by the agent of node_id).
    read_by: str = "core"
    reachable: bool | None = None
    last_ok: float | None = None
    last_error: str | None = None
    version: str | None = None
    paths: dict[str, PathInfo] = field(default_factory=dict)
    # Last answers, for the exposed media of a server read through an agent.
    read_at: float | None = None
    raw_paths: list[dict[str, Any]] = field(default_factory=list)
    raw_config: dict[str, Any] = field(default_factory=dict)
    # Through an agent (module mediamtx 0.2+, ADR 0027): state of each pulled
    # path and names of the configured paths, as last reported (None: not
    # reported, or MediaMTX unreachable for configured).
    pulled: dict[str, dict[str, Any]] | None = None
    configured: list[str] | None = None

    def public(self, server: MediaMtxServer, now: float | None = None) -> MediaMtxState:
        now = time.time() if now is None else now
        return MediaMtxState(
            read_by=server.read_by,  # type: ignore[arg-type]
            node_id=server.node_id,
            reachable=self.reachable,
            last_ok=_iso(self.last_ok) if self.last_ok else None,
            last_error=self.last_error,
            version=self.version,
            paths=len(self.paths),
            seconds_since=round(max(0.0, now - self.read_at), 1) if self.read_at else None,
        )


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")


def _num(value: Any) -> float | None:  # noqa: ANN401  (JSON value)
    return float(value) if isinstance(value, int | float) else None


def _int(value: Any) -> int | None:  # noqa: ANN401  (JSON value)
    return int(value) if isinstance(value, int | float) else None


# --- collector -------------------------------------------------------------------------


class SrtCollector:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        http: httpx2.AsyncClient,
        interval_s: float,
        retention_days: float,
    ) -> None:
        self._session_factory = session_factory
        self._http = http
        self._interval_s = interval_s
        self._retention_s = retention_days * 86400
        self._last_purge = 0.0
        self.states: dict[str, ServerState] = {}
        # Host of each server's API, to match source SRT URLs (refreshed each run).
        self._server_hosts: dict[str, str] = {}

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.collect_once()
            except Exception:  # never let a bad answer kill the collector
                log.exception("SRT statistics collection failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), self._interval_s)

    async def collect_once(self, now: float | None = None) -> int:
        """Read every enabled server once; returns the number of samples stored."""
        now = time.time() if now is None else now
        servers, sources = await asyncio.to_thread(self._load)
        samples: list[SrtSample] = []
        for server in servers:
            raw = await fetch_report(self._http, server)
            samples += self._apply(server, raw, sources_by_path(server, sources), now)
        read = {s.id for s in servers}
        for server_id, state in list(self.states.items()):
            if state.read_by == "core" and server_id not in read:
                del self.states[server_id]  # deleted, disabled, or now read by an agent
        await asyncio.to_thread(self._store, samples, now)
        return len(samples)

    def ingest_report(
        self, session: Session, server: MediaMtxServer, raw: dict[str, Any], now: float
    ) -> None:
        """A server read through an agent: what the agent sent in its status
        (osmira_mediamtx.reader). Samples go into `session`, committed by the caller."""
        sources = list(session.scalars(select(Source)))
        self._server_hosts[server.id] = match_host(server)
        session.add_all(self._apply(server, raw, sources_by_path(server, sources), now))

    def _apply(
        self,
        server: MediaMtxServer,
        raw: dict[str, Any],
        source_of_path: dict[str, str],
        now: float,
    ) -> list[SrtSample]:
        """Update the server's state from one report; returns its samples."""
        state = self.states.setdefault(server.id, ServerState())
        state.read_by = server.read_by
        state.read_at = now
        error = raw.get("error") if not raw.get("reachable") else None
        samples: list[SrtSample] = []
        if error is None:
            try:
                version, paths, samples = parse_report(server.id, raw, source_of_path, now)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                error = f"unexpected answer: {type(exc).__name__}: {exc}"
            else:
                state.version, state.paths = version, paths
                state.raw_paths = list(raw.get("paths") or [])
                state.raw_config = dict(raw.get("config") or {})
                state.reachable, state.last_ok, state.last_error = True, now, None
                return samples
        if state.reachable is not False or state.last_error != error:
            log.warning("media server %s: %s", server.id, error)
        state.reachable, state.last_error = False, str(error or "unreachable")
        return []

    def configured_paths(self, server_id: str) -> list[str] | None:
        """Names of the paths configured on a server read through an agent, as
        its agent last reported them (None: not known)."""
        state = self.states.get(server_id)
        return state.configured if state is not None else None

    def server_stream(self, source: Source) -> ServerStream | None:
        """The source's stream as a media server sees it (codec, size, ready)."""
        if source.media_instance_id and source.media_stream_id:
            state = self.states.get(source.media_instance_id)
            info = state.paths.get(source.media_stream_id) if state else None
            if info is None:
                return None
            return ServerStream(
                media_instance_id=source.media_instance_id,
                path=source.media_stream_id,
                ready=info.ready,
                codec=info.codec,
                width=info.width,
                height=info.height,
            )
        found = stream_path(source.media_srt_url)
        if found is None:
            return None
        host, path = found
        for server_id, state in self.states.items():
            info = state.paths.get(path)
            if info is not None and self._server_hosts.get(server_id) == host:
                return ServerStream(
                    media_instance_id=server_id,
                    path=path,
                    ready=info.ready,
                    codec=info.codec,
                    width=info.width,
                    height=info.height,
                )
        return None

    # --- internals ---------------------------------------------------------------------

    def _load(self) -> tuple[list[MediaMtxServer], list[Source]]:
        with self._session_factory() as session:
            servers = mediamtx.read_by_core(session)
            sources = list(session.scalars(select(Source)))
            session.expunge_all()
        self._server_hosts.update({s.id: match_host(s) for s in servers})
        return servers, sources

    def _store(self, samples: list[SrtSample], now: float) -> None:
        with self._session_factory() as session:
            session.add_all(samples)
            if now - self._last_purge >= PURGE_EVERY_S:
                limit = now - self._retention_s
                session.execute(delete(SrtSample).where(SrtSample.ts < limit))
                session.execute(delete(InstanceSample).where(InstanceSample.ts < limit))
                session.execute(delete(NodeMetric).where(NodeMetric.ts < limit))
                self._last_purge = now
            session.commit()


# --- reading and parsing a MediaMTX -----------------------------------------------------


async def fetch_report(http: httpx2.AsyncClient, server: MediaMtxServer) -> dict[str, Any]:
    """Read the MediaMTX API of a server (direct reading), in the same shape as
    the agent sends it (osmira_mediamtx.reader): reachable, error, info,
    config (srt, srtAddress only), paths, static_sources, srtconns."""
    try:
        info = await mediamtx_get(http, server, "/v3/info")
        paths = (await mediamtx_get(http, server, "/v3/paths/list?itemsPerPage=1000"))["items"]
        static: dict[str, Any] = {}
        for p in paths:
            if (p.get("source") or {}).get("type") != "srtSource":
                continue
            try:
                static[p["name"]] = await mediamtx_get(
                    http, server, f"/v3/paths/static-sources/get/{quote(p['name'])}"
                )
            except httpx2.HTTPStatusError:
                continue  # older MediaMTX without this endpoint, or source just gone
        conns = (await mediamtx_get(http, server, "/v3/srtconns/list?itemsPerPage=1000"))["items"]
    except (httpx2.HTTPError, ValueError, KeyError, TypeError) as exc:
        return {"reachable": False, "error": f"{type(exc).__name__}: {exc}"}
    return {
        "reachable": True,
        "error": None,
        "info": info,
        "paths": paths,
        "static_sources": static,
        "srtconns": conns,
    }


def parse_report(
    server_id: str, raw: dict[str, Any], source_of_path: dict[str, str], now: float
) -> tuple[str | None, dict[str, PathInfo], list[SrtSample]]:
    """MediaMTX version, paths and one sample per SRT link, from one report."""
    version = (raw.get("info") or {}).get("version")
    paths = list(raw.get("paths") or [])
    samples: list[SrtSample] = []
    for name, static in (raw.get("static_sources") or {}).items():
        stats = static.get("typeSpecific") or {}
        samples.append(
            _sample(
                now,
                server_id,
                "source",
                name,
                source_of_path.get(name),
                None,
                f"source:{static.get('created', '')}",
                stats.get("remoteAddr"),
                stats,
            )
        )
    for conn in raw.get("srtconns") or []:
        if conn.get("state") == "read":
            link, instance = "instance", instance_from_query(conn.get("query"))
        elif conn.get("state") == "publish":
            link, instance = "source", None
        else:
            continue
        samples.append(
            _sample(
                now,
                server_id,
                link,
                conn.get("path", ""),
                source_of_path.get(conn.get("path", "")),
                instance,
                conn.get("id"),
                conn.get("remoteAddr"),
                conn,
            )
        )
    return version, {p["name"]: _path_info(p) for p in paths}, samples


def match_host(server: MediaMtxServer) -> str:
    """Host that source SRT URLs use for this server: the API host when the
    Core reads it (as before), the SRT address host through an agent (its
    API is local to that machine)."""
    if server.node_id is None:
        return _host(server.api_url)
    return server.srt_address.rsplit(":", 1)[0].strip("[]")


def sources_by_path(server: MediaMtxServer, sources: Iterable[Source]) -> dict[str, str]:
    """MediaMTX path -> source id: sources declared on this server first, then
    sources whose SRT URL points to the server's host (override, older data)."""
    found: dict[str, str] = {}
    for source in sources:
        if source.media_instance_id == server.id and source.media_stream_id:
            found.setdefault(source.media_stream_id, source.id)
    host = match_host(server)
    for source in sources:
        url_path = stream_path(source.media_srt_url)
        if url_path is not None and url_path[0] == host:
            found.setdefault(url_path[1], source.id)
    return found


async def mediamtx_get(http: httpx2.AsyncClient, server: MediaMtxServer, path: str) -> Any:  # noqa: ANN401
    """GET on the MediaMTX API of a server (JSON), with its credentials if any."""
    auth = (server.api_username, server.api_password or "") if server.api_username else None
    response = await http.get(f"{server.api_url}{path}", auth=auth)
    response.raise_for_status()
    return response.json()


async def exposed_media(
    http: httpx2.AsyncClient,
    server: MediaMtxServer,
    sources: Iterable[Source],
    state: ServerState | None = None,
    now: float | None = None,
    pulled: "Iterable[PulledPath]" = (),
    cached: bool = False,
) -> ExposedMedia:
    """What the media server exposes: read live from its API when the Core
    reads it, else the last report of its agent (`state`, a few seconds old).
    `cached`: a server the Core reads gives its last periodic read too (the
    web page, reloaded every few seconds, never calls MediaMTX itself).
    `pulled`: paths pulled by Osmira on it (ADR 0027), with the agent's state."""
    pulled_out = pulled_states(pulled, state)
    ours = {p.path for p in pulled_out if p.state != "conflict"}
    users: dict[str, list[str]] = {}
    for source in sources:
        if source.media_instance_id == server.id and source.media_stream_id:
            users.setdefault(source.media_stream_id, []).append(source.id)
    seconds_since = None
    if server.node_id is not None or cached:
        if state is None or state.read_at is None:
            waiting = (
                "no report from the agent of its node yet"
                if server.node_id is not None
                else "not read by the Core yet"
            )
            return _not_exposed(server, waiting, pulled_out)
        if not state.reachable:
            return _not_exposed(server, state.last_error, pulled_out)
        now = time.time() if now is None else now
        seconds_since = round(max(0.0, now - state.read_at), 1)
        config, items = state.raw_config, state.raw_paths
    else:
        try:
            config = await mediamtx_get(http, server, "/v3/config/global/get")
            items = (await mediamtx_get(http, server, "/v3/paths/list?itemsPerPage=1000"))["items"]
        except (httpx2.HTTPError, ValueError, KeyError, TypeError) as exc:
            return _not_exposed(server, f"{type(exc).__name__}: {exc}")
    srt = str(config.get("srtAddress") or "")
    port = srt.rsplit(":", 1)[-1] if ":" in srt else ""
    detected = f"{match_host(server)}:{port}" if config.get("srt", True) and port else None
    paths = []
    for item in sorted(items, key=lambda i: i.get("name", "")):
        info = _path_info(item)
        paths.append(
            ExposedPath(
                name=item["name"],
                ready=info.ready,
                source_type=info.source_type,
                codec=info.codec,
                width=info.width,
                height=info.height,
                readers=len(item.get("readers") or []),
                sources=users.get(item["name"], []),
                origin="osmira" if item["name"] in ours else "mediamtx",
            )
        )
    return ExposedMedia(
        media_instance_id=server.id,
        reachable=True,
        error=None,
        srt_address_detected=detected,
        paths=paths,
        seconds_since=seconds_since,
        pulled=pulled_out,
    )


def pulled_states(pulled: "Iterable[PulledPath]", state: ServerState | None) -> list[PulledPathOut]:
    """The pulled paths with what the agent last reported of each one:
    "pending" until it does (or an agent whose module predates ADR 0027)."""
    reported = (state.pulled if state is not None else None) or {}
    out = []
    for p in pulled:
        seen = reported.get(p.path) or {}
        known = seen.get("state") in ("ok", "added", "readded", "conflict", "error")
        out.append(
            PulledPathOut(
                path=p.path,
                url=p.url,
                sources=list(p.sources),
                state=seen["state"] if known else "pending",
                error=seen.get("error") if known else None,
                readded=int(seen.get("readded") or 0) if known else 0,
                last_readded=seen.get("last_readded") if known else None,
            )
        )
    return out


def _not_exposed(
    server: MediaMtxServer, error: str | None, pulled: list[PulledPathOut] | None = None
) -> ExposedMedia:
    return ExposedMedia(
        media_instance_id=server.id,
        reachable=False,
        error=error,
        srt_address_detected=None,
        paths=[],
        pulled=pulled or [],
    )


def _path_info(path: dict[str, Any]) -> PathInfo:
    video = next(
        (t for t in path.get("tracks2") or [] if t.get("codec") in CODECS),
        None,
    )
    props = (video or {}).get("codecProps") or {}
    return PathInfo(
        ready=bool(path.get("ready")),
        source_type=(path.get("source") or {}).get("type"),
        codec=CODECS.get(video["codec"]) if video else None,
        width=_int(props.get("width")),
        height=_int(props.get("height")),
    )


def _sample(
    now: float,
    server_id: str,
    link: str,
    path: str,
    source_id: str | None,
    instance_id: str | None,
    connection_id: str | None,
    remote_addr: str | None,
    s: dict[str, Any],
) -> SrtSample:
    """One sample, from the receiver side (source link) or sender side (instance link)."""
    receiving = link == "source"
    return SrtSample(
        ts=now,
        media_instance_id=server_id,
        link=link,
        path=path,
        source_id=source_id,
        instance_id=instance_id,
        connection_id=connection_id,
        remote_addr=remote_addr,
        rtt_ms=_num(s.get("msRTT")),
        mbps=_num(s.get("mbpsReceiveRate" if receiving else "mbpsSendRate")),
        link_capacity_mbps=_num(s.get("mbpsLinkCapacity")),
        packets=_int(s.get("packetsReceived" if receiving else "packetsSent")),
        packets_lost=_int(s.get("packetsReceivedLoss" if receiving else "packetsSendLoss")),
        packets_retrans=_int(s.get("packetsReceivedRetrans" if receiving else "packetsRetrans")),
        # Receiver side, not packetsReceivedDrop: MediaMTX's SRT library counts
        # there every packet received but ignored, mostly duplicates of a
        # retransmission (docs/mesures/2026-11-28-srt-dropped-doublons.md).
        # Belated = arrived after its play time: missing at play time. A packet
        # that never arrives is not reported by MediaMTX (minimum of the damage).
        packets_dropped=_int(s.get("packetsReceivedBelated" if receiving else "packetsSendDrop")),
        buffer_ms=_num(s.get("msReceiveBuf" if receiving else "msSendBuf")),
    )


# --- reading the samples --------------------------------------------------------------


def latest_links(session: Session, active_s: float, now: float | None = None) -> list[SrtLink]:
    """Links seen in the last active_s seconds, with rates over their last interval."""
    now = time.time() if now is None else now
    rows = session.scalars(
        select(SrtSample).where(SrtSample.ts >= now - max(active_s * 3, 60)).order_by(SrtSample.ts)
    ).all()
    last: dict[tuple[str, str, str, str | None], SrtSample] = {}
    previous: dict[tuple[str, str, str, str | None], SrtSample] = {}
    for row in rows:
        key = (row.link, row.media_instance_id, row.path, row.connection_id)
        if key in last:
            previous[key] = last[key]
        last[key] = row
    links = [
        _link(row, previous.get(key), now) for key, row in last.items() if now - row.ts <= active_s
    ]
    return sorted(links, key=lambda x: (x.link, x.source_id or x.path, x.instance_id or ""))


def _link(row: SrtSample, prev: SrtSample | None, now: float) -> SrtLink:
    interval = loss = retrans = dropped = None
    if prev is not None and row.ts > prev.ts:
        interval = row.ts - prev.ts
        packets = _delta(row.packets, prev.packets)
        lost = _delta(row.packets_lost, prev.packets_lost)
        if packets and lost is not None:
            loss = round(100 * lost / packets, 3)
        sent_again = _delta(row.packets_retrans, prev.packets_retrans)
        if sent_again is not None:
            retrans = round(sent_again / interval, 2)
        dropped = _delta(row.packets_dropped, prev.packets_dropped)
    return SrtLink(
        link=row.link,  # "source" or "instance", checked by the schema
        media_instance_id=row.media_instance_id,
        path=row.path,
        source_id=row.source_id,
        instance_id=row.instance_id,
        remote_addr=row.remote_addr,
        seen=_iso(row.ts),
        seconds_since=round(max(0.0, now - row.ts), 1),
        rtt_ms=row.rtt_ms,
        mbps=row.mbps,
        link_capacity_mbps=row.link_capacity_mbps,
        buffer_ms=row.buffer_ms,
        interval_s=round(interval, 2) if interval else None,
        loss_percent=loss,
        retrans_per_s=retrans,
        dropped=dropped,
        packets=row.packets,
        packets_lost=row.packets_lost,
        packets_retrans=row.packets_retrans,
        packets_dropped=row.packets_dropped,
    )


def _delta(new: int | None, old: int | None) -> int | None:
    if new is None or old is None or new < old:  # counters restart with the connection
        return None
    return new - old
