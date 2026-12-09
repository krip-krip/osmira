import pytest
from osmira_drivers import CAMERA_DRIVERS, UnknownDriver

from osmiracam.control import drivers
from osmiracam.control.drivers.base import ControlParams
from osmiracam.control.drivers.fake import FakeCamera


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


def test_every_driver_of_the_release_has_its_code_and_back():
    # ADR 0024: osmira_drivers lists the drivers of the release, this module
    # holds their code; the two lists are the same.
    assert [d["name"] for d in drivers.catalog()] == list(CAMERA_DRIVERS)


def test_a_driver_takes_its_description_from_the_release():
    assert FakeCamera.label == CAMERA_DRIVERS["fake"].label
    assert FakeCamera.options == CAMERA_DRIVERS["fake"].options


def test_a_driver_missing_from_the_release_is_refused():
    with pytest.raises(UnknownDriver):

        class Undescribed(FakeCamera):
            name = "undescribed"
