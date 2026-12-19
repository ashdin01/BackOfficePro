"""
Find, download and install a newer BackOfficePro, and go back if it goes wrong.

Releases come from GitHub. The Windows installer (BackOfficePro-Setup-x.y.z.exe)
and a file holding its SHA-256 are attached to each one. An installer is only
run if its hash matches, so a damaged or swapped download is never started.

Nothing here runs by itself: the person has to click Update.

Before installing, every store's database is backed up and its schema version
noted. "Go back" reinstalls the previous version. If the new version has since
changed a database (schema version went up), that database is first put back
from the backup, because an older program must never open a newer database.
"""
import hashlib
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime

import requests

REPO = "ashdin01/BackOfficePro"
RELEASES_URL = f"https://api.github.com/repos/{REPO}/releases"
_INSTALLER_RE = re.compile(r"^BackOfficePro-Setup-(\d+(?:\.\d+)*)\.exe$")
_TIMEOUT = 20


class UpdateError(RuntimeError):
    """Something stopped the update; the message is fit to show the user."""


@dataclass
class Release:
    version: str
    notes: str
    published: str
    installer_url: str
    installer_name: str
    sha_url: str
    size: int


def parse_version(text) -> tuple:
    try:
        return tuple(int(p) for p in str(text).strip().lstrip("vV").split("."))
    except ValueError:
        return ()


def _headers(current_version) -> dict:
    # Generic on purpose: nothing about the shop is sent.
    return {"Accept": "application/vnd.github+json",
            "User-Agent": f"BackOfficePro-Updater/{current_version}"}


def fetch_releases(current_version="") -> list[Release]:
    """Published releases that carry an installer, newest first."""
    try:
        resp = requests.get(RELEASES_URL, headers=_headers(current_version),
                            params={"per_page": 30}, timeout=_TIMEOUT)
    except requests.RequestException as e:
        raise UpdateError(f"Could not reach GitHub to check for updates: {e}") from e
    if resp.status_code != 200:
        raise UpdateError(f"GitHub did not answer the update check (HTTP {resp.status_code}).")
    found = []
    for item in resp.json():
        if item.get("draft") or item.get("prerelease"):
            continue
        assets = {a["name"]: a for a in item.get("assets", [])}
        for name, asset in assets.items():
            m = _INSTALLER_RE.match(name)
            sha = assets.get(name + ".sha256")
            if m and sha:
                found.append(Release(
                    version=m.group(1), notes=(item.get("body") or "").strip(),
                    published=(item.get("published_at") or "")[:10],
                    installer_url=asset["browser_download_url"], installer_name=name,
                    sha_url=sha["browser_download_url"], size=int(asset.get("size") or 0)))
    return sorted(found, key=lambda r: parse_version(r.version), reverse=True)


def check_for_update(current_version) -> Release | None:
    """The newest release if it is newer than current_version, else None."""
    releases = fetch_releases(current_version)
    if releases and parse_version(releases[0].version) > parse_version(current_version):
        return releases[0]
    return None


def find_release(version, current_version="") -> Release:
    for r in fetch_releases(current_version):
        if parse_version(r.version) == parse_version(version):
            return r
    raise UpdateError(f"BackOfficePro {version} is no longer available to download.")


# ── Download ──────────────────────────────────────────────────────────────────

def updates_dir() -> str:
    import config.settings as cfg
    path = os.path.join(cfg.DATA_DIR, "updates")
    os.makedirs(path, exist_ok=True)
    return path


