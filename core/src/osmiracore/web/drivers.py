"""Drivers page (ADR 0024): camera drivers and input drivers of the release,
read only, and the input profile library. Thin layer over services."""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from osmiracore.api.deps import SessionDep
from osmiracore.gamepads import GamepadModel, models
from osmiracore.services import drivers, input_profiles, instances, sources
from osmiracore.web.templating import TEMPLATES

router = APIRouter(include_in_schema=False)


def can_do(capabilities: dict[str, object]) -> str:
    """ "Pan/tilt · Zoom · Focus · Autofocus · 100 presets"."""
    names = {"pan_tilt": "Pan/tilt", "zoom": "Zoom", "focus": "Focus", "autofocus": "Autofocus"}
    parts = [text for key, text in names.items() if capabilities.get(key)]
    presets = capabilities.get("presets")
    if isinstance(presets, int) and presets > 0:
        parts.append(f"{presets} presets")
    return " · ".join(parts)


def controls(model: GamepadModel) -> str:
    """ "2 sticks · 2 triggers · D-pad · 13 buttons"."""
    kinds = [c.kind for c in model.controls]
    parts = []
    if sticks := kinds.count("stick") // 2:  # one axis per direction
        parts.append(f"{sticks} stick{'s' if sticks > 1 else ''}")
    if triggers := kinds.count("trigger"):
        parts.append(f"{triggers} trigger{'s' if triggers > 1 else ''}")
    if "dpad" in kinds:
        parts.append("D-pad")
    if buttons := kinds.count("button"):
        parts.append(f"{buttons} button{'s' if buttons > 1 else ''}")
    return " · ".join(parts)


@router.get("/drivers")
def driver_list(request: Request, session: SessionDep) -> HTMLResponse:
    profiles = [input_profiles.to_out(session, p) for p in input_profiles.list_profiles(session)]
    gamepads = models()
    return TEMPLATES.TemplateResponse(
        request,
        "drivers.html",
        {
            "active": "drivers",
            # Test-only drivers (fake) are never offered in the interface.
            "cameras": [d for d in drivers.list_drivers(session) if not d.test_only],
            "inputs": [
                {
                    "model": m,
                    "controls": controls(m),
                    "profiles": [p for p in profiles if p.gamepad == m.id],
                }
                for m in gamepads.values()
            ],
            "profiles": profiles,
            "gamepads": gamepads,
            "can_do": can_do,
            "source_labels": {s.id: s.label for s in sources.list_sources(session)},
            "instance_labels": {i.id: i.label for i in instances.list_instances(session)},
        },
    )
