import dataclasses

import pytest
from conftest import core_config

from osmiracam.config import InstanceConfig
from osmiracam.player_conf import (
    UNUSED_SLOT_URL,
    display_slot,
    render,
    slot_sources,
    tag_streamid,
)


def parse(text: str) -> dict[str, dict[str, str]]:
    """Read a osmiracam-player.conf back the way player does (section -> key -> value)."""
    sections: dict[str, dict[str, str]] = {}
    current = ""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            current = line.strip("[]")
            sections[current] = {}
        else:
            key, _, value = line.partition("=")
            sections[current][key.strip()] = value.strip()
    return sections


def test_sources_fill_slots_in_position_order(player_settings):
    config = InstanceConfig.from_json(core_config([("cam3", 5, True), ("cam1", 2, True)]))

    conf = parse(render(config, player_settings))

    assert conf["cam1"]["url"].endswith("read:cam1:::instance=panelTest")
    assert conf["cam1"]["label"] == "CAM1"
    assert conf["cam2"]["url"].endswith("read:cam3:::instance=panelTest")
    assert conf["cam3"]["url"] == UNUSED_SLOT_URL
    assert conf["cam4"]["url"] == UNUSED_SLOT_URL
    assert conf["cam4"]["label"] == ""


def test_general_section(player_settings):
    data = core_config([("cam1", 1, True), ("cam2", 2, True)])
    data["sources"][1]["media"]["latency_ms"] = 40
    config = InstanceConfig.from_json(data)

    general = parse(render(config, player_settings))["general"]

    assert general["cameras"] == "4"
    assert general["srt_latency_ms"] == "20"  # fixed default: latency is per input
    conf = parse(render(config, player_settings))
    assert (conf["cam1"]["latency_ms"], conf["cam2"]["latency_ms"]) == ("20", "40")
    assert general["http_port"] == "8081"
    assert general["hdmi_mode"] == "1920x1080@50"


def test_number_of_inputs_follows_slots(player_settings):
    ptz = dataclasses.replace(player_settings, slots=6)
    names = [f"cam{n}" for n in range(1, 6)]
    config = InstanceConfig.from_json(core_config([(c, i, True) for i, c in enumerate(names, 1)]))

    conf = parse(render(config, ptz))

    assert conf["general"]["cameras"] == "6"
    assert [s for s in conf if s.startswith("cam")] == [f"cam{n}" for n in range(1, 7)]
    assert conf["cam5"]["url"].endswith("read:cam5:::instance=panelTest")
    assert conf["cam6"]["url"] == UNUSED_SLOT_URL


def test_start_on_first_viewable_source(player_settings):
    config = InstanceConfig.from_json(core_config([("cam1", 1, False), ("cam2", 2, True)]))

    general = parse(render(config, player_settings))["general"]

    assert general["start_camera"] == "2"


def test_empty_config_gives_four_free_slots(player_settings):
    config = InstanceConfig.from_json(core_config([]))

    conf = parse(render(config, player_settings))

    assert [conf[f"cam{n}"]["url"] for n in range(1, 5)] == [UNUSED_SLOT_URL] * 4
    assert conf["general"]["start_camera"] == "1"
    assert conf["general"]["srt_latency_ms"] == "20"


def test_extra_sources_are_left_out(player_settings):
    sources = [(f"cam{n}", n, True) for n in range(1, 7)]
    config = InstanceConfig.from_json(core_config(sources))

    slots = slot_sources(config, 4)

    assert [c.id for c in slots if c] == ["cam1", "cam2", "cam3", "cam4"]
    assert "cam5" not in render(config, player_settings)


def test_newline_in_label_cannot_break_the_file(player_settings):
    data = core_config([("cam1", 1, True)])
    data["sources"][0]["label"] = "PLATEAU\n[general]\nhttp_port = 1"
    config = InstanceConfig.from_json(data)

    conf = parse(render(config, player_settings))

    assert conf["general"]["http_port"] == "8081"
    assert conf["cam1"]["label"].startswith("PLATEAU")


def test_display_slot(player_settings):
    config = InstanceConfig.from_json(
        core_config([("cam1", 1, False), ("cam2", 2, True), ("cam3", 3, True)])
    )

    assert display_slot(config, 4, "cam3") == 3
    assert display_slot(config, 4, "cam1") == 2  # not viewable: first viewable
    assert display_slot(config, 4, "gone") == 2
    assert display_slot(config, 4, None) == 2
    assert display_slot(InstanceConfig.from_json(core_config([])), 4, None) == 1


def test_start_on_the_selected_source(player_settings):
    config = InstanceConfig.from_json(core_config([("cam1", 1, True), ("cam2", 2, True)]))

    general = parse(render(config, player_settings, {1: "cam2"}))["general"]

    assert general["start_camera"] == "2"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "srt://m:8890?mode=caller&streamid=read:cam1",
            "srt://m:8890?mode=caller&streamid=read:cam1:::instance=s1",
        ),
        (
            "srt://m:8890?streamid=read:cam1:user:pass&latency=20",
            "srt://m:8890?streamid=read:cam1:user:pass:instance=s1&latency=20",
        ),
        (
            "srt://m:8890?streamid=read:cam1:::a=1",
            "srt://m:8890?streamid=read:cam1:::a=1&instance=s1",
        ),
        (
            "srt://m:8890?streamid=read:cam1:::instance=s1",
            "srt://m:8890?streamid=read:cam1:::instance=s1",
        ),
        ("srt://m:8890?streamid=publish:cam1", "srt://m:8890?streamid=publish:cam1"),
        ("srt://m:8890", "srt://m:8890"),
    ],
)
def test_tag_streamid(url, expected):
    assert tag_streamid(url, "s1") == expected


def test_tagging_can_be_disabled(player_settings):
    config = InstanceConfig.from_json(core_config([("cam1", 1, True)]))

    conf = parse(render(config, player_settings, tag_instance=False))

    assert conf["cam1"]["url"].endswith("streamid=read:cam1")


def test_outputs_from_the_core(player_settings):
    data = core_config([("cam1", 1, True), ("cam2", 2, True)])
    data["instance"]["outputs"] = 2
    config = InstanceConfig.from_json(data)
    ptz = dataclasses.replace(player_settings, outputs={2: {"connector": "HDMI-A-2"}})

    conf = parse(render(config, ptz, {1: "cam2", 2: "cam1"}))

    assert conf["general"]["outputs"] == "2"
    assert conf["general"]["start_camera"] == "2"
    assert conf["output2"] == {"connector": "HDMI-A-2", "start_camera": "1"}


def test_outputs_are_capped_to_what_player_has(player_settings):
    data = core_config([("cam1", 1, True)])
    data["instance"]["outputs"] = 9
    config = InstanceConfig.from_json(data)

    conf = parse(render(config, player_settings))

    assert conf["general"]["outputs"] == "4"
    assert [s for s in conf if s.startswith("output")] == ["output2", "output3", "output4"]
