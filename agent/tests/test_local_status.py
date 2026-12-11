"""state/status.json for local tools (ADR 0025)."""

import json
import logging
import os

from osmira_agent import local_status
from osmira_agent.local_status import StatusFile


def test_written_whole_without_temporary_file_left(tmp_path):
    status_file = StatusFile(tmp_path / "state")

    assert status_file.write({"a": 1}, True, "2026-12-11T10:00:00+00:00")

    written = json.loads(status_file.path.read_text())
    assert written["status"] == {"a": 1} and written["core_reached"] is True
    assert [p.name for p in status_file.path.parent.iterdir()] == ["status.json"]


def test_replace_refused_by_a_reader_is_tried_again(tmp_path, monkeypatch):
    calls = []
    real_replace = os.replace

    def busy_once(src, dst):
        calls.append(dst)
        if len(calls) == 1:
            raise PermissionError("held by a reader")
        real_replace(src, dst)

    monkeypatch.setattr(local_status.os, "replace", busy_once)
    monkeypatch.setattr(local_status, "RETRY_PAUSE_S", 0)

    assert StatusFile(tmp_path).write({}, False, None)
    assert len(calls) == 2


def test_a_lasting_failure_is_logged_once_and_not_raised(tmp_path, monkeypatch, caplog):
    def always_busy(src, dst):
        raise PermissionError("held by a reader")

    monkeypatch.setattr(local_status.os, "replace", always_busy)
    monkeypatch.setattr(local_status, "RETRY_PAUSE_S", 0)
    status_file = StatusFile(tmp_path)

    with caplog.at_level(logging.WARNING):
        assert not status_file.write({}, False, None)
        assert not status_file.write({}, False, None)

    assert len([r for r in caplog.records if "not written" in r.message]) == 1
