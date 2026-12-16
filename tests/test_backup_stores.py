"""Backups and restores must act on the store that is active *now*."""
import sqlite3

import config.settings as cfg
import controllers.backup_controller as bc
import database.connection as dbc


def _make(path, name):
    conn = sqlite3.connect(path)
    for t in bc._REQUIRED_TABLES:
        conn.execute(f"CREATE TABLE {t} (id INTEGER, name TEXT)")
    conn.execute("INSERT INTO products VALUES (1, ?)", (name,))
    conn.commit()
    conn.close()
    return str(path)


def _product(path):
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT name FROM products").fetchone()[0]
    finally:
        conn.close()


def test_backup_follows_a_store_switch_after_import(tmp_path, monkeypatch):
    _make(tmp_path / "backoffice.db", "apple")
    cider = _make(tmp_path / "harcourt_cider.db", "cider")
    monkeypatch.setattr(dbc, "DATABASE_PATH", cider)
    dest = str(tmp_path / "out" / "b.db")
    ok, msg = bc.do_backup(dest)
    assert ok, msg
    assert _product(dest) == "cider"


def test_restore_follows_a_store_switch_after_import(tmp_path, monkeypatch):
    apple = _make(tmp_path / "backoffice.db", "apple")
    monkeypatch.setattr(dbc, "DATABASE_PATH", apple)
    cider = _make(tmp_path / "harcourt_cider.db", "cider")
    src = _make(tmp_path / "src.db", "cider-old")
    monkeypatch.setattr(dbc, "DATABASE_PATH", cider)                # log in to Cider
    monkeypatch.setattr("database.migrations.apply_migrations", lambda: None)
    bc.restore_backup(src)
    assert _product(apple) == "apple"
    assert _product(cider) == "cider-old"


# ── fixtures for the rest ─────────────────────────────────────────────────────
import os
from unittest.mock import MagicMock, patch

import pytest

import database.connection as dbc


def _store_db(path, store, abn, products=True):
    conn = sqlite3.connect(path)
    for t in bc._REQUIRED_TABLES:
        conn.execute(f"CREATE TABLE {t} (id INTEGER, name TEXT)")
    if products:
        conn.execute("INSERT INTO products VALUES (1, ?)", (store,))
    conn.execute("CREATE TABLE settings (key TEXT, value TEXT)")
    conn.executemany("INSERT INTO settings VALUES (?, ?)",
                     [("store_name", store), ("store_abn", abn)])
    conn.commit()
    conn.close()
    return str(path)


