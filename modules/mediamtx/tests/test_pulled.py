"""Pulled paths (ADR 0027): the agent adds the paths the Core wants, adds them
again when MediaMTX lost them, and never changes a path it did not add."""

import dataclasses
import json

import httpx2
import pytest

from osmira_mediamtx.adapter import MediaMtxAdapter
from osmira_mediamtx.pulled import STATE_FILE

pytestmark = pytest.mark.anyio

URL6 = "srt://10.0.0.56:2020?latency=20&passphrase=secret-pass"
URL7 = "rtsp://10.0.0.57/stream"


def config(*pulled: tuple[str, str]) -> dict:
    return {
        "instance": {"id": "mtx", "label": "MediaMTX"},
        "version": "sha256:v1",
        "api_url": "http://127.0.0.1:9997",
        "api_username": None,
        "api_password": None,
        "pulled_paths": [{"path": path, "url": url} for path, url in pulled],
    }


async def started(context, mediamtx, *pulled: tuple[str, str]) -> MediaMtxAdapter:
    mtx = MediaMtxAdapter(context, {}, transport=httpx2.MockTransport(mediamtx.handler))
    await mtx.apply_config(config(*pulled))
    await mtx.start()
    return mtx


def conf(url: str) -> dict:
    return {"source": url, "sourceOnDemand": False}


async def test_no_pulled_path_means_no_change_at_all(context, mediamtx):
    """The Core of today sends no list: the module stays read only."""
    mtx = MediaMtxAdapter(context, {}, transport=httpx2.MockTransport(mediamtx.handler))
    await mtx.apply_config({k: v for k, v in config().items() if k != "pulled_paths"})
    await mtx.start()

    status = await mtx.status()
    await mtx.stop()

    assert mediamtx.writes == []
    assert status["pulled_paths"] == {}
    assert status["configured_paths"] == ["cam1", "program"]
    assert not (context.state_dir / STATE_FILE).exists()


async def test_added_then_added_again_after_a_reload(context, mediamtx):
    mtx = await started(context, mediamtx, ("cam6", URL6))

    first = await mtx.status()
    assert first["pulled_paths"]["cam6"]["state"] == "added"
    assert mediamtx.config_paths["cam6"] == {"name": "cam6", **conf(URL6)}
    assert first["configured_paths"] == ["cam1", "cam6", "program"]

    assert (await mtx.status())["pulled_paths"]["cam6"]["state"] == "ok"

    mediamtx.reload_file()  # mediamtx.yml edited, or MediaMTX restarted
    again = (await mtx.status())["pulled_paths"]["cam6"]
    await mtx.stop()

    assert again["state"] == "readded" and again["readded"] == 1
    assert again["last_readded"] is not None
    assert "cam6" in mediamtx.config_paths
    assert mediamtx.config_paths["cam1"] == mediamtx.file["cam1"]  # never touched


async def test_a_path_of_the_file_with_the_same_name_is_a_conflict(context, mediamtx):
    mediamtx.file["cam6"] = {"name": "cam6", "source": "srt://10.0.0.99:2020"}
    mediamtx.reload_file()
    mtx = await started(context, mediamtx, ("cam6", URL6))

    status = await mtx.status()
    await mtx.stop()

    assert status["pulled_paths"]["cam6"]["state"] == "conflict"
    assert mediamtx.writes == []
    assert mediamtx.config_paths["cam6"]["source"] == "srt://10.0.0.99:2020"


async def test_a_new_url_replaces_only_what_the_agent_set(context, mediamtx):
    mtx = await started(context, mediamtx, ("cam6", URL6))
    await mtx.status()

    await mtx.apply_config(config(("cam6", URL7)))  # applied at once
    await mtx.stop()

    assert mediamtx.config_paths["cam6"] == {"name": "cam6", **conf(URL7)}
    assert ("POST", "/v3/config/paths/replace/cam6") in mediamtx.writes


async def test_a_path_changed_by_hand_is_left_alone(context, mediamtx):
    mtx = await started(context, mediamtx, ("cam6", URL6))
    await mtx.status()
    mediamtx.config_paths["cam6"]["source"] = "srt://10.0.0.98:2020"  # someone else

    status = await mtx.status()
    assert status["pulled_paths"]["cam6"]["state"] == "conflict"

    await mtx.apply_config(config())  # no longer wanted: not ours any more, kept
    await mtx.stop()

    assert mediamtx.config_paths["cam6"]["source"] == "srt://10.0.0.98:2020"
    assert not any(method == "DELETE" for method, _ in mediamtx.writes)


