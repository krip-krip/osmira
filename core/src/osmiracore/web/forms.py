"""HTML form models and their conversion to the API schemas.

HTML forms only send text (and nothing for an unchecked box): these flat
models receive the raw fields, then the same Pydantic schemas as the REST API
validate them, so both interfaces apply exactly the same rules.
"""

from typing import Any, TypeVar

from pydantic import BaseModel, ConfigDict, ValidationError

from osmiracore.models import Instance, Node, Right, Source
from osmiracore.schemas import (
    DriverInfo,
    InstanceControlIn,
    InstanceControlOut,
    InstanceCreate,
    InstanceUpdate,
    NodeUpdate,
    RightIn,
    SourceCreate,
    SourceUpdate,
)
from osmiracore.services import nodes
from osmiracore.services.mediamtx import MediaMtxServer

M = TypeVar("M", bound=BaseModel)


class FormError(Exception):
    """Invalid form: messages to show next to the form."""

    def __init__(self, messages: list[str]) -> None:
        super().__init__("; ".join(messages))
        self.messages = messages


# Driver options of the source form: one field "opt_<name>" per option.
OPTION_PREFIX = "opt_"


class SourceForm(BaseModel):
    # Extra fields are the driver options (opt_<name>), described by the release.
    model_config = ConfigDict(extra="allow")

    id: str = ""
    label: str = ""
    # How the picture arrives (see schemas.Media.path).
    path: str = "direct"  # by default the instances receive the sender itself
    media_instance_id: str = ""
    stream_id: str = ""
    # Pulled source (ADR 0027): the media server pulls pull_url into stream_id.
    pulled: bool = False  # unchecked box: not sent
    pull_url: str = ""
    direct_mode: str = "caller"
    direct_host: str = ""
    direct_port: str = ""
    # Imposed URL; empty: the computed URL is used.
    srt_url: str = ""
    latency_ms: str = "20"
    # Empty = auto: taken from the stream.
    codec: str = ""
    # A camera: the Control block applies. Unchecked: driver "none" is saved.
    controllable: bool = False
    driver: str = "none"
    host: str = ""
    port: str = ""
    username: str = ""
    password: str = ""  # empty on edit: keep the stored password
    clear_password: bool = False

    @classmethod
    def from_source(cls, source: Source) -> "SourceForm":
        return cls(
            id=source.id,
            label=source.label,
            path=source.media_path,
            media_instance_id=source.media_instance_id or "",
            stream_id=source.media_stream_id or "",
            pulled=bool(source.media_pull_url),
            pull_url=source.media_pull_url or "",
            direct_mode=source.direct_mode or "caller",
            direct_host=source.direct_host or "",
            direct_port=_text(source.direct_port),
            srt_url=source.srt_url_override or "",
            latency_ms=str(source.media_latency_ms),
            codec=source.media_codec or "",
            controllable=source.control_driver != "none",
            driver=source.control_driver,
            host=source.control_host or "",
            port="" if source.control_port is None else str(source.control_port),
            username=source.control_username or "",
            **{
                OPTION_PREFIX + name: _option_text(value)
                for name, value in (source.control_options or {}).items()
            },
        )

    def option_text(self, name: str) -> str:
        """Value typed in the field of a driver option ("" = driver default)."""
        return str((self.model_extra or {}).get(OPTION_PREFIX + name, ""))

    def to_update(self, driver: DriverInfo | None = None) -> SourceUpdate:
        """`driver`: description of the chosen driver, None if not in the release."""
        return _validate(SourceUpdate, self._body(driver))

    def to_create(self, driver: DriverInfo | None = None) -> SourceCreate:
        return _validate(SourceCreate, {"id": self.id.strip() or None, **self._body(driver)})

    def _pull_url(self) -> str | None:
        if not self.pulled:
            return None
        url = self.pull_url.strip()
        if not url:
            raise FormError(
                ["Pull URL: required for a pulled source (or uncheck Pulled by Osmira)"]
            )
        return url

    def _driver_name(self) -> str:
        if not self.controllable:
            return "none"
        name = self.driver.strip()
        if name in ("", "none"):
            raise FormError(["Driver: choose a driver (or uncheck Controllable)"])
        return name

    def _options(self, driver: DriverInfo | None) -> dict[str, Any]:
        if self._driver_name() == "none":
            return {}
        if driver is None:
            return {}  # not in the release: refused when saved
        options: dict[str, Any] = {}
        problems: list[str] = []
        for spec in driver.options:
            text = self.option_text(spec.name).strip()
            if not text:
                continue  # driver default, not stored
            try:
                options[spec.name] = _option_value(spec.type, text)
            except ValueError:
                problems.append(f"{spec.label or spec.name}: {text!r} is not a valid {spec.type}")
        if problems:
            raise FormError(problems)
        return options

    def _body(self, driver: DriverInfo | None) -> dict[str, Any]:
        options = self._options(driver)
        if self.clear_password:
            password: str | None = ""
        else:
            password = self.password or None
        return {
            "label": self.label.strip(),
            "media": {
                "path": self.path,
                **(
                    {
                        "media_instance_id": self.media_instance_id or None,
                        "stream_id": self.stream_id.strip() or None,
                        "pull_url": self._pull_url(),
                    }
                    if self.path == "media_server"
                    else {
                        "mode": self.direct_mode,
                        "host": self.direct_host.strip() or None,
                        "port": self.direct_port.strip() or None,
                    }
                ),
                "srt_url": self.srt_url.strip() or None,
                "latency_ms": self.latency_ms,
                "codec": self.codec or None,
            },
            "control": {
                "driver": self._driver_name(),
                "host": self.host.strip() or None,
                "port": self.port.strip() or None,
                "username": self.username.strip() or None,
                "password": password,
                "options": options,
            },
        }


