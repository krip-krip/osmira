"""Source management."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from osmiracore import ids
from osmiracore.models import Instance, Source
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


def create_source(session: Session, data: SourceCreate) -> Source:
    if data.id is not None and session.get(Source, data.id) is not None:
        raise ConflictError(f"source '{data.id}' already exists")
    labels.check_free(session, Source, data.label, "source")
    source_id = data.id or ids.new_id(ids.SOURCE, lambda i: session.get(Source, i) is not None)
    source = Source(id=source_id, control_password=None)
    _apply(session, source, data)  # fill it before adding: no half-filled row
    session.add(source)
    session.commit()
    return source


def update_source(session: Session, source_id: str, data: SourceUpdate) -> Source:
    source = get_source(session, source_id)
    labels.check_free(session, Source, data.label, "source", source_id)
    _apply(session, source, data)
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


def _apply(session: Session, source: Source, data: SourceUpdate) -> None:
    """Copy request data onto the table row (full replacement, except the password)."""
    media = data.media
    source.label = data.label.strip()
    source.media_path = media.path
    if media.path == "media_server":
        server = session.get(Instance, media.media_instance_id)
        if server is None or server.module != "mediamtx":
            raise NotFoundError(f"media server '{media.media_instance_id}' not found")
        source.media_instance = server
        source.media_stream_id = media.stream_id
        source.direct_mode = source.direct_host = source.direct_port = None
    else:
        source.media_instance = None
        source.media_stream_id = None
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
