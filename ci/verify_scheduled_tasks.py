"""Run on the Windows build machine: really create a scheduled task that points at an
old folder, re-point it, and check Windows agrees. Fails the release if not."""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils.scheduled_tasks import repoint_task

NAME, FLAG = "BackOfficePro CI check", "--daily-report"
OLD = r"C:\old version 2.49.0\BackOfficePro.exe"
NEW = r"C:\new version 2.49.1\BackOfficePro.exe"


def read(expression):
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"$t = Get-ScheduledTask -TaskName '{NAME}'; {expression}"],
        capture_output=True, text=True, check=True)
    return out.stdout.strip()


def check(label, actual, expected):
    print(f"{label}: {actual}")
    if actual != expected:
        sys.exit(f"FAILED: {label} was {actual!r}, expected {expected!r}")


assert repoint_task(NAME, FLAG, NEW) == "absent"
subprocess.run(["schtasks", "/Create", "/F", "/TN", NAME, "/SC", "DAILY", "/ST", "06:30",
                "/TR", f'"{OLD}" {FLAG}'], check=True)
try:
    start = read("$t.Triggers[0].StartBoundary")
    check("someone else's task", repoint_task(NAME, "--not-ours", NEW), "foreign")
    check("first open after update", repoint_task(NAME, FLAG, NEW), "updated")
    check("program", read("$t.Actions[0].Execute"), NEW)
    check("argument", read("$t.Actions[0].Arguments"), FLAG)
    check("schedule unchanged", read("$t.Triggers[0].StartBoundary"), start)
    check("second open", repoint_task(NAME, FLAG, NEW), "current")
finally:
    subprocess.run(["schtasks", "/Delete", "/F", "/TN", NAME], check=False)
print("Scheduled task re-pointing works on Windows")
