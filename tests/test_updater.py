"""Finding, downloading and undoing updates (utils/updater.py)."""
import hashlib
import json
import os
import sqlite3
from unittest.mock import MagicMock

import pytest

import config.settings as cfg
import controllers.backup_controller as bc
from utils import updater as up


# ── versions and the GitHub release list ──────────────────────────────────────

@pytest.mark.parametrize("text, expected", [
    ("2.50.0", (2, 50, 0)), ("v2.9.1", (2, 9, 1)), (" 3.0 ", (3, 0)), ("junk", ()), ("", ())])
def test_parse_version(text, expected):
    assert up.parse_version(text) == expected


def test_versions_compare_as_numbers_not_text():
    assert up.parse_version("2.10.0") > up.parse_version("2.9.0")


def _release(version, *, installer=True, sha=True, draft=False, pre=False):
    name = f"BackOfficePro-Setup-{version}.exe"
    assets = [{"name": f"BackOfficePro-{version}-windows.zip", "browser_download_url": "z"}]
    if installer:
        assets.append({"name": name, "browser_download_url": f"https://x/{name}", "size": 1000})
    if sha:
        assets.append({"name": name + ".sha256", "browser_download_url": f"https://x/{name}.sha256"})
    return {"tag_name": f"v{version}", "draft": draft, "prerelease": pre, "assets": assets,
            "body": f"Notes for {version}", "published_at": "2026-12-19T01:02:03Z"}


def _api(monkeypatch, releases, status=200):
    resp = MagicMock(status_code=status)
    resp.json.return_value = releases
    get = MagicMock(return_value=resp)
    monkeypatch.setattr(up.requests, "get", get)
    return get


def test_only_usable_releases_are_listed_newest_first(monkeypatch):
    _api(monkeypatch, [_release("2.50.0"), _release("2.52.0"), _release("2.51.0", draft=True),
                       _release("2.53.0", pre=True), _release("2.49.0", installer=False),
                       _release("2.48.0", sha=False)])
    found = up.fetch_releases("2.50.0")
    assert [r.version for r in found] == ["2.52.0", "2.50.0"]
    assert found[0].notes == "Notes for 2.52.0" and found[0].published == "2026-12-19"


def test_the_check_sends_nothing_about_the_shop(monkeypatch):
    get = _api(monkeypatch, [])
    up.fetch_releases("2.50.0")
    sent = json.dumps(get.call_args.kwargs) + get.call_args.args[0]
    assert get.call_args.kwargs["headers"]["User-Agent"] == "BackOfficePro-Updater/2.50.0"
    assert "@" not in sent and "Little Red" not in sent


@pytest.mark.parametrize("current, newest", [("2.50.0", "2.51.0"), ("2.9.9", "2.10.0")])
def test_newer_release_is_offered(monkeypatch, current, newest):
    _api(monkeypatch, [_release(newest), _release(current)])
    assert up.check_for_update(current).version == newest


@pytest.mark.parametrize("current", ["2.51.0", "2.52.0"])
def test_nothing_offered_when_up_to_date(monkeypatch, current):
    _api(monkeypatch, [_release("2.51.0")])
    assert up.check_for_update(current) is None


def test_no_releases_at_all(monkeypatch):
    _api(monkeypatch, [])
    assert up.check_for_update("2.50.0") is None


def test_unreachable_github_is_a_readable_error(monkeypatch):
    monkeypatch.setattr(up.requests, "get", MagicMock(side_effect=up.requests.ConnectionError("down")))
    with pytest.raises(up.UpdateError, match="Could not reach GitHub"):
        up.check_for_update("2.50.0")


def test_github_refusing_is_a_readable_error(monkeypatch):
    _api(monkeypatch, [], status=403)
    with pytest.raises(up.UpdateError, match="HTTP 403"):
        up.check_for_update("2.50.0")


def test_find_release(monkeypatch):
    _api(monkeypatch, [_release("2.51.0"), _release("2.50.0")])
    assert up.find_release("2.50.0").version == "2.50.0"
    with pytest.raises(up.UpdateError, match="no longer available"):
        up.find_release("1.0.0")


# ── downloading ───────────────────────────────────────────────────────────────

@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "DATA_DIR", str(tmp_path))
    return tmp_path


def _fake_downloads(monkeypatch, payload, sha_text=None, fail=None):
    sha_text = sha_text if sha_text is not None else hashlib.sha256(payload).hexdigest() + "  x.exe\n"

    def get(url, **kw):
        if fail:
            raise fail
        resp = MagicMock()
        resp.headers = {"Content-Length": str(len(payload))}
        if url.endswith(".sha256"):
            resp.text = sha_text
        else:
            resp.iter_content = lambda n: iter([payload[:5], payload[5:]])
        resp.__enter__ = lambda s: s
        resp.__exit__ = lambda *a: False
        return resp
    monkeypatch.setattr(up.requests, "get", get)


