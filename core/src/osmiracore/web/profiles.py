"""Pages of the gamepad profile library: list and editor on the gamepad drawing.

The editor form has one row per control of the gamepad model, with flat
fields named "<code>.<setting>" (ABS_X.deadzone, BTN_SOUTH.number...). They
are turned into the profile JSON, then validated by the same schema as the
REST API (InputProfileCreate / InputProfileUpdate).
"""

import copy
from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from markupsafe import Markup

from osmiracore.api.deps import BusDep, SessionDep
from osmiracore.gamepads import GamepadModel, drawing, get_model
from osmiracore.schemas import InputProfileCreate, InputProfileUpdate
from osmiracore.services import input_profiles, instances
from osmiracore.services.errors import ConflictError, NotFoundError
from osmiracore.web.admin import _done, _messages
from osmiracore.web.forms import FormError, _validate
from osmiracore.web.templating import TEMPLATES

router = APIRouter(include_in_schema=False)

DEFAULT_GAMEPAD = "ds4"
AXIS_ACTIONS = ("pan", "tilt", "zoom", "focus")  # also the axes of a "speed" button
# Functions of an axis in the form: a speed, or source switching (D-pad).
AXIS_FUNCTIONS = (
    ("pan", "Pan"),
    ("tilt", "Tilt"),
    ("zoom", "Zoom"),
    ("focus", "Focus"),
    ("select_source", "Previous / next source"),
)
RUMBLE_EVENTS = (
    ("camera_error", "Camera error"),
    ("preset_store", "Preset stored"),
    ("preset_recall", "Preset recalled"),
)
# Button functions in the form; select_source and autofocus are split by target.
BUTTON_ACTIONS = (
    ("preset", "Preset (short = recall, long = store)"),
    ("select_previous", "Previous source"),
    ("select_next", "Next source"),
    ("select_number", "Source n°"),
    ("autofocus_on", "Autofocus on"),
    ("autofocus_off", "Autofocus off"),
    ("stop", "Stop"),
    ("speed", "Speed while held"),
)


# --- profile <-> flat form values ---------------------------------------------------


def to_values(profile_id: str, label: str, data: Mapping[str, Any]) -> dict[str, str]:
    """Profile JSON → the text values of the editor fields."""
    values = {
        "id": profile_id,
        "label": label,
        "long_press_s": _text(data.get("long_press_s", 1.5)),
    }
    rumble = data.get("rumble", {})
    for event, _ in RUMBLE_EVENTS:
        values[f"rumble.{event}"] = "on" if rumble.get(event) else ""
    for code, axis in data.get("axes", {}).items():
        values[f"{code}.action"] = axis["action"]
        for key in ("deadzone", "curve", "max_speed", "range", "direction"):
            if key in axis:
                values[f"{code}.{key}"] = _text(axis[key])
        values[f"{code}.invert"] = "on" if axis.get("invert") else ""
    for code, button in data.get("buttons", {}).items():
        match button["action"]:
            case "select_source" if button["target"] in ("previous", "next"):
                values[f"{code}.action"] = f"select_{button['target']}"
            case "select_source":
                values[f"{code}.action"] = "select_number"
                values[f"{code}.number"] = str(button["target"])
            case "autofocus":
                values[f"{code}.action"] = "autofocus_on" if button["on"] else "autofocus_off"
            case "preset":
                values[f"{code}.action"] = "preset"
                values[f"{code}.number"] = str(button["number"])
            case "speed":
                values[f"{code}.action"] = "speed"
                values[f"{code}.axis"] = button["axis"]
                values[f"{code}.value"] = _text(button["value"])
            case other:
                values[f"{code}.action"] = other
    return values


def to_data(model: GamepadModel, values: Mapping[str, str]) -> dict[str, Any]:
    """The text values of the editor fields → profile JSON (not validated yet)."""
    axes: dict[str, Any] = {}
    buttons: dict[str, Any] = {}
    for control in model.controls:
        code = control.code
        action = values.get(f"{code}.action", "").strip()
        if not action:
            continue
        if control.is_axis:
            axis: dict[str, Any] = {"action": action, "invert": bool(values.get(f"{code}.invert"))}
            if action == "select_source":
                axes[code] = axis
                continue
            for key in ("deadzone", "curve", "max_speed"):
                if values.get(f"{code}.{key}", "").strip():
                    axis[key] = values[f"{code}.{key}"].strip()
            if values.get(f"{code}.range") == "trigger":
                axis["range"] = "trigger"
                axis["direction"] = -1 if values.get(f"{code}.direction") == "-1" else 1
            axes[code] = axis
            continue
        number = values.get(f"{code}.number", "").strip()
        match action:
            case "preset":
                buttons[code] = {"action": "preset", "number": number}
            case "select_previous" | "select_next":
                buttons[code] = {"action": "select_source", "target": action.split("_")[1]}
            case "select_number":
                buttons[code] = {"action": "select_source", "target": number}
            case "autofocus_on" | "autofocus_off":
                buttons[code] = {"action": "autofocus", "on": action == "autofocus_on"}
            case "speed":
                buttons[code] = {
                    "action": "speed",
                    "axis": values.get(f"{code}.axis", ""),
                    "value": values.get(f"{code}.value", "").strip(),
                }
            case _:
                buttons[code] = {"action": action}
    return {
        "match": {"input": "evdev", "usb_ids": list(model.usb_ids)},
        "long_press_s": values.get("long_press_s", "").strip() or 1.5,
        "rumble": {event: bool(values.get(f"rumble.{event}")) for event, _ in RUMBLE_EVENTS},
        "axes": axes,
        "buttons": buttons,
    }


