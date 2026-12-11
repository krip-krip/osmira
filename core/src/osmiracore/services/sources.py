"""Source management."""

from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from osmiracore import ids
from osmiracore.models import Instance, Right, Selection, Source
from osmiracore.schemas import (
    ControlOut,
    Media,
    MediaOut,
    ReceivedMedia,
    ServerStream,
    SourceCreate,
    SourceOut,
    SourceUpdate,
)
from osmiracore.services import catalog, labels
from osmiracore.services.errors import ConflictError, NotFoundError

# Names of the paths configured on a media server, from the last report of
# its agent (None: not known). Lets a pulled source be checked against them.
ConfiguredPaths = Callable[[str], list[str] | None]


def _unknown(_server_id: str) -> list[str] | None:
    return None


def to_out(
    source: Source, received: ReceivedMedia | None = None, server_stream: ServerStream | None = None
) -> SourceOut:
    """Public view of a source: the password is never returned.

    `received`: what an online instance currently receives (see services.status).
    `server_stream`: the stream as a media server sees it (see services.srt).
    """
    media = MediaOut(
        path=source.media_path,  # validated on write
        media_instance_id=source.media_instance_id,
        stream_id=source.media_stream_id,
        pull_url=source.media_pull_url,
        mode=source.direct_mode or "caller",
        host=source.direct_host,
        port=source.direct_port,
        srt_url=source.media_srt_url,
        srt_url_computed=computed_url(source, srt_address_of(source.media_instance)),
        srt_url_overridden=source.srt_url_override is not None,
        type=source.media_type,  # validated on write
        latency_ms=source.media_latency_ms,
        codec=source.media_codec,
    )
    return SourceOut(
        id=source.id,
        label=source.label,
        media=media,
        received=received,
        server_stream=server_stream,
        warnings=media_warnings(media, server_stream),
        control=ControlOut(
            driver=source.control_driver,
            host=source.control_host,
            port=source.control_port,
            username=source.control_username,
            options=source.control_options,
            password_set=bool(source.control_password),
        ),
    )


def media_warnings(media: Media, server: ServerStream | None = None) -> list[str]:
    """A declared codec (not auto) that differs from the stream the media server has."""
    warnings = []
    if media.codec and server and server.codec and media.codec != server.codec:
        warnings.append(f"declared {media.codec}, media server has {server.codec}")
    return warnings


def list_sources(session: Session) -> list[Source]:
    return list(session.scalars(select(Source).order_by(func.lower(Source.label))))


def get_source(session: Session, source_id: str) -> Source:
    source = session.get(Source, source_id)
    if source is None:
        raise NotFoundError(f"source '{source_id}' not found")
    return source


def create_source(
    session: Session, data: SourceCreate, configured: ConfiguredPaths = _unknown
) -> Source:
    if data.id is not None and session.get(Source, data.id) is not None:
        raise ConflictError(f"source '{data.id}' already exists")
    labels.check_free(session, Source, data.label, "source")
    source_id = data.id or ids.new_id(ids.SOURCE, lambda i: session.get(Source, i) is not None)
    source = Source(id=source_id, control_password=None)
    _apply(session, source, data, configured)  # fill it before adding: no half-filled row
    session.add(source)
    session.commit()
    return source


def update_source(
    session: Session, source_id: str, data: SourceUpdate, configured: ConfiguredPaths = _unknown
) -> Source:
    source = get_source(session, source_id)
    labels.check_free(session, Source, data.label, "source", source_id)
    _apply(session, source, data, configured)
    session.commit()
    return source


def delete_source(session: Session, source_id: str) -> None:
    session.delete(get_source(session, source_id))
    session.commit()


def srt_address_of(server: Instance | None) -> str | None:
    """host:port where instances read a media server (mediamtx instance) over SRT."""
    return (server.settings or {}).get("srt_address") if server is not None else None


def computed_url(source: Source, srt_address: str | None) -> str | None:
    """SRT URL built from the source's path settings (None if something is
    missing); `srt_address`: that of its media server, for path "media_server"."""
    if source.media_path == "media_server":
        if not srt_address or not source.media_stream_id:
            return None
        return f"srt://{srt_address}?mode=caller&streamid=read:{source.media_stream_id}"
    if not source.direct_port:
        return None
    if source.direct_mode == "listener":
        # The instance waits for the source; host = local address to bind (optional).
        return f"srt://{source.direct_host or ''}:{source.direct_port}?mode=listener"
    if not source.direct_host:
        return None
    return f"srt://{source.direct_host}:{source.direct_port}?mode=caller"


def refresh_url(source: Source) -> None:
    """Recompute the effective URL (after a change of path or media server)."""
    url = source.srt_url_override or computed_url(source, srt_address_of(source.media_instance))
    if url is None:
        raise ConflictError(f"source {labels.named(source)}: no SRT URL can be computed")
    source.media_srt_url = url