def _rel():
    return up.Release("2.51.0", "", "", "https://x/BackOfficePro-Setup-2.51.0.exe",
                      "BackOfficePro-Setup-2.51.0.exe", "https://x/a.sha256", 11)


def test_download_is_verified_and_reports_progress(data_dir, monkeypatch):
    _fake_downloads(monkeypatch, b"installer-bytes")
    seen = []
    path = up.download_installer(_rel(), lambda done, total: seen.append((done, total)))
    assert open(path, "rb").read() == b"installer-bytes"
    assert seen[-1] == (15, 15)


def test_old_downloads_are_cleared_first(data_dir, monkeypatch):
    _fake_downloads(monkeypatch, b"new")
    old = up.updates_dir() + "/BackOfficePro-Setup-2.0.0.exe"
    open(old, "w").close()
    up.download_installer(_rel())
    assert not os.path.exists(old)


def test_a_damaged_download_is_deleted_and_refused(data_dir, monkeypatch):
    _fake_downloads(monkeypatch, b"installer-bytes", sha_text="0" * 64 + "  x.exe")
    with pytest.raises(up.UpdateError, match="damaged"):
        up.download_installer(_rel())
    assert os.listdir(up.updates_dir()) == []


@pytest.mark.parametrize("bad", ["", "not a hash", "abc123"])
def test_unreadable_checksum_is_refused(data_dir, monkeypatch, bad):
    _fake_downloads(monkeypatch, b"x", sha_text=bad)
    with pytest.raises(up.UpdateError, match="checksum"):
        up.download_installer(_rel())


def test_a_dropped_download_is_a_readable_error(data_dir, monkeypatch):
    _fake_downloads(monkeypatch, b"x", fail=up.requests.ConnectionError("dropped"))
    with pytest.raises(up.UpdateError, match="download failed"):
        up.download_installer(_rel())


# ── before installing ─────────────────────────────────────────────────────────

def _store_db(path, version, rows=1):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE db_meta (version INTEGER)")
    conn.execute("INSERT INTO db_meta VALUES (?)", (version,))
    conn.execute("CREATE TABLE products (id INTEGER)")
    conn.executemany("INSERT INTO products VALUES (?)", [(i,) for i in range(rows)])
    conn.commit()
    conn.close()
    return str(path)


@pytest.fixture
def shop(data_dir, monkeypatch):
    monkeypatch.setattr(cfg, "STORES", [{"name": "Apple", "db": "backoffice.db"},
                                        {"name": "Cider", "db": "harcourt_cider.db"}])
    apple = _store_db(data_dir / "backoffice.db", 90, rows=3)
    cider = _store_db(data_dir / "harcourt_cider.db", 90, rows=1)
    return apple, cider


def test_every_store_is_backed_up_before_updating(shop):
    state = up.prepare_update("2.50.0")
    assert [s["name"] for s in state["stores"]] == ["Apple", "Cider"]
    for s, rows in zip(state["stores"], (3, 1)):
        assert os.path.basename(s["backup"]).startswith("supermarket_PRE_UPDATE_v2.50.0_")
        assert s["schema"] == 90
        assert sqlite3.connect(s["backup"]).execute("SELECT count(*) FROM products").fetchone()[0] == rows
    assert os.path.dirname(state["stores"][1]["backup"]).endswith("harcourt_cider")
    assert up.load_state()["previous_version"] == "2.50.0"


def test_a_store_without_a_database_is_skipped(shop, data_dir):
    os.remove(data_dir / "harcourt_cider.db")
    assert [s["name"] for s in up.prepare_update("2.50.0")["stores"]] == ["Apple"]


def test_no_update_if_a_backup_cannot_be_made(shop, monkeypatch):
    monkeypatch.setattr(bc, "do_backup", lambda *a, **k: (False, "disk full"))
    with pytest.raises(up.UpdateError, match="disk full"):
        up.prepare_update("2.50.0")
    assert up.load_state() is None


def test_state_is_none_when_missing_or_unreadable(data_dir):
    assert up.load_state() is None
    (data_dir / "last_update.json").write_text("{not json")
    assert up.load_state() is None


# ── going back ────────────────────────────────────────────────────────────────

def test_nothing_to_go_back_to_without_an_update(shop):
    assert up.rollback_plan() is None


def test_going_back_needs_no_restore_if_the_update_changed_nothing(shop):
    up.prepare_update("2.50.0")
    plan = up.rollback_plan()
    assert plan.previous_version == "2.50.0" and plan.restores == [] and not plan.problem


