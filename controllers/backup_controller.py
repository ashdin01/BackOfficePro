import logging
import os
import re
import shutil
import sqlite3
import threading
from datetime import datetime, timedelta
from urllib.parse import quote

import config.settings as _cfg
import database.connection as _db_conn
import models.settings as settings_model

_DEFAULT_BACKUP_DIR = os.path.join(os.path.expanduser("~"), "BackOfficeBackups")
_BACKUP_DIR = _DEFAULT_BACKUP_DIR
_REQUIRED_TABLES = {"products", "suppliers", "departments", "purchase_orders"}
_BACKUP_RE = re.compile(r'^supermarket_(\d{8}_\d{6})\.db$')
_STAMP_FMT = "%Y%m%d_%H%M%S"

# Retention for standard (timestamped) backups — see select_backups_to_keep().
_KEEP_NEWEST = 3        # always keep the newest few, however many closes in a day
_KEEP_DAILY = 7         # newest backup of each of the last 7 days
_KEEP_WEEKLY = 4        # newest backup of each of the 4 weeks before that
_KEEP_MONTHLY = 12      # newest backup of each of the last 12 months

# Safety copies taken before a restore or migration. Not part of the rolling
# history above (get_last_backup_time ignores them); only the newest few are kept.
_SAFETY_PREFIXES = ("supermarket_PRE_RESTORE_", "supermarket_PRE_MIGRATION_", "supermarket_PRE_MERGE_",
                    "supermarket_PRE_UPDATE_", "supermarket_PRE_ROLLBACK_")
_KEEP_SAFETY = 5
# A backup older than this is flagged as stale in the sidebar and triggers a
# scheduled backup while the app is open.
STALE_AFTER = timedelta(hours=24)


def _db_path() -> str:
    """The active store's database. Read on every call: logging in to another
    store changes it, so it must never be copied at import time."""
    return _db_conn.DATABASE_PATH


def _store_subdir(db_path) -> str:
    """Folder name that keeps a second store's backups apart from the first's.
    The first configured store (and any unknown database) uses the top folder,
    which is where its backups have always been."""
    name = os.path.basename(db_path)
    if name in {s['db'] for s in _cfg.STORES[1:]}:
        return os.path.splitext(name)[0]
    return ''


def get_backup_dir(db_path=None) -> str:
    sub = _store_subdir(db_path or _db_path())
    return os.path.join(_BACKUP_DIR, sub) if sub else _BACKUP_DIR


def verify_backup(path) -> tuple[bool, str]:
    """Open path read-only and run SQLite's integrity_check.
    Returns (ok, detail); detail is 'ok' or the first problem reported.

    immutable=1 stops SQLite creating -wal/-shm sidecar files next to a backup
    that was saved in WAL mode (a plain read-only open leaves them behind)."""
    try:
        conn = sqlite3.connect(f"file:{quote(os.path.abspath(path))}?immutable=1", uri=True)
        try:
            rows = conn.execute("PRAGMA integrity_check").fetchall()
        finally:
            conn.close()
        detail = str(rows[0][0]) if rows else "no result"
        return detail == "ok", detail
    except Exception as e:
        return False, str(e)


def do_backup(dest_path, src_path=None) -> tuple[bool, str]:
    """Snapshot the live DB (or src_path) to dest_path using the SQLite online
    backup API, then verify the copy with PRAGMA integrity_check. A copy that
    fails verification is deleted so it can never be mistaken for a good backup.
    Returns (success: bool, message: str)."""
    try:
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        src  = sqlite3.connect(src_path or _db_path())
        dest = sqlite3.connect(dest_path)
        try:
            src.backup(dest)
        finally:
            dest.close()
            src.close()
        ok, detail = verify_backup(dest_path)
        if not ok:
            try:
                os.remove(dest_path)
            except OSError:
                logging.exception("could not remove unverified backup %s", dest_path)
            raise RuntimeError(f"Backup failed integrity check: {detail}")
        size = os.path.getsize(dest_path)
        logging.info("Backup created: %s (%.1f KB)", dest_path, size / 1024)
        return True, f"Backup saved:\n{dest_path}\n({size/1024:.1f} KB)"
    except Exception as e:
        logging.error("Backup failed to %s: %s", dest_path, e)
        return False, str(e)


