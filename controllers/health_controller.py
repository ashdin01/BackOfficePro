"""
System health: is each thing that protects or feeds the shop still working?

Every check answers one question from a timestamp the app already keeps, and
says so in plain words. A check that itself fails reports "could not check"
rather than staying quiet, because silence is what this exists to prevent.

Statuses: ok, warn (look at it soon), bad (act now), off (not in use, not a problem).
"""
import logging
import os
import shutil
import socket
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import config.settings as cfg
import controllers.backup_controller as bc
import models.settings as settings_model
from database.connection import db_conn

OK, WARN, BAD, OFF = "ok", "warn", "bad", "off"

# How stale each thing may get before it is flagged.
BACKUP_WARN, BACKUP_BAD = timedelta(hours=26), timedelta(days=3)
USB_WARN, USB_BAD = timedelta(days=3), timedelta(days=7)
OFFSITE_WARN, OFFSITE_BAD = timedelta(days=2), timedelta(days=7)
TILL_WARN = timedelta(days=3)
REPORT_WARN = timedelta(days=3)
DISK_WARN_GB, DISK_BAD_GB = 5, 1
IMPORT_AFTER_HOUR = 9          # yesterday's sales should be in by then


@dataclass
class Check:
    key: str
    name: str
    status: str
    detail: str


def _ago(then: datetime, now: datetime) -> str:
    delta = now - then
    if delta < timedelta(minutes=2):
        return "just now"
    if delta < timedelta(hours=1):
        return f"{int(delta.total_seconds() // 60)} minutes ago"
    if delta < timedelta(days=1):
        return f"{int(delta.total_seconds() // 3600)} hours ago"
    days = delta.days
    return f"{days} day{'s' if days != 1 else ''} ago"


def _by_age(key, name, last, now, warn, bad, what) -> Check:
    when = f"{what} {_ago(last, now)} ({last:%a %d %b, %H:%M})"
    age = now - last
    return Check(key, name, BAD if age > bad else WARN if age > warn else OK, when)


def _parse(text) -> datetime | None:
    try:
        return datetime.fromisoformat(text) if text else None
    except ValueError:
        return None


# ── Backups ───────────────────────────────────────────────────────────────────

def record_backup(kind: str, ok: bool, message: str = "", now=None) -> None:
    """Remember the outcome of a USB/offsite backup so it can be checked later."""
    stamp = (now or datetime.now()).isoformat(timespec="seconds")
    if ok:
        settings_model.set_setting(f"backup_{kind}_last_ok", stamp)
        settings_model.set_setting(f"backup_{kind}_last_error", "")
    else:
        settings_model.set_setting(f"backup_{kind}_last_error", f"{stamp}|{message}")


def _check_backup_here(now) -> Check:
    last = bc.get_last_backup_time()
    if last is None:
        return Check("backup", "Backup on this PC", BAD, "No backup has been made yet")
    return _by_age("backup", "Backup on this PC", last, now, BACKUP_WARN, BACKUP_BAD, "Last backup")


def _check_copy(kind, name, folder, warn, bad, now, advice) -> Check:
    key = f"backup_{kind}"
    if not folder:
        return Check(key, name, *advice)
    last = _parse(settings_model.get_setting(f"backup_{kind}_last_ok"))
    failure = settings_model.get_setting(f"backup_{kind}_last_error")
    if failure:
        when, _, why = failure.partition("|")
        failed_at = _parse(when)
        if failed_at and (last is None or failed_at > last):
            why = " ".join(why.split())[:160]
            return Check(key, name, BAD if (last is None or now - last > bad) else WARN,
                         f"The last copy failed {_ago(failed_at, now)}: {why}")
    if last is None:
        return Check(key, name, WARN, "Set up, but no successful copy yet. Use Backup Now.")
    return _by_age(key, name, last, now, warn, bad, "Last copy")


# ── Sales and tills ───────────────────────────────────────────────────────────

