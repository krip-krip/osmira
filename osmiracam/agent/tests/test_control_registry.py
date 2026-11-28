import pytest

from osmiracam_agent.control import drivers
from osmiracam_agent.control.drivers.base import ControlParams
from osmiracam_agent.control.drivers.fake import FakeCamera


def test_fake_driver_is_in_the_catalog():
    entry = next(d for d in drivers.catalog() if d["name"] == "fake")

    assert entry["label"] == "Fake camera (tests)"
    assert entry["capabilities"]["pan_tilt"] is True
    assert entry["capabilities"]["presets"] == 100
    assert entry["options"][0]["name"] == "fail"


def test_create_by_name():
    driver = drivers.create(ControlParams(driver="fake", options={"fail": 2}))

    assert isinstance(driver, FakeCamera)
    assert driver.fail == 2


def test_unknown_driver():
    with pytest.raises(drivers.UnknownDriver):
        drivers.create(ControlParams(driver="nope"))


def test_a_name_cannot_be_taken_twice():
    class Other(FakeCamera):
        pass

    with pytest.raises(ValueError, match="already used"):
        drivers.register(Other)
    assert drivers.driver_class("fake") is FakeCamera
