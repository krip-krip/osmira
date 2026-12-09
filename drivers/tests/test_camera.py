import json

import pytest

from osmira_drivers import CAMERA_DRIVERS, UnknownDriver, camera_catalog, camera_driver


def test_release_lists_the_brands():
    assert set(CAMERA_DRIVERS) >= {"panasonic_aw", "sony_cgi", "canon_wvhttp"}


def test_sorted_by_name():
    assert list(CAMERA_DRIVERS) == sorted(CAMERA_DRIVERS)


def test_catalog_is_json():
    entry = next(d for d in json.loads(json.dumps(camera_catalog())) if d["name"] == "sony_cgi")

    assert entry["label"] == "Sony FR7 (HTTP CGI)"
    assert entry["capabilities"]["presets"] == 100
    speed = next(o for o in entry["options"] if o["name"] == "pan_tilt_max_speed")
    assert speed["choices"] == ["auto", "24", "50"]


def test_option_names_are_unique_and_choices_hold_the_default():
    for driver in CAMERA_DRIVERS.values():
        names = [o.name for o in driver.options]
        assert len(names) == len(set(names)), driver.name
        for option in driver.options:
            if option.type == "choice":
                assert option.default in option.choices, (driver.name, option.name)


def test_unknown_driver():
    with pytest.raises(UnknownDriver):
        camera_driver("nope")


def test_brands_say_what_they_were_tested_with():
    for name in ("panasonic_aw", "sony_cgi", "canon_wvhttp"):
        assert CAMERA_DRIVERS[name].tested_with, name
    assert CAMERA_DRIVERS["fake"].test_only
    assert not any(d.test_only for n, d in CAMERA_DRIVERS.items() if n != "fake")
