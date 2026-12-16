"""
Keep BackOfficePro's Windows scheduled tasks pointing at this copy of the app.

A scheduled task stores the full path to BackOfficePro.exe. Each release is
unzipped by hand, often into a new folder, which would leave the tasks running
the old version or nothing at all. So the app re-points its own tasks when it
opens. Only the program path is changed: the schedule is left as it is.
"""
import logging
import os
import subprocess
import sys
import tempfile
import threading

# Task name -> the argument that marks it as one of ours.
MANAGED = {
    "BackOfficePro Daily Report": "--daily-report",
    "BackOfficePro API": "--api-server-mode",
}

# Values arrive as environment variables, so no path is ever parsed as script.
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$task = Get-ScheduledTask -TaskName $env:BOP_TASK -ErrorAction SilentlyContinue
if (-not $task) { 'absent'; exit 0 }
$actions = @($task.Actions)
$action = $actions[0]
if ($actions.Count -ne 1 -or "$($action.Arguments)" -notmatch [regex]::Escape($env:BOP_FLAG)) {
    'foreign'; exit 0
}
if ("$($action.Execute)".Trim('"') -ieq $env:BOP_EXE) { 'current'; exit 0 }
$new = New-ScheduledTaskAction -Execute $env:BOP_EXE -Argument $action.Arguments `
    -WorkingDirectory (Split-Path $env:BOP_EXE)
Set-ScheduledTask -TaskName $env:BOP_TASK -Action $new | Out-Null
'updated'
"""


def repoint_task(name: str, flag: str, exe: str) -> str:
    """Point one task at exe. Returns absent, foreign, current, updated or failed."""
    env = {**os.environ, "BOP_TASK": name, "BOP_FLAG": flag, "BOP_EXE": exe}
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _SCRIPT],
            env=env, capture_output=True, text=True, timeout=60,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        logging.exception("Could not check scheduled task %r", name)
        return "failed"
    outcome = (result.stdout or "").strip()
    if result.returncode != 0 or outcome not in ("absent", "foreign", "current", "updated"):
        logging.warning("Could not re-point scheduled task %r: %s",
                        name, (result.stderr or outcome).strip())
        return "failed"
    return outcome


def _parse(version: str) -> tuple:
    try:
        return tuple(int(part) for part in version.strip().split("."))
    except ValueError:
        return ()


def _is_temporary(exe: str) -> bool:
    temp = os.path.normcase(os.path.abspath(tempfile.gettempdir()))
    return os.path.normcase(os.path.abspath(exe)).startswith(temp + os.sep)


def repoint_all(exe: str, version: str, marker: str) -> dict:
    """
    Point every managed task at exe. marker is a file holding the newest version
    that has done this, so opening an old copy of the app doesn't drag the tasks
    back to it. A copy running from the temp folder (opened from inside the zip)
    is never used.
    """
    if _is_temporary(exe):
        return {}
    try:
        with open(marker, encoding="utf-8") as f:
            newest = _parse(f.read())
    except OSError:
        newest = ()
    if newest > _parse(version):
        logging.info("Scheduled tasks left alone: a newer BackOfficePro has been run here")
        return {}

    results = {name: repoint_task(name, flag, exe) for name, flag in MANAGED.items()}
    for name, outcome in results.items():
        if outcome == "updated":
            logging.info("Scheduled task %r now runs %s", name, exe)
    try:
        with open(marker, "w", encoding="utf-8") as f:
            f.write(version)
    except OSError:
        logging.exception("Could not write %s", marker)
    return results


def start() -> None:
    """Re-point in the background. Does nothing except in the installed Windows app."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    from config.settings import APP_VERSION, DATA_DIR
    threading.Thread(
        target=repoint_all,
        args=(sys.executable, APP_VERSION, os.path.join(DATA_DIR, "scheduled_tasks_version.txt")),
        daemon=True, name="scheduled-tasks").start()