def sources_of_server(session: Session, instance_id: str) -> list[Source]:
    """Sources read through this media server (instance of module mediamtx)."""
    query = (
        select(Source)
        .where(Source.media_instance_id == instance_id)
        .order_by(func.lower(Source.label))
    )
    return list(session.scalars(query))


@dataclass
class PulledPath:
    """A path a media server pulls for Osmira, and the sources asking for it."""

    path: str
    url: str
    sources: list[str] = field(default_factory=list)


def pulled_paths(session: Session, server_id: str) -> list[PulledPath]:
    """Paths the agent of this media server keeps (ADR 0027), sorted by name."""
    wanted: dict[str, PulledPath] = {}
    for source in sources_of_server(session, server_id):
        if source.media_pull_url and source.media_stream_id:
            entry = wanted.setdefault(
                source.media_stream_id,
                PulledPath(source.media_stream_id, source.media_pull_url),
            )
            entry.sources.append(source.id)
    return [wanted[path] for path in sorted(wanted)]


def delete_message(session: Session, source: Source) -> str:
    """Confirmation before deleting a source (web interface)."""
    text = f"Delete {source.label}? Its instance rights and matrix selections go with it."
    note = pull_removal_note(session, source)
    return f"{text} {note}" if note else text


def pull_removal_note(session: Session, source: Source) -> str | None:
    """What stopping the pull of this source cuts (ADR 0027): its path leaves
    MediaMTX, unless another source still pulls it. None: nothing removed."""
    if not source.media_pull_url or not source.media_stream_id or source.media_instance is None:
        return None
    sharing = [
        p
        for p in pulled_paths(session, source.media_instance.id)
        if p.path == source.media_stream_id and p.sources != [source.id]
    ]
    if sharing:
        return None
    readers = sorted(
        {
            right_instance.label
            for right_instance in session.scalars(
                select(Instance)
                .join(Right, Right.instance_id == Instance.id)
                .where(Right.source_id == source.id, Right.view | Right.decode)
            )
        },
        key=str.lower,
    )
    shown = [
        f"{label} output {output}"
        for label, output in session.execute(
            select(Instance.label, Selection.output)
            .join(Selection, Selection.instance_id == Instance.id)
            .where(Selection.source_id == source.id)
            .order_by(func.lower(Instance.label), Selection.output)
        )
    ]
    where = f"Path {source.media_stream_id} is removed from {source.media_instance.label}"
    read = f"read by {', '.join(readers)}" if readers else "read by no instance"
    return f"{where}: {read}" + (f"; shown on {', '.join(shown)}." if shown else ".")


def _check_pull(
    session: Session, source: Source, server: Instance, media: Media, configured: ConfiguredPaths
) -> None:
    """A pulled source (ADR 0027): its server is read by an agent, and its
    path is neither a path of the MediaMTX configuration nor pulled from
    another URL."""
    path = media.stream_id
    if server.node_id is None:
        raise ConflictError(
            f"media server {labels.named(server)} is read directly by the Core: a pulled "
            "source needs a media server read through the agent of its machine"
        )
    others = [p for p in pulled_paths(session, server.id) if p.path == path]
    mine = [p for p in others if p.sources == [source.id]]
    if any(p.url != media.pull_url for p in others if p not in mine):
        raise ConflictError(
            f"path {path} of media server {labels.named(server)} is already pulled from "
            "another URL by another source"
        )
    if not others and path in (configured(server.id) or []):
        raise ConflictError(
            f"path {path} is in the MediaMTX configuration of media server "
            f"{labels.named(server)}: choose another path name, or read it without pull_url"
        )


def _apply(
    session: Session, source: Source, data: SourceUpdate, configured: ConfiguredPaths = _unknown
) -> None:
    """Copy request data onto the table row (full replacement, except the password)."""
    media = data.media
    source.label = data.label.strip()
    source.media_path = media.path
    if media.path == "media_server":
        server = session.get(Instance, media.media_instance_id)
        if server is None or server.module != "mediamtx":
            raise NotFoundError(f"media server '{media.media_instance_id}' not found")
        if media.pull_url:
            _check_pull(session, source, server, media, configured)
        source.media_instance = server
        source.media_stream_id = media.stream_id
        source.media_pull_url = media.pull_url
        source.direct_mode = source.direct_host = source.direct_port = None
    else:
        source.media_instance = None
        source.media_stream_id = None
        source.media_pull_url = None
        source.direct_mode = media.mode
        source.direct_host = media.host
        source.direct_port = media.port
    computed = computed_url(source, srt_address_of(source.media_instance))
    # Sending back the computed URL (e.g. copied from a GET) is not an override.
    source.srt_url_override = media.srt_url if media.srt_url != computed else None
    refresh_url(source)
    source.media_type = media.type
    source.media_latency_ms = media.latency_ms
    source.media_codec = media.codec
    source.control_driver = data.control.driver
    source.control_host = data.control.host
    source.control_port = data.control.port
    source.control_username = data.control.username
    source.control_options = catalog.check_options(
        session, data.control.driver, data.control.options
    )
    if data.control.password is not None:
        source.control_password = data.control.password or None
