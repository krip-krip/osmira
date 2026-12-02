"""Instance cards of the Nodes page (NodeGroup): one state badge, three facts
or a one-line reason, errors never shaped like an ON AIR tally."""

from osmiracore.models import Instance
from osmiracore.schemas import InstanceReport, MediaMtxState, PlayerStatus, SourceStateOut
from osmiracore.web.node_groups import _bar, _outputs, mediamtx_card, osmiracam_card


def cam(enabled: bool = True) -> Instance:
    return Instance(id="cam-op1", label="Op 1", module="osmiracam", enabled=enabled, outputs=1)


def report(state: str, error: str | None = None) -> InstanceReport:
    return InstanceReport(id="cam-op1", module="osmiracam", state=state, error=error)


def test_a_missing_adapter_gives_a_reason_instead_of_facts():
    card = osmiracam_card(None, cam(), report("missing"), True, {})  # type: ignore[arg-type]

    assert (card.badge.kind, card.badge.text) == ("warning", "Not started")
    assert card.note == "The osmiracam adapter is missing on this node." and card.facts == []


def test_a_failed_instance_shows_its_error():
    card = osmiracam_card(None, cam(), report("failed", "player crashed"), True, {})  # type: ignore[arg-type]

    assert (card.badge.kind, card.note) == ("danger", "player crashed")


def test_disabled_and_offline_instances_are_neutral():
    disabled = osmiracam_card(None, cam(enabled=False), None, True, {})  # type: ignore[arg-type]
    offline = osmiracam_card(None, cam(), None, False, {})  # type: ignore[arg-type]

    assert (disabled.badge.kind, disabled.badge.text) == ("neutral", "Disabled")
    assert (offline.badge.kind, offline.badge.text) == ("neutral", "Node offline")


def test_output_chips_carry_the_tally_of_the_source_shown():
    states = {
        "cam1": SourceStateOut(
            source_id="cam1", label="CAM 1", tally="pgm", umd=None, umd_text="CAM 1"
        ),
        "cam2": SourceStateOut(
            source_id="cam2", label="CAM 2", tally="off", umd=None, umd_text="CAM 2"
        ),
    }
    player = PlayerStatus.model_validate(
        {
            "running": True,
            "outputs": [
                {"output": 1, "shown_source": "cam1"},
                {"output": 2, "shown_source": "cam2"},
            ],
        }
    )

    chips = _outputs(player, states)

    assert [(c.output, c.text, c.tally) for c in chips] == [(1, "CAM 1", "pgm"), (2, "CAM 2", None)]


def test_an_unreachable_media_server_is_an_error():
    state = MediaMtxState(
        read_by="core",
        node_id=None,
        reachable=False,
        last_ok=None,
        last_error="connection refused",
        version=None,
        paths=0,
    )
    mtx = Instance(id="mtx", label="MediaMTX", module="mediamtx", enabled=True, outputs=0)

    card = mediamtx_card(mtx, state)

    assert (card.badge.kind, card.badge.text, card.note) == (
        "danger",
        "Unreachable",
        "connection refused",
    )


def test_bars_are_split_in_segments():
    assert _bar(0.38, 5, False) == ["on", "on", "", "", ""]
    assert _bar(0.95, 5, True) == ["warn"] * 5
