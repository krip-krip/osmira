"""Codec of a source, as far as the Core knows it (ADR 0020).

In this order: the codec declared on the source, else the codec its media
server sees (MediaMTX), else the codec an instance reports while it decodes
it. None: not known yet ("auto" source nobody has seen).
"""

from sqlalchemy.orm import Session

from osmiracore.models import Source
from osmiracore.schemas import ReceivedMedia
from osmiracore.services import status as heartbeat
from osmiracore.services.nodes import CodecOf
from osmiracore.services.srt import SrtCollector


def lookup(session: Session, collector: SrtCollector | None, timeout_s: float) -> CodecOf:
    """A function giving the known codec of a source, for one request. The
    instances' reports are only read when a source needs them."""
    received: dict[str, ReceivedMedia] | None = None

    def codec_of(source: Source) -> str | None:
        nonlocal received
        if source.media_codec:
            return source.media_codec
        if collector is not None:
            stream = collector.server_stream(source)
            if stream is not None and stream.codec:
                return stream.codec
        if received is None:
            received = heartbeat.received_media(session, timeout_s)
        seen = received.get(source.id)
        return seen.codec if seen is not None else None

    return codec_of
