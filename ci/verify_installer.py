"""Run on the Windows build machine: really install, upgrade, reopen and uninstall.
Fails the release if the installer or the update hand-over does not work."""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils import updater

installer = os.path.abspath(sys.argv[1])
local = os.environ["LOCALAPPDATA"]
app_dir = os.path.join(local, "Programs", "BackOfficePro")
exe = os.path.join(app_dir, "BackOfficePro.exe")
uninstaller = os.path.join(app_dir, "unins000.exe")
data_dir = os.path.join(local, "BackOfficePro", "data")
sentinel = os.path.join(data_dir, "ci_sentinel.txt")
log = os.path.join(os.environ.get("RUNNER_TEMP", os.environ["TEMP"]), "install.log")


def fail(message):
    sys.exit(f"FAILED: {message}")


def check(label, ok):
    print(f"{'ok  ' if ok else 'FAIL'} {label}")
    if not ok:
        fail(label)


def silent_install():
    r = subprocess.run([installer, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                        "/CLOSEAPPLICATIONS", "/FORCECLOSEAPPLICATIONS", f"/LOG={log}"])
    check(f"installer exited cleanly (code {r.returncode})", r.returncode == 0)


def running():
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq BackOfficePro.exe"],
                         capture_output=True, text=True).stdout
    return "BackOfficePro.exe" in out


def stop_app():
    subprocess.run(["taskkill", "/F", "/T", "/IM", "BackOfficePro.exe"], capture_output=True)
    time.sleep(3)


os.makedirs(data_dir, exist_ok=True)
with open(sentinel, "w") as f:
    f.write("customer data stand-in")

print("== fresh install")
silent_install()
check("program installed", os.path.isfile(exe))
check("uninstaller installed", os.path.isfile(uninstaller))
check("no data folder inside the program folder", not os.path.exists(os.path.join(app_dir, "data")))

print("== install over the top (an upgrade)")
stale = os.path.join(app_dir, "_internal", "left_over_from_old_version.txt")
with open(stale, "w") as f:
    f.write("x")
silent_install()
check("program still installed", os.path.isfile(exe))
check("stale file from an older version removed", not os.path.exists(stale))
check("data untouched by the upgrade", os.path.isfile(sentinel))

print("== the in-app update hand-over (installer, then reopen the app)")
script = os.path.join(os.path.dirname(installer), "run_update_ci.cmd")
with open(script, "w", newline="") as f:
    f.write(updater.build_update_script(installer, log, r"C:\does\not\exist.exe", exe))
subprocess.run(["cmd.exe", "/c", script], check=True, timeout=300)
time.sleep(15)
check("app was reopened and is still running 15 seconds later", running())
stop_app()
check("data untouched by the update", os.path.isfile(sentinel))

print("== uninstall")
r = subprocess.run([uninstaller, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"])
check(f"uninstaller exited cleanly (code {r.returncode})", r.returncode == 0)
time.sleep(5)
check("program removed", not os.path.exists(exe))
check("data kept after uninstall", os.path.isfile(sentinel))
print("Installer works on Windows")
