"""Declarative camera drivers: a description of the protocol, not code (ADR 0018).

A definition is JSON written in the Core (Drivers page) and sent to the
stations in the control block of their configuration. It says how to build
the request of each command and how to read the answer; the agent's
declarative engine (declarative.py) sends it. Nothing in a definition is
evaluated: placeholders are replaced by our own parser. Format:
docs/drivers/declarative.md.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

NAME = re.compile(r"^[a-z0-9_]{1,32}$")
# {variable:encoding}; "{{" and "}}" are literal braces.
PLACEHOLDER = re.compile(r"\{([a-z_]+):([a-z0-9_]+)\}")
FORMAT = re.compile(r"^0?[1-9]?[dxX]$")  # d, 02d, 02X, 4x...

# Variables each command gives to its templates, and the kind of encoding they need.
COMMANDS: dict[str, dict[str, str]] = {
    "pan_tilt": {"pan": "scale", "tilt": "scale"},
    "zoom": {"speed": "scale"},
    "focus": {"speed": "scale"},
    "preset_recall": {"number": "offset"},
    "preset_store": {"number": "offset"},
    "autofocus": {"on": "bool"},
    "stop": {},
}
MAX_TEXT = 500  # one template, one regular expression


class DefinitionError(ValueError):
    """The definition is not valid; the message says where (path: reason)."""


@dataclass(frozen=True)
class Scale:
    """A speed -1..1 to min..max, `center` = stop (negative side: min)."""

    min: int
    center: int
    max: int
    format: str = "d"

    def encode(self, value: float) -> str:
        value = max(-1.0, min(1.0, value))
        span = self.center - self.min if value < 0 else self.max - self.center
        return _format(self.center + round(value * span), self.format)


@dataclass(frozen=True)
class Offset:
    """A preset number (first..first+count-1) plus `offset` (e.g. -1: preset 1 = 00)."""

    first: int
    count: int
    offset: int = 0
    format: str = "d"

    def encode(self, value: int) -> str:
        if not self.first <= value < self.first + self.count:
            raise ValueError(f"preset {value} out of range ({self.first} to {self.last})")
        return _format(value + self.offset, self.format)

    @property
    def last(self) -> int:
        return self.first + self.count - 1


@dataclass(frozen=True)
class Bool:
    true: str
    false: str

    def encode(self, value: bool) -> str:
        return self.true if value else self.false


Encoding = Scale | Offset | Bool
_KINDS: dict[str, type[Encoding]] = {"scale": Scale, "offset": Offset, "bool": Bool}


@dataclass(frozen=True)
class Template:
    """A text with {variable:encoding} placeholders, checked when parsed."""

    text: str

    def render(self, values: Mapping[str, Any], encodings: Mapping[str, Encoding]) -> str:
        def one(match: re.Match[str]) -> str:
            variable, encoding = match.groups()
            return encodings[encoding].encode(values[variable])  # type: ignore[arg-type]

        out: list[str] = []
        for part in re.split(r"(\{\{|\}\})", self.text):
            if part in ("{{", "}}"):
                out.append(part[0])
            else:
                out.append(PLACEHOLDER.sub(one, part))
        return "".join(out)


@dataclass(frozen=True)
class Command:
    method: Literal["GET", "POST"]
    path: Template
    query: tuple[tuple[str, Template], ...] = ()
    body: Template | None = None
    content_type: str | None = None


@dataclass(frozen=True)
class ErrorRule:
    """An answer matching `match` is an error; group 1 picks the message."""

    match: re.Pattern[str]
    messages: tuple[tuple[str, str], ...] = ()

    def message(self, answer: str) -> str | None:
        found = self.match.search(answer)
        if found is None:
            return None
        key = found.group(1) if found.groups() else ""
        return dict(self.messages).get(key or "", "error")


@dataclass(frozen=True)
class Transport:
    port: int = 80
    timeout_ms: int = 1000
    min_interval_ms: int = 50
    auth: Literal["none", "basic", "digest"] = "digest"
    keep_alive: bool = False


@dataclass(frozen=True)
class Definition:
    name: str
    label: str
    transport: Transport
    encodings: Mapping[str, Encoding]
    commands: Mapping[str, Command]
    ok_status: tuple[int, ...] = (200,)
    error: ErrorRule | None = None
    raw: Mapping[str, Any] = field(default_factory=dict, compare=False)

    @property
    def presets(self) -> int:
        """Number of presets: from the encoding the preset commands use."""
        for name in ("preset_recall", "preset_store"):
            command = self.commands.get(name)
            if command is not None:
                for encoding in _encodings_used(command):
                    found = self.encodings[encoding]
                    if isinstance(found, Offset):
                        return found.count
        return 0


def parse(data: object) -> Definition:
    """Check a definition (JSON already decoded) and build it. Raises
    DefinitionError with the path of the first problem."""
    root = _obj(data, "definition")
    _only(root, {"name", "label", "transport", "values", "commands", "response"}, "definition")
    name = _text(root.get("name"), "name")
    if not NAME.match(name):
        raise DefinitionError("name: letters a-z, digits and _ only, 32 at most")
    label = _text(root.get("label", name), "label")
    transport = _transport(root.get("transport", {}))
    encodings = {
        _key(key, "values"): _encoding(spec, f"values.{key}")
        for key, spec in _obj(root.get("values", {}), "values").items()
    }
    raw_commands = _obj(root.get("commands"), "commands")
    unknown = set(raw_commands) - set(COMMANDS)
    if unknown:
        raise DefinitionError(
            f"commands: unknown command {sorted(unknown)[0]!r} (known: {', '.join(COMMANDS)})"
        )
    if "pan_tilt" not in raw_commands:
        raise DefinitionError("commands: 'pan_tilt' is required")
    commands = {
        key: _command(spec, key, encodings, f"commands.{key}") for key, spec in raw_commands.items()
    }
    ok_status, error = _response(root.get("response", {}))
    return Definition(
        name=name,
        label=label,
        transport=transport,
        encodings=encodings,
        commands=commands,
        ok_status=ok_status,
        error=error,
        raw=root,
    )


# --- parsing helpers --------------------------------------------------------------


def _format(value: int, spec: str) -> str:
    return format(value, spec)


def _obj(value: object, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DefinitionError(f"{where}: must be an object")
    return value


def _only(value: Mapping[str, Any], allowed: set[str], where: str) -> None:
    unknown = set(value) - allowed
    if unknown:
        raise DefinitionError(f"{where}: unknown field {sorted(unknown)[0]!r}")


def _text(value: object, where: str, empty: bool = False) -> str:
    if not isinstance(value, str) or (not empty and not value) or len(value) > MAX_TEXT:
        raise DefinitionError(f"{where}: must be a text (1 to {MAX_TEXT} characters)")
    return value


def _key(value: str, where: str) -> str:
    if not NAME.match(value):
        raise DefinitionError(f"{where}: {value!r}: letters a-z, digits and _ only")
    return value


def _int(spec: Mapping[str, Any], key: str, where: str, default: int | None = None) -> int:
    value = spec.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise DefinitionError(f"{where}.{key}: must be a whole number")
    return value


def _transport(data: object) -> Transport:
    spec = _obj(data, "transport")
    _only(
        spec, {"type", "port", "timeout_ms", "min_interval_ms", "auth", "keep_alive"}, "transport"
    )
    if spec.get("type", "http") != "http":
        raise DefinitionError("transport.type: only 'http' for now")
    port = _int(spec, "port", "transport", 80)
    timeout = _int(spec, "timeout_ms", "transport", 1000)
    interval = _int(spec, "min_interval_ms", "transport", 50)
    if not 1 <= port <= 65535:
        raise DefinitionError("transport.port: 1 to 65535")
    if not 50 <= timeout <= 30_000:
        raise DefinitionError("transport.timeout_ms: 50 to 30000")
    if not 0 <= interval <= 5000:
        raise DefinitionError("transport.min_interval_ms: 0 to 5000")
    auth = spec.get("auth", "digest")
    if auth not in ("none", "basic", "digest"):
        raise DefinitionError("transport.auth: 'none', 'basic' or 'digest'")
    keep_alive = spec.get("keep_alive", False)
    if not isinstance(keep_alive, bool):
        raise DefinitionError("transport.keep_alive: true or false")
    return Transport(port, timeout, interval, auth, keep_alive)


def _encoding(data: object, where: str) -> Encoding:
    spec = _obj(data, where)
    kind = spec.get("type")
    if kind not in _KINDS:
        raise DefinitionError(f"{where}.type: 'scale', 'offset' or 'bool'")
    fmt = spec.get("format", "d")
    if kind != "bool" and (not isinstance(fmt, str) or not FORMAT.match(fmt)):
        raise DefinitionError(f"{where}.format: like 'd', '02d', '02X' (decimal or hex)")
    if kind == "scale":
        _only(spec, {"type", "min", "center", "max", "format"}, where)
        low, mid, high = (_int(spec, k, where) for k in ("min", "center", "max"))
        if not low <= mid <= high or low == high:
            raise DefinitionError(f"{where}: needs min <= center <= max, min < max")
        return Scale(low, mid, high, fmt)
    if kind == "offset":
        _only(spec, {"type", "first", "count", "offset", "format"}, where)
        first, count = _int(spec, "first", where, 1), _int(spec, "count", where)
        if count < 1 or count > 1000:
            raise DefinitionError(f"{where}.count: 1 to 1000")
        return Offset(first, count, _int(spec, "offset", where, 0), fmt)
    _only(spec, {"type", "true", "false"}, where)
    return Bool(
        _text(spec.get("true"), f"{where}.true"), _text(spec.get("false"), f"{where}.false")
    )


def _template(
    value: object, where: str, variables: Mapping[str, str], encodings: Mapping[str, Encoding]
) -> Template:
    text = _text(value, where, empty=True)
    for part in re.split(r"\{\{|\}\}", text):
        for variable, encoding in PLACEHOLDER.findall(part):
            if variable not in variables:
                allowed = ", ".join(variables) or "none"
                raise DefinitionError(f"{where}: no {variable!r} here (variables: {allowed})")
            if encoding not in encodings:
                raise DefinitionError(f"{where}: unknown value encoding {encoding!r}")
            kind = next(k for k, c in _KINDS.items() if isinstance(encodings[encoding], c))
            if kind != variables[variable]:
                raise DefinitionError(
                    f"{where}: {variable!r} needs a {variables[variable]!r} encoding, "
                    f"{encoding!r} is {kind!r}"
                )
        if "{" in PLACEHOLDER.sub("", part) or "}" in PLACEHOLDER.sub("", part):
            raise DefinitionError(f"{where}: stray brace (write {{{{ or }}}} for a literal one)")
    return Template(text)


def _command(data: object, name: str, encodings: Mapping[str, Encoding], where: str) -> Command:
    spec = _obj(data, where)
    _only(spec, {"method", "path", "query", "body", "content_type"}, where)
    variables = COMMANDS[name]
    method = spec.get("method", "GET")
    if method not in ("GET", "POST"):
        raise DefinitionError(f"{where}.method: 'GET' or 'POST'")
    path = _template(spec.get("path"), f"{where}.path", variables, encodings)
    if not path.text.startswith("/"):
        raise DefinitionError(f"{where}.path: must start with /")
    query = tuple(
        (key, _template(value, f"{where}.query.{key}", variables, encodings))
        for key, value in _obj(spec.get("query", {}), f"{where}.query").items()
    )
    body = None
    if "body" in spec:
        body = _template(spec["body"], f"{where}.body", variables, encodings)
    content_type = spec.get("content_type")
    if content_type is not None:
        content_type = _text(content_type, f"{where}.content_type")
    return Command(method, path, query, body, content_type)


def _response(data: object) -> tuple[tuple[int, ...], ErrorRule | None]:
    spec = _obj(data, "response")
    _only(spec, {"ok_status", "error"}, "response")
    ok = spec.get("ok_status", [200])
    if (
        not isinstance(ok, list)
        or not ok
        or not all(isinstance(s, int) and not isinstance(s, bool) and 100 <= s <= 599 for s in ok)
    ):
        raise DefinitionError("response.ok_status: a list of HTTP codes, e.g. [200]")
    if "error" not in spec:
        return tuple(ok), None
    error = _obj(spec["error"], "response.error")
    _only(error, {"match", "messages"}, "response.error")
    pattern = _text(error.get("match"), "response.error.match")
    try:
        compiled = re.compile(pattern)
    except re.error as exc:
        raise DefinitionError(f"response.error.match: not a valid expression ({exc})") from None
    messages = _obj(error.get("messages", {}), "response.error.messages")
    pairs = tuple((str(k), _text(v, f"response.error.messages.{k}")) for k, v in messages.items())
    return tuple(ok), ErrorRule(compiled, pairs)


def _encodings_used(command: Command) -> list[str]:
    texts = [command.path.text, *(t.text for _, t in command.query)]
    if command.body is not None:
        texts.append(command.body.text)
    return [enc for text in texts for _, enc in PLACEHOLDER.findall(text)]