async def test_a_path_no_longer_wanted_is_deleted(context, mediamtx):
    mtx = await started(context, mediamtx, ("cam6", URL6), ("cam7", URL7))
    await mtx.status()

    await mtx.apply_config(config(("cam7", URL7)))
    status = await mtx.status()
    await mtx.stop()

    assert "cam6" not in mediamtx.config_paths and "cam7" in mediamtx.config_paths
    assert list(status["pulled_paths"]) == ["cam7"]
    assert "cam6" not in status["configured_paths"]


async def test_never_a_patch(context, mediamtx):
    mtx = await started(context, mediamtx, ("cam6", URL6), ("cam1", URL7))
    for change in (
        lambda: mediamtx.reload_file(),
        lambda: mediamtx.config_paths.get("cam6", {}).update(source="srt://x"),
    ):
        await mtx.status()
        change()
    await mtx.apply_config(config(("cam6", URL7)))
    await mtx.apply_config(config())
    await mtx.stop()

    assert mediamtx.writes  # it did write
    assert not any(method == "PATCH" for method, _ in mediamtx.writes)
    assert not any(path.endswith("/cam1") for _, path in mediamtx.writes)


async def test_what_was_applied_survives_an_agent_restart(context, mediamtx):
    mtx = await started(context, mediamtx, ("cam6", URL6), ("cam7", URL7))
    await mtx.status()
    await mtx.stop()

    # Agent restarted with a newer list (cam7 dropped meanwhile) after a reload.
    mediamtx.reload_file()
    mediamtx.config_paths["cam7"] = {"name": "cam7", **conf(URL7)}
    mtx = await started(context, mediamtx, ("cam6", URL6))
    status = await mtx.status()
    await mtx.stop()

    assert status["pulled_paths"]["cam6"]["state"] == "readded"
    assert "cam7" not in mediamtx.config_paths
    saved = json.loads((context.state_dir / STATE_FILE).read_text(encoding="utf-8"))
    assert list(saved) == ["cam6"] and saved["cam6"]["readded"] == 1


async def test_unreachable_mediamtx_keeps_what_was_applied(context, mediamtx):
    mtx = await started(context, mediamtx, ("cam6", URL6))
    await mtx.status()

    mediamtx.down = True
    status = await mtx.status()
    mediamtx.down = False
    mediamtx.reload_file()
    after = await mtx.status()
    await mtx.stop()

    assert status["pulled_paths"]["cam6"]["state"] == "error"
    assert "unreachable" in status["pulled_paths"]["cam6"]["error"]
    assert status["configured_paths"] is None
    assert after["pulled_paths"]["cam6"]["state"] == "readded"  # still known as ours


async def test_a_refused_change_is_an_error_not_an_exception(context, mediamtx):
    mediamtx.refuse.add("cam6")
    mtx = await started(context, mediamtx, ("cam6", URL6))

    state = (await mtx.status())["pulled_paths"]["cam6"]
    await mtx.stop()

    assert state["state"] == "error" and state["error"].startswith("HTTP 500")
    assert not (context.state_dir / STATE_FILE).exists()


async def test_the_url_never_leaves_the_machine(context, mediamtx, caplog):
    caplog.set_level("DEBUG")
    mtx = await started(context, mediamtx, ("cam6", URL6))
    first = await mtx.status()
    mediamtx.reload_file()
    second = await mtx.status()
    await mtx.stop()

    assert "secret-pass" not in json.dumps([first.get("pulled_paths"), second.get("pulled_paths")])
    assert "secret-pass" not in json.dumps(first["configured_paths"])
    assert "secret-pass" not in caplog.text


async def test_stop_removes_nothing(context, mediamtx):
    mtx = await started(context, mediamtx, ("cam6", URL6))
    await mtx.status()
    writes = len(mediamtx.writes)

    await mtx.stop()

    assert len(mediamtx.writes) == writes
    assert "cam6" in mediamtx.config_paths


async def test_an_unsupported_url_is_never_sent(context, mediamtx):
    mtx = await started(context, mediamtx, ("cam6", "file:///etc/passwd"))

    state = (await mtx.status())["pulled_paths"]["cam6"]
    await mtx.stop()

    assert state == {
        "state": "error",
        "error": "unsupported URL scheme",
        "readded": 0,
        "last_readded": None,
    }
    assert mediamtx.writes == []


async def test_a_change_of_list_is_reported_at_once(context, mediamtx):
    reports: list[int] = []
    context = dataclasses.replace(context, report_now=lambda: reports.append(1))
    mtx = await started(context, mediamtx)

    await mtx.apply_config(config(("cam6", URL6)))
    await mtx.apply_config(config(("cam6", URL6)))  # same list: nothing to do
    await mtx.stop()

    assert "cam6" in mediamtx.config_paths
    assert len(reports) == 1