def test_a_database_the_update_upgraded_must_be_restored(shop):
    up.prepare_update("2.50.0")
    sqlite3.connect(shop[0]).execute("UPDATE db_meta SET version=91").connection.commit()
    plan = up.rollback_plan()
    assert [r["name"] for r in plan.restores] == ["Apple"]      # Cider was not upgraded
    assert not plan.problem


def test_a_missing_backup_blocks_going_back(shop):
    state = up.prepare_update("2.50.0")
    sqlite3.connect(shop[0]).execute("UPDATE db_meta SET version=91").connection.commit()
    os.remove(state["stores"][0]["backup"])
    assert "backup taken before it is missing" in up.rollback_plan().problem


def test_restoring_puts_the_old_data_back_and_keeps_the_new(shop, data_dir):
    up.prepare_update("2.50.0")
    conn = sqlite3.connect(shop[0])
    conn.execute("UPDATE db_meta SET version=91")
    conn.execute("INSERT INTO products VALUES (99)")
    conn.commit()
    conn.close()
    plan = up.rollback_plan()
    up.restore_databases(plan)
    live = sqlite3.connect(shop[0])
    assert live.execute("SELECT version FROM db_meta").fetchone()[0] == 90      # not re-migrated
    assert live.execute("SELECT count(*) FROM products").fetchone()[0] == 3
    kept = [f for f in os.listdir(bc.get_backup_dir(shop[0])) if "PRE_ROLLBACK" in f]
    assert len(kept) == 1
    assert sqlite3.connect(os.path.join(bc.get_backup_dir(shop[0]), kept[0])).execute(
        "SELECT count(*) FROM products").fetchone()[0] == 4


def test_nothing_is_restored_if_the_current_data_cannot_be_kept(shop, monkeypatch):
    up.prepare_update("2.50.0")
    sqlite3.connect(shop[0]).execute("UPDATE db_meta SET version=91").connection.commit()
    plan = up.rollback_plan()
    monkeypatch.setattr(bc, "do_backup", lambda *a, **k: (False, "disk full"))
    with pytest.raises(up.UpdateError, match="disk full"):
        up.restore_databases(plan)
    assert sqlite3.connect(shop[0]).execute("SELECT version FROM db_meta").fetchone()[0] == 91


def test_clear_state(shop):
    up.prepare_update("2.50.0")
    up.clear_state()
    up.clear_state()                   # already gone: no error
    assert up.rollback_plan() is None


# ── handing over to the installer ─────────────────────────────────────────────

def test_script_waits_for_the_installer_then_reopens_the_app():
    s = up.build_update_script(r"C:\u\Setup 2.51.exe", r"C:\u\install.log", r"C:\old\a.exe", r"C:\new\a.exe")
    lines = s.splitlines()
    assert lines[1].startswith('start "" /wait "C:\\u\\Setup 2.51.exe" /VERYSILENT')
    assert '"/LOG=C:\\u\\install.log"' in lines[1]
    assert 'if exist "C:\\new\\a.exe" (' in s
    assert s.index('start "" "C:\\new\\a.exe"') < s.index('start "" "C:\\old\\a.exe"')


def test_percent_signs_in_a_path_survive_batch_files():
    assert "50%%" in up.build_update_script("s.exe", "l", "o.exe", r"C:\50%\n.exe")


def test_launching_writes_the_script_and_starts_it_detached(data_dir, monkeypatch):
    popen = MagicMock()
    monkeypatch.setattr(up.subprocess, "Popen", popen)
    installer = str(data_dir / "Setup.exe")
    script = up.launch_installer(installer, old_exe="old.exe", new_exe="new.exe")
    assert open(script, newline="").read() == up.build_update_script(
        installer, str(data_dir / "install.log"), "old.exe", "new.exe")
    assert popen.call_args.args[0] == ["cmd.exe", "/c", script]
    assert popen.call_args.kwargs["close_fds"] is True


def test_only_the_installed_windows_app_can_update_itself():
    assert up.can_self_update() is False        # tests run from source on Linux


def test_default_install_location(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\x\AppData\Local")
    assert up.default_install_exe().endswith(os.path.join("Programs", "BackOfficePro", "BackOfficePro.exe"))


# ── an older program must never open a newer database ─────────────────────────

def test_an_older_app_refuses_a_newer_database(test_db):
    from database.migrations import apply_migrations
    conn = sqlite3.connect(test_db)
    conn.execute("UPDATE db_meta SET version = 9999")
    conn.commit()
    conn.close()
    with pytest.raises(RuntimeError, match="newer BackOfficePro"):
        apply_migrations()
