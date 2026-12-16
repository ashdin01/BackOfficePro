"""Re-pointing the app's Windows scheduled tasks after an update.

PowerShell is faked here; ci/verify_scheduled_tasks.py runs the real thing on the
Windows build machine.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import utils.scheduled_tasks as st

EXE = "/apps/BackOfficePro-2.49.1/BackOfficePro.exe"


def _powershell(monkeypatch, stdout="updated\n", code=0):
    run = MagicMock(return_value=SimpleNamespace(returncode=code, stdout=stdout, stderr=""))
    monkeypatch.setattr(st.subprocess, "run", run)
    return run


@pytest.mark.parametrize("outcome", ["absent", "foreign", "current", "updated"])
def test_reports_what_powershell_did(monkeypatch, outcome):
    _powershell(monkeypatch, outcome + "\n")
    assert st.repoint_task("t", "--f", EXE) == outcome


def test_values_are_passed_as_environment_not_script(monkeypatch):
    run = _powershell(monkeypatch)
    nasty = "C:\\it's; a $(folder)\\BackOfficePro.exe"
    st.repoint_task("t", "--f", nasty)
    assert run.call_args.kwargs["env"]["BOP_EXE"] == nasty
    assert nasty not in " ".join(run.call_args.args[0])


@pytest.mark.parametrize("stdout,code", [("", 1), ("updated", 1), ("something odd", 0)])
def test_powershell_failure(monkeypatch, stdout, code):
    _powershell(monkeypatch, stdout, code)
    assert st.repoint_task("t", "--f", EXE) == "failed"


def test_powershell_missing(monkeypatch):
    monkeypatch.setattr(st.subprocess, "run", MagicMock(side_effect=FileNotFoundError))
    assert st.repoint_task("t", "--f", EXE) == "failed"


class TestRepointAll:
    @pytest.fixture(autouse=True)
    def not_temp(self, monkeypatch):
        monkeypatch.setattr(st.tempfile, "gettempdir", lambda: "/somewhere/temp")

    @pytest.fixture
    def marker(self, tmp_path):
        return tmp_path / "version.txt"

    def test_first_run_checks_every_task(self, monkeypatch, marker):
        _powershell(monkeypatch)
        assert st.repoint_all(EXE, "2.49.1", str(marker)) == dict.fromkeys(st.MANAGED, "updated")
        assert marker.read_text() == "2.49.1"

    @pytest.mark.parametrize("seen", ["2.49.0", "2.49.1", "2.9.9", "garbage"])
    def test_same_or_newer_copy_proceeds(self, monkeypatch, marker, seen):
        marker.write_text(seen)
        run = _powershell(monkeypatch)
        st.repoint_all(EXE, "2.49.1", str(marker))
        assert run.call_count == len(st.MANAGED)

    def test_opening_an_old_copy_changes_nothing(self, monkeypatch, marker):
        marker.write_text("2.50.0")
        run = _powershell(monkeypatch)
        assert st.repoint_all(EXE, "2.49.1", str(marker)) == {}
        run.assert_not_called()
        assert marker.read_text() == "2.50.0"

    def test_running_from_the_temp_folder_changes_nothing(self, monkeypatch, marker):
        run = _powershell(monkeypatch)
        assert st.repoint_all("/somewhere/temp/zip1/BackOfficePro.exe", "2.49.1", str(marker)) == {}
        run.assert_not_called()

    def test_unwritable_marker_is_not_fatal(self, monkeypatch, tmp_path):
        _powershell(monkeypatch, "absent")
        assert st.repoint_all(EXE, "2.49.1", str(tmp_path)) == dict.fromkeys(st.MANAGED, "absent")


class TestStart:
    @pytest.fixture
    def thread(self, monkeypatch):
        t = MagicMock()
        monkeypatch.setattr(st.threading, "Thread", t)
        return t

    def test_does_nothing_from_source(self, thread):
        st.start()
        thread.assert_not_called()

    def test_runs_in_the_installed_windows_app(self, thread, monkeypatch):
        monkeypatch.setattr(st, "sys", SimpleNamespace(
            platform="win32", frozen=True, executable=EXE))
        st.start()
        assert thread.call_args.kwargs["target"] is st.repoint_all
        assert thread.call_args.kwargs["args"][0] == EXE
        thread.return_value.start.assert_called_once()
