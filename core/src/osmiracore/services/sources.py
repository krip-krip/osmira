"""Source management."""

from sqlalchemy import select
from sqlalchemy.orm import Session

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
from osmiracore.services import catalog
from osmiracore.services.errors import ConflictError, NotFoundError

# A stream announced at 50 i/s is measured between ~49 and ~51.
FPS_TOLERANCE = 2.0


def to_out(
    source: Source, received: ReceivedMedia | None = None, server_stream: ServerStream | None = None
) -> SourceOut:
    """Public view of a source: the password is never returned.

    `received`: what an online instance currently receives (see services.status).
    `server_stream`: the stream as a media server sees it (see services.srt).
    """
    media = MediaOut(
        via=source.media_via,  # validated on write
        media_instance_id=source.media_instance_id,
        path=source.media_path,
        mode=source.direct_mode or "caller",
        host=source.direct_host,
        port=source.direct_port,
        srt_url=source.media_srt_url,
        srt_url_computed=computed_url(source, srt_address_of(source.media_instance)),
        srt_url_overridden=source.srt_url_override is not None,
        type=source.media_type,  # validated on write
        latency_ms=source.media_latency_ms,
        codec=source.media_codec,
        width=source.media_width,
        height=source.media_height,
        fps=source.media_fps,
    )
    return SourceOut(
        id=source.id,
        label=source.label,
        media=media,
        received=received,
        server_stream=server_stream,
        warnings=media_warnings(media, received, server_stream),
        control=ControlOut(
            driver=source.control_driver,
            host=source.control_host,
            port=source.control_port,
            username=source.control_username,
            options=source.control_options,
            password_set=bool(source.control_password),
        ),
    )


def media_warnings(
    media: Media, received: ReceivedMedia | None, server: ServerStream | None = None
) -> list[str]:
    """Declared values (not auto) that differ from the stream actually received."""
    warnings = []
    if media.codec and server and server.codec and media.codec != server.codec:
        warnings.append(f"declared {media.codec}, media server has {server.codec}")
    if received is None:
        return warnings
    if media.width and media.height and received.width and received.height:
        if (media.width, media.height) != (received.width, received.height):
            warnings.append(
                f"declared {media.width}x{media.height}, "
                f"received {received.width}x{received.height}"
            )
    if media.fps and received.fps and abs(media.fps - received.fps) > FPS_TOLERANCE:
        warnings.append(f"declared {media.fps} fps, received {received.fps:.1f} fps")
    return warnings


def list_sources(session: Session) -> list[Source]:
    return list(session.scalars(select(Source).order_by(Source.id)))


def get_source(session: Session, source_id: str) -> Source:
    source = session.get(Source, source_id)
    if source is None:
        raise NotFoundError(f"source '{source_id}' not found")
    return source


def create_source(session: Session, data: SourceCreate) -> Source:
    if session.get(Source, data.id) is not None:
        raise ConflictError(f"source '{data.id}' already exists")
    source = Source(id=data.id, control_password=None)
    _apply(session, source, data)  # fill it before adding: no half-filled row
    session.add(source)
    session.commit()
    return source


def update_source(session: Session, source_id: str, data: SourceUpdate) -> Source:
    source = get_source(session, source_id)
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
    """SRT URL built from the source's via settings (None if something is
    missing); `srt_address`: that of its media server, for via "media_server"."""
    if source.media_via == "media_server":
        if not srt_address or not source.media_path:
            return None
        return f"srt://{srt_address}?mode=caller&streamid=read:{source.media_path}"
    if not source.direct_port:
        return None
    if source.direct_mode == "listener":
        # The instance waits for the source; host = local address to bind (optional).
        return f"srt://{source.direct_host or ''}:{source.direct_port}?mode=listener"
    if not source.direct_host:
        return None
    return f"srt://{source.direct_host}:{source.direct_port}?mode=caller"


def refresh_url(source: Source) -> None:
    """Recompute the effective URL (after a change of via or media server)."""
    url = source.srt_url_override or computed_url(source, srt_address_of(source.media_instance))
    if url is None:
        raise ConflictError(f"source '{source.id}': no SRT URL can be computed")
    source.media_srt_url = url


def sources_of_server(session: Session, instance_id: str) -> list[Source]:
    """Sources read through this media server (instance of module mediamtx)."""
    query = select(Source).where(Source.media_instance_id == instance_id).order_by(Source.id)
    return list(session.scalars(query))


def _apply(session: Session, source: Source, data: SourceUpdate) -> None:
    """Copy request data onto the table row (full replacement, except the password)."""
    media = data.media
    source.label = data.label
    source.media_via = media.via
    if media.via == "media_server":
        server = session.get(Instance, media.media_instance_id)
        if server is None or server.module != "mediamtx":
            raise NotFoundError(f"media server '{media.media_instance_id}' not found")
        source.media_instance = server
        source.media_path = media.path
        source.direct_mode = source.direct_host = source.direct_port = None
    else:
        source.media_instance = None
        source.media_path = None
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
    source.media_width = media.width
    source.media_height = media.height
    source.media_fps = media.fps
    source.control_driver = data.control.driver
    source.control_host = data.control.host
    source.control_port = data.control.port
    source.control_username = data.control.username
    source.control_options = catalog.check_options(
        session, data.control.driver, data.control.options
    )
    if data.control.password is not None:
        source.control_password = data.control.password or None