def select_backups_to_keep(stamps, now=None) -> set:
    """Decide which timestamped backups survive pruning (grandfather-father-son).

    stamps is an iterable of datetimes. Kept: the newest _KEEP_NEWEST; the newest
    of each of the last _KEEP_DAILY days; the newest of each of the following
    _KEEP_WEEKLY weeks; the newest of each of the last _KEEP_MONTHLY months.
    Retention is by age, not file count, so a day with many restarts can never
    push out the older history.
    """
    now = now or datetime.now()
    today = now.date()
    ordered = sorted(stamps, reverse=True)
    keep = set(ordered[:_KEEP_NEWEST])
    seen = set()
    for st in ordered:                       # newest first, so first hit per bucket wins
        age_days = (today - st.date()).days
        buckets = []
        if 0 <= age_days < _KEEP_DAILY:
            buckets.append(("d", age_days))
        elif _KEEP_DAILY <= age_days < _KEEP_DAILY + 7 * _KEEP_WEEKLY:
            buckets.append(("w", (age_days - _KEEP_DAILY) // 7))
        month_age = (today.year - st.year) * 12 + today.month - st.month
        if 0 <= month_age < _KEEP_MONTHLY:
            buckets.append(("m", month_age))
        for b in buckets:
            if b not in seen:
                seen.add(b)
                keep.add(st)
    return keep


def prune_backups(folder, now=None) -> int:
    """Apply the retention policy to the standard backups in folder.
    Only supermarket_<timestamp>.db files are considered; anything else in the
    folder is never touched. Returns the number of files removed."""
    found = {}
    for f in os.listdir(folder):
        m = _BACKUP_RE.match(f)
        if m:
            found[datetime.strptime(m.group(1), _STAMP_FMT)] = f
    keep = select_backups_to_keep(found, now)
    removed = 0
    for st, name in found.items():
        if st not in keep:
            os.remove(os.path.join(folder, name))
            removed += 1
    return removed


def prune_safety_backups(folder=None) -> int:
    """Keep only the newest _KEEP_SAFETY PRE_RESTORE and PRE_MIGRATION copies."""
    folder = folder or get_backup_dir()
    removed = 0
    try:
        for prefix in _SAFETY_PREFIXES:
            files = sorted(f for f in os.listdir(folder)
                           if f.startswith(prefix) and f.endswith(".db"))
            for old in files[:-_KEEP_SAFETY]:
                os.remove(os.path.join(folder, old))
                removed += 1
    except FileNotFoundError:
        pass
    except Exception:
        logging.exception("safety backup pruning failed")
    return removed


def pre_migration_backup(db_path, from_version) -> str:
    """Snapshot db_path before pending migrations run. Raises RuntimeError if the
    backup cannot be written and verified, so a migration never runs unprotected."""
    ts   = datetime.now().strftime(_STAMP_FMT)
    dest = os.path.join(get_backup_dir(db_path), f"supermarket_PRE_MIGRATION_v{from_version}_{ts}.db")
    ok, msg = do_backup(dest, src_path=db_path)
    if not ok:
        raise RuntimeError(f"Could not back up the database before upgrading it: {msg}")
    prune_safety_backups(get_backup_dir(db_path))
    return dest


def pre_merge_backup() -> str:
    """Verified snapshot of the live DB before a product merge. Raises RuntimeError
    if it cannot be made, so a merge never runs unprotected."""
    ts   = datetime.now().strftime(_STAMP_FMT)
    dest = os.path.join(get_backup_dir(), f"supermarket_PRE_MERGE_{ts}.db")
    ok, msg = do_backup(dest)
    if not ok:
        raise RuntimeError(f"Could not back up the database before merging: {msg}")
    prune_safety_backups()
    return dest


def silent_auto_backup() -> str | None:
    """
    Create a verified, timestamped backup and apply the retention policy.
    Returns the dest path on success, None on failure.
    """
    ts   = datetime.now().strftime(_STAMP_FMT)
    dest = os.path.join(get_backup_dir(), f"supermarket_{ts}.db")
    ok, _ = do_backup(dest)
    if not ok:
        return None
    try:
        prune_backups(get_backup_dir())
    except Exception:
        logging.exception("backup pruning failed")
    prune_safety_backups()
    return dest


def get_backup_local_path() -> str:
    """Return the extra backup folder setting (e.g. a USB drive), or '' if not set."""
    return (settings_model.get_setting('backup_local_path') or '').strip()


def get_backup_offsite_path() -> str:
    """Return the offsite backup folder setting (e.g. a OneDrive folder), or '' if not set."""
    return (settings_model.get_setting('backup_offsite_path') or '').strip()


def backup_to_local_path() -> tuple[bool, str]:
    """Snapshot the live DB and product images into the USB / external drive folder.
    Returns (success, message); an unconfigured path is reported as failure."""
    return _backup_to_folder(get_backup_local_path(), "local",
                             "Is the USB / external drive plugged in?")


def backup_to_offsite_path() -> tuple[bool, str]:
    """Snapshot the live DB and product images into the offsite folder — a folder
    that OneDrive (or similar) uploads by itself. Returns (success, message)."""
    return _backup_to_folder(get_backup_offsite_path(), "offsite",
                             "Is OneDrive installed and signed in on this computer?")


def _backup_to_folder(folder, kind, not_found_hint) -> tuple[bool, str]:
    """Back up into a user-chosen folder and note how it went (for the health
    check), on top of the standard auto-backup. Prunes only files matching the
    supermarket_<timestamp>.db naming pattern, so anything else the user keeps
    in that folder is never touched."""
    ok, msg = _copy_to_folder(folder, not_found_hint)
    if folder:        # an unset folder is not a failure, just not in use
        try:
            from controllers.health_controller import record_backup
            record_backup(kind, ok, msg)
        except Exception:
            logging.exception("Could not record the %s backup result", kind)
    return ok, msg


def _newest_import() -> datetime | None:
    """When sales were last imported, daily or hourly (local time)."""
    with _db_conn.db_conn() as conn:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        stamps = [conn.execute(f"SELECT MAX(imported_at) FROM {t}").fetchone()[0]
                  for t in ("sales_daily", "sales_hourly") if t in tables]
    stamps = [s for s in stamps if s]
    return datetime.fromisoformat(max(stamps)) if stamps else None


def _newest_backup_in(folder) -> datetime | None:
    store_folder = os.path.join(folder, _store_subdir(_db_path()))
    if not os.path.isdir(store_folder):
        return None
    stamps = [m.group(1) for m in map(_BACKUP_RE.match, os.listdir(store_folder)) if m]
    return datetime.strptime(max(stamps), _STAMP_FMT) if stamps else None


def backup_after_import(background: bool = False) -> None:
    """Back up to the USB / external drive if sales have been imported since its
    newest backup. Call after any import; it does nothing when there is no drive
    folder set or the drive is already up to date, and never raises. An
    unplugged drive is recorded for the health check and retried next call.

    background=True copies on a separate thread so a slow drive doesn't freeze
    the window. Scripts must leave it False, or may exit before it finishes.
    """
    try:
        folder = get_backup_local_path()
        if not folder:
            return
        imported = _newest_import()
        if imported is None:
            return
        backed_up = _newest_backup_in(folder)
        if backed_up is not None and imported < backed_up:
            return
        if background:
            threading.Thread(target=_backup_to_drive, name="import-backup").start()
        else:
            _backup_to_drive()
    except Exception:
        logging.exception("Backup after import failed")


def _backup_to_drive() -> None:
    try:
        ok, msg = backup_to_local_path()
        log = logging.info if ok else logging.warning
        log("Backup after import %s: %s", "written" if ok else "failed", msg.replace("\n", " "))
    except Exception:
        logging.exception("Backup after import failed")


def _copy_to_folder(folder, not_found_hint) -> tuple[bool, str]:
    if not folder:
        return False, "No backup folder configured."
    if not os.path.isdir(folder):
        return False, f"Backup folder not found:\n{folder}\n\n{not_found_hint}"

    store_folder = os.path.join(folder, _store_subdir(_db_path()))
    ts   = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = os.path.join(store_folder, f"supermarket_{ts}.db")
    ok, msg = do_backup(dest)
    if not ok:
        return False, msg

    try:
        prune_backups(store_folder)
    except Exception:
        logging.exception("local-path backup pruning failed")

    try:
        copied = copy_images_to(folder)
    except Exception as e:
        logging.exception("product image backup failed")
        return False, f"{msg}\n\nThe database was saved, but the product images were not:\n{e}"
    if copied:
        msg += f"\n{copied} new or changed product image{'s' if copied != 1 else ''} copied."
    return True, msg


def _images_dir() -> str:
    return os.path.join(_cfg.DATA_DIR, 'images')


def copy_images_to(folder) -> int:
    """Copy product images that are new or changed into folder/images.
    Never deletes from the backup. Returns the number of files copied."""
    src_dir = _images_dir()
    if not os.path.isdir(src_dir):
        return 0
    dest_dir = os.path.join(folder, 'images')
    os.makedirs(dest_dir, exist_ok=True)
    copied = 0
    for entry in os.scandir(src_dir):
        if not entry.is_file():
            continue
        dest = os.path.join(dest_dir, entry.name)
        src_stat = entry.stat()
        try:
            have = os.stat(dest)
            # FAT-formatted USB sticks store times to the nearest 2 seconds.
            if have.st_size == src_stat.st_size and abs(have.st_mtime - src_stat.st_mtime) <= 2:
                continue
        except FileNotFoundError:
            pass
        shutil.copy2(entry.path, dest + '.tmp')
        os.replace(dest + '.tmp', dest)
        copied += 1
    return copied


def restore_images(backup_path) -> int:
    """Put back any product images missing from this PC, from the images folder
    saved alongside backup_path. Existing images are never overwritten.
    Returns the number of files restored."""
    here = os.path.dirname(os.path.abspath(backup_path))
    for folder in (here, os.path.dirname(here)):   # second store sits one level down
        src_dir = os.path.join(folder, 'images')
        if os.path.isdir(src_dir):
            break
    else:
        return 0
    os.makedirs(_images_dir(), exist_ok=True)
    restored = 0
    for entry in os.scandir(src_dir):
        dest = os.path.join(_images_dir(), entry.name)
        if entry.is_file() and not entry.name.endswith('.tmp') and not os.path.exists(dest):
            shutil.copy2(entry.path, dest)
            restored += 1
    return restored


def _store_identity(path) -> tuple[str, str, bool]:
    """(store_name, abn digits, has any products) for a database file."""
    conn = sqlite3.connect(path)
    try:
        try:
            s = dict(conn.execute(
                "SELECT key, value FROM settings WHERE key IN ('store_name', 'store_abn')"))
        except sqlite3.OperationalError:
            s = {}
        has_products = conn.execute("SELECT 1 FROM products LIMIT 1").fetchone() is not None
    finally:
        conn.close()
    return ((s.get('store_name') or '').strip(),
            re.sub(r'\D', '', s.get('store_abn') or ''), has_products)


def wrong_store_message(src_path) -> str | None:
    """A message for the user if src_path is a backup of a different store from
    the active one, else None. An empty database (new PC) accepts any store."""
    try:
        live_name, live_abn, live_has_products = _store_identity(_db_path())
    except sqlite3.Error:
        return None     # a missing or damaged live database must still be restorable
    src_name, src_abn, _ = _store_identity(src_path)
    if not live_has_products:
        return None
    if live_abn and src_abn:
        different = live_abn != src_abn
    else:
        different = bool(live_name and src_name and live_name.casefold() != src_name.casefold())
    if not different:
        return None
    return (f"This is a backup of {src_name or 'another store'}, but you are logged in "
            f"to {live_name or 'a different store'}.\n\nNothing has been changed. To restore "
            f"it, log in to {src_name or 'that store'} first.")


def get_last_backup_time() -> datetime | None:
    """
    Return the datetime of the most recent standard backup in the backup dir,
    or None. PRE_RESTORE_ and other non-standard filenames are ignored.
    """
    try:
        timestamps = [
            m.group(1)
            for f in os.listdir(get_backup_dir())
            if (m := _BACKUP_RE.match(f))
        ]
        if timestamps:
            return datetime.strptime(max(timestamps), _STAMP_FMT)
    except FileNotFoundError:
        pass    # no backup folder yet — same as no backups
    except Exception:
        logging.exception("get_last_backup_time failed")
    return None


def is_backup_stale(now=None) -> bool:
    """True when there is no standard backup, or the newest is older than STALE_AFTER."""
    last = get_last_backup_time()
    return last is None or (now or datetime.now()) - last > STALE_AFTER


def validate_backup_file(path) -> tuple[bool, set]:
    """
    Check that path is a readable SQLite file with the required tables and
    a schema_version entry in settings, confirming it is a BackOfficePro database.
    Returns (valid: bool, missing_tables: set).
    """
    try:
        conn = sqlite3.connect(path)
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()}
        missing = _REQUIRED_TABLES - tables
        if not missing:
            # v54+: version lives in db_meta; pre-v54: it lives in settings.
            has_version = (
                ('db_meta' in tables and
                 conn.execute("SELECT version FROM db_meta").fetchone() is not None)
                or
                ('settings' in tables and
                 conn.execute(
                     "SELECT value FROM settings WHERE key='schema_version'"
                 ).fetchone() is not None)
            )
            if not has_version:
                missing.add('schema version marker')
        conn.close()
        return (len(missing) == 0), missing
    except Exception as e:
        raise RuntimeError(f"Could not read file: {e}") from e


def restore_backup(src_path) -> None:
    """
    Restore src_path over the live database using the SQLite backup API.
    Re-validates required tables on the same connection used to copy,
    eliminating any window between the caller's validation and the write.
    Raises RuntimeError on validation failure, or any sqlite3 error on copy failure.

    Closes the calling thread's pooled connection before writing, then
    invalidates all other threads' connections so they reopen fresh handles
    to the restored database on their next query.
    """
    from database.connection import close_thread_connection, invalidate_all_connections

    size_kb = os.path.getsize(src_path) / 1024
    logging.warning(
        "Database restore initiated: source=%s (%.1f KB) -> dest=%s",
        src_path, size_kb, _db_path(),
    )

    # Release our own pooled handle before overwriting the file.
    close_thread_connection()

    src = sqlite3.connect(src_path)
    try:
        tables = {r[0] for r in src.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()}
        missing = _REQUIRED_TABLES - tables
        if missing:
            raise RuntimeError(
                f"Backup file failed re-validation (missing tables: {', '.join(sorted(missing))})"
            )
        wrong = wrong_store_message(src_path)
        if wrong:
            raise RuntimeError(wrong)
        dest = sqlite3.connect(_db_path())
        try:
            src.backup(dest)
        finally:
            dest.close()
    finally:
        src.close()

    # Invalidate every thread's cached connection so the next get_connection()
    # call opens a fresh handle to the restored database.
    invalidate_all_connections()

    logging.warning("Database restore complete: %s", src_path)

    # Bring a potentially older backup up to the current schema.
    from database.migrations import apply_migrations
    apply_migrations()