@pytest.fixture
def stores(tmp_path, monkeypatch):
    apple = _store_db(tmp_path / "backoffice.db", "Little Red Apple", "95 083 232 973")
    cider = _store_db(tmp_path / "harcourt_cider.db", "Harcourt Cider", "86 076 787 801")
    monkeypatch.setattr(cfg, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(dbc, "DATABASE_PATH", apple)

    def use(path):
        monkeypatch.setattr(dbc, "DATABASE_PATH", path)
    return apple, cider, use


class TestSeparateFolders:
    def test_first_store_keeps_the_existing_folder(self, stores):
        assert bc.get_backup_dir() == bc._BACKUP_DIR

    def test_second_store_gets_its_own_folder(self, stores):
        _, cider, use = stores
        use(cider)
        assert os.path.dirname(bc.silent_auto_backup()) == os.path.join(bc._BACKUP_DIR, "harcourt_cider")

    def test_one_stores_pruning_leaves_the_other_alone(self, stores):
        _, cider, use = stores
        os.makedirs(bc._BACKUP_DIR, exist_ok=True)
        mine = [f"supermarket_20200101_0{h}0000.db" for h in range(1, 8)]
        for name in mine:
            open(os.path.join(bc._BACKUP_DIR, name), "w").close()
        use(cider)
        assert bc.silent_auto_backup()
        assert set(mine) <= set(os.listdir(bc._BACKUP_DIR))

    def test_last_backup_time_is_per_store(self, stores):
        _, cider, use = stores
        assert bc.silent_auto_backup()
        use(cider)
        assert bc.get_last_backup_time() is None

    def test_pre_migration_backup_goes_with_its_store(self, stores):
        _, cider, _ = stores
        assert os.path.dirname(bc.pre_migration_backup(cider, 5)).endswith("harcourt_cider")


class TestWrongStore:
    def test_other_store_is_refused_and_nothing_changes(self, stores):
        apple, cider, _ = stores
        with pytest.raises(RuntimeError, match="backup of Harcourt Cider"):
            bc.restore_backup(cider)
        assert _product(apple) == "Little Red Apple"

    def test_same_abn_is_allowed_after_a_rename(self, stores, tmp_path):
        src = _store_db(tmp_path / "old.db", "The Little Red Apple", "95083232973")
        assert bc.wrong_store_message(src) is None

    def test_names_decide_when_there_is_no_abn(self, stores, tmp_path):
        src = _store_db(tmp_path / "old.db", "Somewhere Else", "")
        assert "Somewhere Else" in bc.wrong_store_message(src)

    def test_new_pc_accepts_any_store(self, stores, tmp_path):
        _, cider, use = stores
        use(_store_db(tmp_path / "fresh.db", "My Supermarket", "", products=False))
        assert bc.wrong_store_message(cider) is None


class TestImages:
    @pytest.fixture
    def usb(self, stores, tmp_path, monkeypatch):
        (tmp_path / "images").mkdir()
        monkeypatch.setattr(bc, "_images_dir", lambda: str(tmp_path / "images"))
        (tmp_path / "images" / "a.jpg").write_bytes(b"aaa")
        folder = tmp_path / "usb"
        folder.mkdir()
        monkeypatch.setattr(bc, "get_backup_local_path", lambda: str(folder))
        return folder

    def test_images_are_copied_with_the_usb_backup(self, usb):
        ok, msg = bc.backup_to_local_path()
        assert ok and "1 new or changed product image" in msg
        assert (usb / "images" / "a.jpg").read_bytes() == b"aaa"

    def test_only_changes_are_copied_next_time(self, usb, tmp_path):
        bc.copy_images_to(str(usb))
        assert bc.copy_images_to(str(usb)) == 0
        (tmp_path / "images" / "a.jpg").write_bytes(b"changed")
        assert bc.copy_images_to(str(usb)) == 1

    def test_an_image_deleted_on_the_pc_stays_in_the_backup(self, usb, tmp_path):
        bc.copy_images_to(str(usb))
        os.remove(tmp_path / "images" / "a.jpg")
        bc.copy_images_to(str(usb))
        assert (usb / "images" / "a.jpg").exists()

    def test_second_store_database_goes_in_a_subfolder(self, usb, stores):
        _, cider, use = stores
        use(cider)
        assert bc.backup_to_local_path()[0]
        assert list((usb / "harcourt_cider").glob("supermarket_*.db"))
        assert not list(usb.glob("supermarket_*.db"))

    def test_image_failure_is_reported(self, usb, monkeypatch):
        monkeypatch.setattr(bc, "copy_images_to", MagicMock(side_effect=OSError("disk full")))
        ok, msg = bc.backup_to_local_path()
        assert not ok and "disk full" in msg

    @pytest.mark.parametrize("sub", ["", "harcourt_cider"])
    def test_restore_puts_missing_images_back(self, usb, tmp_path, sub):
        bc.copy_images_to(str(usb))
        os.remove(tmp_path / "images" / "a.jpg")
        assert bc.restore_images(str(usb / sub / "x.db")) == 1
        assert (tmp_path / "images" / "a.jpg").read_bytes() == b"aaa"

    def test_restore_never_overwrites_an_image(self, usb, tmp_path):
        bc.copy_images_to(str(usb))
        (tmp_path / "images" / "a.jpg").write_bytes(b"newer")
        assert bc.restore_images(str(usb / "x.db")) == 0


class TestOffsite:
    @pytest.fixture
    def onedrive(self, stores, tmp_path, monkeypatch):
        (tmp_path / "images").mkdir()
        (tmp_path / "images" / "a.jpg").write_bytes(b"aaa")
        monkeypatch.setattr(bc, "_images_dir", lambda: str(tmp_path / "images"))
        folder = tmp_path / "OneDrive"
        folder.mkdir()
        monkeypatch.setattr(bc, "get_backup_offsite_path", lambda: str(folder))
        return folder

    def test_database_and_images_are_copied(self, onedrive):
        ok, msg = bc.backup_to_offsite_path()
        assert ok, msg
        (db,) = onedrive.glob("supermarket_*.db")
        assert _product(db) == "Little Red Apple"
        assert (onedrive / "images" / "a.jpg").read_bytes() == b"aaa"

    def test_second_store_gets_a_subfolder(self, onedrive, stores):
        _, cider, use = stores
        use(cider)
        assert bc.backup_to_offsite_path()[0]
        assert list((onedrive / "harcourt_cider").glob("supermarket_*.db"))
        assert not list(onedrive.glob("supermarket_*.db"))

    def test_missing_folder_mentions_onedrive(self, monkeypatch):
        monkeypatch.setattr(bc, "get_backup_offsite_path", lambda: "/nonexistent/OneDrive")
        ok, msg = bc.backup_to_offsite_path()
        assert not ok and "OneDrive" in msg

    def test_unconfigured(self, monkeypatch):
        monkeypatch.setattr(bc, "get_backup_offsite_path", lambda: "")
        assert bc.backup_to_offsite_path() == (False, "No backup folder configured.")


class TestBackupOnClose:
    @pytest.fixture
    def run(self, monkeypatch):
        import views.main_window as mw
        ctrl = MagicMock()
        ctrl.get_backup_local_path.return_value = "/usb"
        ctrl.get_backup_offsite_path.return_value = "/onedrive"
        ctrl.backup_to_local_path.return_value = (True, "ok")
        ctrl.backup_to_offsite_path.return_value = (True, "ok")
        monkeypatch.setattr(mw, "backup_ctrl", ctrl)
        return ctrl, lambda: mw.MainWindow._silent_auto_backup(None)

    def test_all_three_copies_are_made(self, run):
        ctrl, go = run
        go()
        ctrl.silent_auto_backup.assert_called_once()
        ctrl.backup_to_local_path.assert_called_once()
        ctrl.backup_to_offsite_path.assert_called_once()

    def test_unplugged_usb_does_not_stop_offsite(self, run):
        ctrl, go = run
        ctrl.backup_to_local_path.return_value = (False, "not found")
        go()
        ctrl.backup_to_offsite_path.assert_called_once()

    def test_a_crash_in_one_does_not_stop_the_other(self, run):
        ctrl, go = run
        ctrl.backup_to_local_path.side_effect = OSError("boom")
        go()
        ctrl.backup_to_offsite_path.assert_called_once()

    def test_unset_folders_are_skipped(self, run):
        ctrl, go = run
        ctrl.get_backup_local_path.return_value = ""
        ctrl.get_backup_offsite_path.return_value = ""
        go()
        ctrl.backup_to_local_path.assert_not_called()
        ctrl.backup_to_offsite_path.assert_not_called()
