"""The USB drive gets a fresh backup whenever sales are newer than its last one."""
import pytest

import controllers.backup_controller as backup
import models.settings as settings_model
from database.connection import db_conn


def _import(at):
    with db_conn() as conn:
        conn.execute("INSERT OR REPLACE INTO sales_daily (sale_date, plu, imported_at)"
                     " VALUES ('2026-12-24', '1', ?)", (at,))
        conn.commit()


def _backups(folder):
    return sorted(p.name for p in folder.rglob("supermarket_*.db"))


@pytest.fixture
def drive(test_db, tmp_path):
    folder = tmp_path / "usb"
    folder.mkdir()
    settings_model.set_setting("backup_local_path", str(folder))
    return folder


def test_backs_up_once_after_a_new_import(drive):
    _import("2000-01-01 06:00:00")
    backup.backup_after_import()
    assert len(_backups(drive)) == 1
    backup.backup_after_import()                 # nothing new since
    assert len(_backups(drive)) == 1


def test_backs_up_when_the_import_is_newer_than_the_drive(drive):
    old = drive / "supermarket_20000101_200000.db"
    old.write_bytes(b"old")
    _import("2000-01-02 06:00:00")
    backup.backup_after_import()
    assert len(_backups(drive)) == 2


def test_nothing_imported_nothing_written(drive):
    backup.backup_after_import()
    assert _backups(drive) == []


def test_unplugged_drive_does_not_raise_and_is_retried(drive, tmp_path):
    _import("2000-01-01 06:00:00")
    settings_model.set_setting("backup_local_path", str(tmp_path / "gone"))
    backup.backup_after_import()
    settings_model.set_setting("backup_local_path", str(drive))
    backup.backup_after_import()
    assert len(_backups(drive)) == 1