def download_installer(release: Release, progress=None) -> str:
    """Download release's installer and check its hash. Returns the file path.
    progress(done_bytes, total_bytes) is called as it goes."""
    folder = updates_dir()
    for old in os.listdir(folder):               # only ever keep the one in use
        try:
            os.remove(os.path.join(folder, old))
        except OSError:
            pass
    try:
        sha = requests.get(release.sha_url, timeout=_TIMEOUT)
        sha.raise_for_status()
        expected = (sha.text.split() or [""])[0].lower()
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise UpdateError("The update's checksum file is not readable.")
        dest = os.path.join(folder, release.installer_name)
        digest = hashlib.sha256()
        done = 0
        with requests.get(release.installer_url, stream=True, timeout=_TIMEOUT) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("Content-Length") or release.size or 0)
            with open(dest, "wb") as f:
                for chunk in resp.iter_content(1 << 20):
                    f.write(chunk)
                    digest.update(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
    except requests.RequestException as e:
        raise UpdateError(f"The download failed: {e}") from e
    if digest.hexdigest() != expected:
        os.remove(dest)
        raise UpdateError("The download is damaged (its checksum does not match), "
                          "so it was not installed. Nothing has changed.")
    return dest


# ── Before installing ─────────────────────────────────────────────────────────

def _state_path() -> str:
    import config.settings as cfg
    return os.path.join(cfg.DATA_DIR, "last_update.json")


def _schema_version(db_path) -> int | None:
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            row = conn.execute("SELECT version FROM db_meta").fetchone()
        finally:
            conn.close()
        return int(row[0]) if row else None
    except sqlite3.Error:
        return None


def prepare_update(current_version) -> dict:
    """Back up every store's database and remember where things stood, so the
    update can be undone. Raises UpdateError if any backup cannot be made."""
    import config.settings as cfg
    import controllers.backup_controller as bc
    stores = []
    for store in cfg.STORES:
        db_path = os.path.join(cfg.DATA_DIR, store["db"])
        if not os.path.exists(db_path):
            continue
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = os.path.join(bc.get_backup_dir(db_path),
                            f"supermarket_PRE_UPDATE_v{current_version}_{ts}.db")
        ok, msg = bc.do_backup(dest, src_path=db_path)
        if not ok:
            raise UpdateError(f"Could not back up {store['name']} before updating, "
                              f"so nothing was changed.\n\n{msg}")
        stores.append({"name": store["name"], "db": store["db"], "backup": dest,
                       "schema": _schema_version(db_path)})
    for s in stores:
        bc.prune_safety_backups(os.path.dirname(s["backup"]))
    state = {"previous_version": current_version,
             "updated_at": datetime.now().isoformat(timespec="seconds"),
             "stores": stores}
    with open(_state_path(), "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    return state


def load_state() -> dict | None:
    try:
        with open(_state_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


# ── Launching the installer ───────────────────────────────────────────────────

def can_self_update() -> bool:
    """Only the Windows app can replace itself."""
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def default_install_exe() -> str:
    return os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs",
                        "BackOfficePro", "BackOfficePro.exe")


def _cmd_quote(path) -> str:
    return '"' + str(path).replace("%", "%%") + '"'


def build_update_script(installer, log, old_exe, new_exe) -> str:
    """A batch file that runs the installer silently, then reopens the app
    whether or not the install worked, so the person is never left with nothing."""
    return "\r\n".join([
        "@echo off",
        # "start /wait": a batch file does not wait for a program with a window.
        f'start "" /wait {_cmd_quote(installer)} /VERYSILENT /SUPPRESSMSGBOXES /NORESTART '
        f'/CLOSEAPPLICATIONS /FORCECLOSEAPPLICATIONS "/LOG={log}"',
        f"if exist {_cmd_quote(new_exe)} (",
        f'  start "" {_cmd_quote(new_exe)}',
        ") else (",
        f'  start "" {_cmd_quote(old_exe)}',
        ")",
        "",
    ])


def launch_installer(installer, old_exe=None, new_exe=None) -> str:
    """Start the installer detached from this process. The caller must then
    quit the app so the installer can replace its files. Returns the script path."""
    folder = os.path.dirname(installer)
    script = os.path.join(folder, "run_update.cmd")
    with open(script, "w", encoding="utf-8", newline="") as f:
        f.write(build_update_script(installer, os.path.join(folder, "install.log"),
                                    old_exe or sys.executable, new_exe or default_install_exe()))
    flags = (getattr(subprocess, "DETACHED_PROCESS", 0)
             | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
             | getattr(subprocess, "CREATE_NO_WINDOW", 0))
    subprocess.Popen(["cmd.exe", "/c", script], creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
    return script


# ── Going back ────────────────────────────────────────────────────────────────

@dataclass
class RollbackPlan:
    previous_version: str
    updated_at: str
    restores: list          # [{"name", "db", "backup"}] databases that must be put back
    problem: str = ""       # set when going back is not safe


def rollback_plan() -> RollbackPlan | None:
    """What going back would do, or None if there is nothing to go back to."""
    import config.settings as cfg
    state = load_state()
    if not state or not state.get("previous_version"):
        return None
    plan = RollbackPlan(state["previous_version"], state.get("updated_at", ""), [])
    for s in state.get("stores", []):
        live = _schema_version(os.path.join(cfg.DATA_DIR, s["db"]))
        before = s.get("schema")
        if live is None or before is None or live <= before:
            continue          # the update did not change this database
        if not os.path.exists(s["backup"]):
            plan.problem = (f"{s['name']}'s database was changed by the update and the "
                            f"backup taken before it is missing:\n{s['backup']}")
        plan.restores.append({"name": s["name"], "db": s["db"], "backup": s["backup"]})
    return plan


def restore_databases(plan: RollbackPlan) -> None:
    """Put back each database the update changed. The newer one is kept first,
    so even this can be undone. Plain copy: no migrations are run on the result."""
    import config.settings as cfg
    import controllers.backup_controller as bc
    from database.connection import close_thread_connection, invalidate_all_connections
    close_thread_connection()
    for r in plan.restores:
        live = os.path.join(cfg.DATA_DIR, r["db"])
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        keep = os.path.join(bc.get_backup_dir(live), f"supermarket_PRE_ROLLBACK_{ts}.db")
        ok, msg = bc.do_backup(keep, src_path=live)
        if not ok:
            raise UpdateError(f"Could not keep a copy of {r['name']}'s current data, "
                              f"so nothing was changed.\n\n{msg}")
        src = sqlite3.connect(r["backup"])
        dest = sqlite3.connect(live)
        try:
            src.backup(dest)
        finally:
            dest.close()
            src.close()
    invalidate_all_connections()
    for r in plan.restores:
        bc.prune_safety_backups(bc.get_backup_dir(os.path.join(cfg.DATA_DIR, r["db"])))


def clear_state() -> None:
    try:
        os.remove(_state_path())
    except OSError:
        pass
