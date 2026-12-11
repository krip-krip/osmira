"""Command line entry point: uv run osmira-agent -c agent.toml"""

import argparse
import asyncio
import contextlib
import logging
import logging.handlers
import signal
from pathlib import Path

import httpx2

from osmira_agent import __version__, legacy
from osmira_agent.agent import Agent
from osmira_agent.core_client import CoreClient
from osmira_agent.discovery import discover
from osmira_agent.settings import Settings, load_settings
from osmira_agent.store import NodeConfigStore

log = logging.getLogger(__name__)

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
LOG_FILE_BYTES = 5 * 1024 * 1024
LOG_FILE_COUNT = 5


def log_to_file(log_dir: Path) -> logging.Handler:
    """Also write the log to log_dir/agent.log, 5 files of 5 MB at most. If
    Windows refuses a rotation (file open elsewhere), the handler reports it
    and the agent goes on."""
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        log_dir / "agent.log",
        maxBytes=LOG_FILE_BYTES,
        backupCount=LOG_FILE_COUNT - 1,
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    logging.getLogger().addHandler(handler)
    return handler


def _stop_on_signals(stop: asyncio.Event) -> None:
    """Ctrl+C and SIGTERM stop the agent cleanly (instances left safe)."""
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows: no signal handlers in the event loop
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))


async def run(settings: Settings) -> None:
    stop = asyncio.Event()
    _stop_on_signals(stop)
    adapters = discover()
    log.info("adapters on this node: %s", ", ".join(sorted(adapters)) or "none")
    for table in sorted(set(settings.modules) - set(adapters)):
        log.warning("[%s] in the settings: no such module on this node", table)
    legacy.migrate_state(settings.state_dir)
    async with httpx2.AsyncClient(
        base_url=settings.core_url, timeout=settings.request_timeout_s
    ) as core:
        agent = Agent(
            settings,
            CoreClient(core, settings.node_id),
            NodeConfigStore(settings.state_dir),
            adapters,
        )
        await agent.run(stop)


def main() -> None:
    parser = argparse.ArgumentParser(description="Osmira agent (one per node)")
    parser.add_argument(
        "-c", "--config", type=Path, default=Path("agent.toml"), help="settings file (TOML)"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    # One line per request every poll_interval_s would flood the journal.
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    settings = load_settings(args.config)
    if settings.log_dir is not None:
        log_to_file(settings.log_dir)
    log.info("osmira-agent %s, node %s, Core %s", __version__, settings.node_id, settings.core_url)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run(settings))


if __name__ == "__main__":
    main()