def _check_sales_import(now) -> Check | None:
    with db_conn() as conn:
        latest = conn.execute(
            "SELECT sale_date, status, error_message FROM atria_import_log "
            "ORDER BY sale_date DESC LIMIT 1").fetchone()
    if latest is None:
        return None                        # this store does not use ATRIA
    day = date.fromisoformat(latest["sale_date"])
    expected = now.date() - timedelta(days=1 if now.hour >= IMPORT_AFTER_HOUR else 2)
    lag = (expected - day).days
    if latest["status"] == "ERROR" and day >= expected - timedelta(days=1):
        why = " ".join((latest["error_message"] or "unknown error").split())[:160]
        return Check("sales_import", "Sales import", BAD, f"The import for {day:%a %d %b} failed: {why}")
    detail = f"Sales are in up to {day:%a %d %b}"
    if lag <= 0:
        return Check("sales_import", "Sales import", OK, detail)
    return Check("sales_import", "Sales import", WARN if lag == 1 else BAD,
                 f"{detail}, {lag} day{'s' if lag != 1 else ''} behind")


def _check_tills(now) -> Check | None:
    with db_conn() as conn:
        row = conn.execute("SELECT MAX(received_at) FROM pos_sales").fetchone()
    last = _parse(row[0]) if row and row[0] else None
    if last is None:
        return None                        # no till has ever reported
    return _by_age("tills", "Tills", last, now, TILL_WARN, timedelta(days=36500), "Last sale from a till")


def _check_api() -> Check:
    try:
        with socket.create_connection(("127.0.0.1", 5050), timeout=1):
            return Check("api", "Till and mobile connection", OK, "Running")
    except OSError:
        return Check("api", "Till and mobile connection", BAD,
                     "Not running. Tills and the mobile app cannot connect. Restart BackOfficePro.")


def _check_daily_report(now) -> Check | None:
    from controllers import daily_report_controller as dr
    if not dr.is_enabled():
        return None
    sent = settings_model.get_setting(dr.SENT_KEY)
    try:
        last = datetime.combine(date.fromisoformat(sent), datetime.min.time())
    except ValueError:
        return Check("daily_report", "Daily sales email", WARN, "Switched on but nothing sent yet")
    age = now - last
    detail = f"Last sent for {last:%a %d %b}"
    return Check("daily_report", "Daily sales email", WARN if age > REPORT_WARN else OK, detail)


def _check_disk() -> Check:
    free_gb = shutil.disk_usage(cfg.DATA_DIR).free / 1e9
    status = BAD if free_gb < DISK_BAD_GB else WARN if free_gb < DISK_WARN_GB else OK
    return Check("disk", "Disk space", status, f"{free_gb:,.0f} GB free")


# ── Running them ──────────────────────────────────────────────────────────────

def run_checks(now: datetime | None = None, include_live: bool = True) -> list[Check]:
    """All checks for the active store. include_live adds the ones that only
    mean something while the app is open (the till connection)."""
    now = now or datetime.now()
    settings = settings_model.get_all_settings()
    steps = [
        ("Backup on this PC", lambda: _check_backup_here(now)),
        ("USB backup", lambda: _check_copy(
            "local", "USB backup", settings.get("backup_local_path", "").strip(),
            USB_WARN, USB_BAD, now, (OFF, "Not set up"))),
        ("Offsite backup", lambda: _check_copy(
            "offsite", "Offsite backup (OneDrive)", settings.get("backup_offsite_path", "").strip(),
            OFFSITE_WARN, OFFSITE_BAD, now,
            (WARN, "Not set up. A fire or theft would take the computer and its backups together."))),
        ("Sales import", lambda: _check_sales_import(now)),
        ("Tills", lambda: _check_tills(now)),
        ("Daily sales email", lambda: _check_daily_report(now)),
        ("Disk space", _check_disk),
    ]
    if include_live:
        steps.append(("Till and mobile connection", _check_api))
    results = []
    for name, step in steps:
        try:
            check = step()
        except Exception as e:
            logging.exception("Health check %r failed", name)
            check = Check(name.lower().replace(" ", "_"), name, WARN, f"Could not check: {e}")
        if check is not None:
            results.append(check)
    return results


def problems(checks) -> list[Check]:
    """Worst first."""
    return sorted((c for c in checks if c.status in (WARN, BAD)), key=lambda c: c.status != BAD)


def overall(checks) -> str:
    found = problems(checks)
    return BAD if any(c.status == BAD for c in found) else WARN if found else OK