def _text(value: object) -> str:
    return str(value)


def _numbers(data: dict[str, Any]) -> dict[str, Any]:
    """Numbers typed in the form are text: "3" for a preset, a source."""
    for button in data["buttons"].values():
        for key in ("number", "target"):
            value = button.get(key)
            if isinstance(value, str) and value.isdigit():
                button[key] = int(value)
    return data


# --- pages ---------------------------------------------------------------------------


@router.get("/profiles")
def profile_list() -> RedirectResponse:
    """The profiles are listed on the Drivers page."""
    return _done("/drivers")


@router.get("/profiles/new")
def profile_new(
    request: Request, session: SessionDep, copy_of: str = "", gamepad: str = DEFAULT_GAMEPAD
) -> HTMLResponse:
    """Empty editor, filled with the gamepad's default profile or a copy of a profile."""
    if copy_of:
        source = input_profiles.get_profile(session, copy_of)
        model = _model(source.gamepad)
        values = to_values("", _copy_label(session, source.label), source.data)
    else:
        model = _model(gamepad)
        values = to_values("", "", copy.deepcopy(model.default_profile))
    return _editor(request, model, values, is_new=True)


@router.post("/profiles/new")
async def profile_create(request: Request, session: SessionDep, bus: BusDep) -> Response:
    values = await _form_values(request)
    model = _model(values.get("gamepad", DEFAULT_GAMEPAD))
    try:
        body = {  # no id: the Core generates it (ADR 0023)
            "label": values.get("label", "").strip(),
            "gamepad": model.id,
            "data": _numbers(to_data(model, values)),
        }
        input_profiles.create_profile(session, _validate(InputProfileCreate, body))
    except (FormError, ConflictError) as exc:
        session.rollback()
        return _editor(request, model, values, is_new=True, errors=_messages(exc))
    bus.sync(session)
    return _done("/drivers")


@router.get("/profiles/{profile_id}")
def profile_edit(request: Request, session: SessionDep, profile_id: str) -> HTMLResponse:
    profile = input_profiles.get_profile(session, profile_id)
    out = input_profiles.to_out(session, profile)
    values = to_values(profile.id, profile.label, profile.data)
    labels = {i.id: i.label for i in instances.list_instances(session)}
    return _editor(
        request,
        _model(profile.gamepad),
        values,
        is_new=False,
        users=out.instances,
        instance_labels=labels,
    )


@router.post("/profiles/{profile_id}")
async def profile_update(
    request: Request, session: SessionDep, bus: BusDep, profile_id: str
) -> Response:
    profile = input_profiles.get_profile(session, profile_id)
    model = _model(profile.gamepad)
    values = {**await _form_values(request), "id": profile_id}
    try:
        body = {
            "label": values.get("label", "").strip(),
            "gamepad": model.id,
            "data": _numbers(to_data(model, values)),
        }
        input_profiles.update_profile(session, profile_id, _validate(InputProfileUpdate, body))
    except (FormError, ConflictError, NotFoundError) as exc:
        session.rollback()
        return _editor(request, model, values, is_new=False, errors=_messages(exc))
    bus.sync(session)  # instances using it reload their configuration
    return _done("/drivers")


@router.post("/profiles/{profile_id}/delete")
def profile_delete(session: SessionDep, bus: BusDep, profile_id: str) -> RedirectResponse:
    input_profiles.delete_profile(session, profile_id)
    bus.sync(session)
    return _done("/drivers")


def _copy_label(session: SessionDep, label: str) -> str:
    """A free label for a copy: "DS4 soft (copy)", then "(copy 2)", "(copy 3)"..."""
    taken = {p.label.strip().casefold() for p in input_profiles.list_profiles(session)}
    candidate, n = f"{label} (copy)", 1
    while candidate.casefold() in taken:
        n += 1
        candidate = f"{label} (copy {n})"
    return candidate


async def _form_values(request: Request) -> dict[str, str]:
    form = await request.form()
    return {key: str(value) for key, value in form.items()}


def _model(gamepad: str) -> GamepadModel:
    model = get_model(gamepad)
    if model is None:
        raise NotFoundError(f"unknown gamepad model '{gamepad}'")
    return model


def _editor(
    request: Request,
    model: GamepadModel,
    values: dict[str, str],
    *,
    is_new: bool,
    errors: list[str] | None = None,
    users: list[str] | None = None,
    instance_labels: dict[str, str] | None = None,
) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request,
        "profile_form.html",
        {
            "active": "profiles",
            "model": model,
            "svg": Markup(drawing(model.id)),  # our own file, not user input
            "values": values,
            "is_new": is_new,
            "errors": errors or [],
            "users": users or [],
            "instance_labels": instance_labels or {},
            "axis_actions": AXIS_ACTIONS,
            "axis_functions": AXIS_FUNCTIONS,
            "rumble_events": RUMBLE_EVENTS,
            "button_actions": BUTTON_ACTIONS,
        },
        status_code=422 if errors else 200,
    )
