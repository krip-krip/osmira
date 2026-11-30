"""FastAPI application entry point.

Run locally: uv run uvicorn osmiracore.main:app --reload
"""

import asyncio
import contextlib
import signal
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import httpx2
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import sessionmaker

from osmiracore import __version__
from osmiracore.api import (
    catalog,
    drivers,
    input_profiles,
    instances,
    links,
    matrix,
    media_servers,
    nodes,
    sources,
    srt,
    tally,
)
from osmiracore.db import init_db, make_engine
from osmiracore.services.errors import ConflictError, InvalidError, NotFoundError
from osmiracore.services.events import EventBus
from osmiracore.services.srt import SrtCollector
from osmiracore.settings import Settings, load_settings
from osmiracore.web import admin, media
from osmiracore.web import drivers as drivers_web
from osmiracore.web import links as links_web
from osmiracore.web import profiles as profiles_web
from osmiracore.web import routes as web
from osmiracore.web import tally as tally_web


def close_on_signals(callback: Callable[[], None]) -> None:
    """Call `callback` on SIGINT/SIGTERM, then the handler already in place.

    uvicorn installs its own handlers before starting the application, but
    only stops the application once every request has ended: the SSE streams
    must be told first (see EventBus.close). Signals can only be caught in the
    main thread; elsewhere (tests) nothing is done. uvicorn puts its original
    handlers back when it exits.
    """
    if threading.current_thread() is not threading.main_thread():
        return
    for sig in (signal.SIGINT, signal.SIGTERM):
        previous = signal.getsignal(sig)

        def handler(signum: int, frame: object, previous: object = previous) -> None:
            callback()
            if callable(previous):
                previous(signum, frame)

        signal.signal(sig, handler)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application. Tests pass their own settings (temporary database)."""
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = make_engine(settings.db_path)
        init_db(engine)
        app.state.session_factory = sessionmaker(engine, expire_on_commit=False)
        app.state.bus = EventBus(asyncio.get_running_loop())
        close_on_signals(app.state.bus.close)  # end the SSE streams first at shutdown
        with app.state.session_factory() as session:
            app.state.bus.sync(session)  # remember the starting state of every instance
        # SRT statistics from the media servers (ADR 0010). Local servers: no proxy.
        async with httpx2.AsyncClient(timeout=3.0, trust_env=False) as http:
            app.state.http = http  # also used for live MediaMTX queries
            app.state.srt_collector = SrtCollector(
                app.state.session_factory,
                http,
                interval_s=settings.srt_interval_s,
                retention_days=settings.srt_retention_days,
            )
            stop = asyncio.Event()
            task = None
            if settings.srt_collector:
                task = asyncio.create_task(app.state.srt_collector.run(stop), name="srt")
            yield
            app.state.bus.close()
            stop.set()
            if task is not None:
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.wait_for(task, 5)
        engine.dispose()

    app = FastAPI(title="OsmiraCore", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.started_at = time.time()  # default start of the Links period

    @app.exception_handler(NotFoundError)
    async def not_found(_request: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(ConflictError)
    async def conflict(_request: Request, exc: ConflictError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(InvalidError)
    async def invalid(_request: Request, exc: InvalidError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.get("/api/health")
    def health() -> dict[str, str]:
        """Liveness check, also reports the running version."""
        return {"status": "ok", "version": __version__}

    app.include_router(sources.router)
    app.include_router(drivers.router)
    app.include_router(catalog.router)
    app.include_router(nodes.router)
    app.include_router(instances.router)
    app.include_router(input_profiles.router)
    app.include_router(matrix.router)
    app.include_router(media_servers.router)
    app.include_router(srt.router)
    app.include_router(links.router)
    app.include_router(tally.router)
    app.include_router(web.router)
    app.include_router(admin.router)
    app.include_router(profiles_web.router)
    app.include_router(media.router)
    app.include_router(links_web.router)
    app.include_router(tally_web.router)
    app.include_router(drivers_web.router)
    app.mount("/static", StaticFiles(directory=web.STATIC_DIR), name="static")
    return app


app = create_app()
