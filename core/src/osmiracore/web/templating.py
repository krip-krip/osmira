"""Jinja2 templates and static files of the web interface."""

import hashlib
from pathlib import Path

from fastapi.templating import Jinja2Templates

from osmiracore import __version__

TEMPLATES = Jinja2Templates(directory=Path(__file__).parent / "templates")
STATIC_DIR = Path(__file__).parent / "static"

_versions: dict[str, tuple[float, str]] = {}  # file name -> (mtime, short hash)


def static_url(name: str) -> str:
    """/static/<name>?v=<hash of its content>: a browser reloads the file as
    soon as it changes instead of keeping an old copy in its cache."""
    path = STATIC_DIR / name
    mtime = path.stat().st_mtime
    cached = _versions.get(name)
    if cached is None or cached[0] != mtime:
        cached = (mtime, hashlib.sha256(path.read_bytes()).hexdigest()[:10])
        _versions[name] = cached
    return f"/static/{name}?v={cached[1]}"


TEMPLATES.env.globals["static_url"] = static_url


def ago(seconds: float | None) -> str:
    """12 s ago, 5 min ago, 3 h ago, 2 d ago."""
    if seconds is None:
        return "never"
    if seconds < 60:
        return f"{seconds:.0f} s ago"
    if seconds < 3600:
        return f"{seconds / 60:.0f} min ago"
    if seconds < 86400:
        return f"{seconds / 3600:.0f} h ago"
    return f"{seconds / 86400:.0f} d ago"


TEMPLATES.env.filters["ago"] = ago


def duration(seconds: float | None) -> str:
    """1 h 05 min, 12 min 30 s, 45 s."""
    if seconds is None:
        return "–"
    seconds = int(seconds)
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    if h:
        return f"{h} h {m:02d} min"
    if m:
        return f"{m} min {s:02d} s"
    return f"{s} s"


def num(value: float | int | None, digits: int = 1) -> str:
    """Number for tables: thousands separated, – when unknown."""
    if value is None:
        return "–"
    if isinstance(value, int):
        return f"{value:,}".replace(",", " ")
    return f"{value:,.{digits}f}".replace(",", " ")


TEMPLATES.env.filters["duration"] = duration
TEMPLATES.env.filters["num"] = num


def option_default(value: object) -> str:
    """Default of a driver option, as shown next to its field ("" = none)."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    return "" if value is None else str(value)


TEMPLATES.env.filters["option_default"] = option_default

TEMPLATES.env.globals["core_version"] = __version__