def _option_text(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return "" if value is None else str(value)


def _option_value(kind: str, text: str) -> object:
    """Form text to the JSON value of a driver option; ValueError if it does not fit."""
    if kind == "int":
        return int(text)
    if kind == "float":
        return float(text)
    if kind == "bool":
        if text not in ("true", "false"):
            raise ValueError(text)
        return text == "true"
    return text  # str, choice (checked by the service), unknown types


class NodeForm(BaseModel):
    id: str = ""
    label: str = ""
    max_decoders: str = "4"
    max_h264_decoders: str = "1"
    outputs: str = "1"

    @classmethod
    def from_node(cls, node: Node) -> "NodeForm":
        return cls(
            id=node.id,
            label=node.label,
            max_decoders=str(node.max_decoders),
            max_h264_decoders=str(nodes.max_h264(node)),
            outputs=str(node.outputs),
        )

    def to_update(self) -> NodeUpdate:
        return _validate(NodeUpdate, self._body())

    def _body(self) -> dict[str, Any]:
        # No label: it comes from the agent's settings (ADR 0023).
        return {
            "max_decoders": self.max_decoders,
            "max_h264_decoders": self.max_h264_decoders,
            "outputs": self.outputs,
        }


class InstanceForm(BaseModel):
    id: str = ""
    label: str = ""
    node_id: str = ""
    module: str = "osmiracam"
    outputs: str = "1"
    # A checkbox: absent from the form when unticked.
    enabled: bool = False
    # Gamepad: profile ("" = built-in) and the output it follows.
    profile_id: str = ""
    gamepad_output: str = "1"

    @classmethod
    def from_instance(cls, instance: Instance, control: InstanceControlOut) -> "InstanceForm":
        return cls(
            id=instance.id,
            label=instance.label,
            node_id=instance.node_id or "",
            module=instance.module,
            outputs=str(instance.outputs),
            enabled=instance.enabled,
            profile_id=control.profile_id or "",
            gamepad_output=str(control.output),
        )

    def to_control(self) -> InstanceControlIn:
        return _validate(
            InstanceControlIn,
            {"profile_id": self.profile_id or None, "output": self.gamepad_output or "1"},
        )

    def to_update(self) -> InstanceUpdate:
        return _validate(InstanceUpdate, self._body())

    def to_create(self) -> InstanceCreate:
        return _validate(InstanceCreate, {"id": self.id.strip() or None, **self._body()})

    def _body(self) -> dict[str, Any]:
        return {
            "label": self.label.strip(),
            "node_id": self.node_id,
            "module": self.module,
            "outputs": self.outputs,
            "enabled": self.enabled,
        }


class RightForm(BaseModel):
    """One source row of the instance page. Picture = decode + view (an
    operator only receives what it may show); control is set on its own."""

    position: str = ""
    # Switches: absent from the form when off.
    picture: bool = False
    control: bool = False

    @classmethod
    def from_right(cls, right: Right) -> "RightForm":
        return cls(
            position=str(right.position),
            picture=right.decode and right.view,
            control=right.control,
        )

    def to_right(self) -> RightIn:
        return _validate(
            RightIn,
            {
                "position": self.position.strip(),
                "decode": self.picture,
                "view": self.picture,
                "control": self.control,
            },
        )


class MediaServerForm(BaseModel):
    """A MediaMTX server: an instance of module mediamtx and its settings.
    read_by "core": the Core calls api_url; "agent": the agent of node_id
    calls agent_api_url (as seen from that node)."""

    id: str = ""
    label: str = ""
    read_by: str = "core"
    node_id: str = ""
    api_url: str = ""
    agent_api_url: str = ""  # empty: http://127.0.0.1:9997
    srt_address: str = ""  # empty: API host, port 8890 (required through an agent)
    api_username: str = ""
    api_password: str = ""  # empty on edit: keep the stored password
    clear_password: bool = False
    enabled: bool = False  # unchecked box: not sent

    @classmethod
    def from_server(cls, server: MediaMtxServer) -> "MediaServerForm":
        agent = server.node_id is not None
        return cls(
            id=server.id,
            label=server.label,
            read_by=server.read_by,
            node_id=server.node_id or "",
            api_url="" if agent else server.api_url,
            agent_api_url=server.api_url if agent else "",
            srt_address=server.srt_address,
            api_username=server.api_username or "",
            enabled=server.enabled,
        )

    @property
    def by_agent(self) -> bool:
        return self.read_by == "agent"

    def to_update(self) -> InstanceUpdate:
        return _validate(InstanceUpdate, self._body())

    def to_create(self) -> InstanceCreate:
        return _validate(InstanceCreate, {"id": self.id.strip() or None, **self._body()})

    def _body(self) -> dict[str, Any]:
        password = "" if self.clear_password else (self.api_password or None)
        if self.by_agent and not self.node_id:
            raise FormError(["Node: choose the node whose agent reads this MediaMTX"])
        api_url = self.agent_api_url if self.by_agent else self.api_url
        return {
            "label": self.label.strip(),
            "module": "mediamtx",
            "node_id": self.node_id if self.by_agent else None,
            "enabled": self.enabled,
            "settings": {
                "api_url": api_url.strip() or None,
                "srt_address": self.srt_address.strip() or None,
                "api_username": self.api_username.strip() or None,
                "api_password": password,
            },
        }


def _text(value: int | None) -> str:
    return "" if value is None else str(value)


def _validate(model: type[M], data: dict[str, Any]) -> M:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise FormError([_message(error) for error in exc.errors()]) from exc


def _message(error: Any) -> str:  # noqa: ANN401  (pydantic error dict)
    where = " ".join(str(part) for part in error["loc"] if part not in ("body",))
    text = error["msg"].removeprefix("Value error, ")
    return f"{where}: {text}" if where else text


def preview_source(form: SourceForm, server: MediaMtxServer | None) -> Source:
    """Unsaved source built from the form, to compute its URL while typing."""
    port = form.direct_port.strip()
    return Source(
        id=form.id or "new",
        media_path=form.path,
        media_instance_id=server.id if server and form.path == "media_server" else None,
        media_stream_id=form.stream_id.strip() or None,
        direct_mode=form.direct_mode,
        direct_host=form.direct_host.strip() or None,
        direct_port=int(port) if port.isdigit() else None,
    )
