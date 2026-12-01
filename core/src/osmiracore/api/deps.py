"""Shared FastAPI dependencies."""

from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from osmiracore.db import get_session
from osmiracore.services import codecs
from osmiracore.services.events import EventBus
from osmiracore.services.nodes import CodecOf
from osmiracore.services.srt import SrtCollector
from osmiracore.settings import Settings

SessionDep = Annotated[Session, Depends(get_session)]


def get_bus(request: Request) -> EventBus:
    return request.app.state.bus


# Every route that changes the database calls bus.sync(session) afterwards,
# so that connected instances hear about it.
BusDep = Annotated[EventBus, Depends(get_bus)]


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_collector(request: Request) -> SrtCollector:
    return request.app.state.srt_collector


CollectorDep = Annotated[SrtCollector, Depends(get_collector)]


def get_codec_of(session: SessionDep, settings: SettingsDep, collector: CollectorDep) -> CodecOf:
    """Known codec of a source, for this request (H.264 limit, ADR 0020)."""
    return codecs.lookup(session, collector, settings.online_timeout_s)


CodecsDep = Annotated[CodecOf, Depends(get_codec_of)]
