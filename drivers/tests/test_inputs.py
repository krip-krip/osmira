import json

import pytest

from osmira_drivers import INPUT_DRIVERS, UnknownInputDriver, input_catalog, input_driver
from osmira_drivers.inputs import model_for_usb


def test_ds4_is_in_the_release():
    ds4 = input_driver("ds4")
    assert ds4.label == "Sony DualShock 4" and ds4.connection == "USB"
    assert model_for_usb("054c:09cc") is ds4 and model_for_usb("dead:beef") is None


@pytest.mark.parametrize("driver", list(INPUT_DRIVERS.values()), ids=list(INPUT_DRIVERS))
def test_codes_and_ids_are_unique(driver):
    assert len({c.code for c in driver.controls}) == len(driver.controls)
    assert len({c.id for c in driver.controls}) == len(driver.controls)


@pytest.mark.parametrize("driver", list(INPUT_DRIVERS.values()), ids=list(INPUT_DRIVERS))
def test_default_profile_uses_controls_of_the_device(driver):
    profile = driver.default_profile
    for code in profile["axes"]:
        assert driver.control(code).is_axis, code
    for code in profile["buttons"]:
        assert not driver.control(code).is_axis, code
    assert profile["match"] == {"input": driver.input, "usb_ids": list(driver.usb_ids)}


def test_catalog_is_json():
    entry = json.loads(json.dumps(input_catalog()))[0]
    assert entry["id"] == "ds4" and entry["controls"][0]["code"] == "ABS_X"


def test_unknown_input_driver():
    with pytest.raises(UnknownInputDriver):
        input_driver("xbox")
