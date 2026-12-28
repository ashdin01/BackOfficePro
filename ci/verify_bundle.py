"""Fail the build if a dynamically-loaded screen or a font is missing.

Usage: python ci/verify_bundle.py dist/BackOfficePro/BackOfficePro[.exe]
Checks every views/reports/*.py and views/settings/*.py is in the PYZ, and the
fonts and icon are where config/resources.py looks for them (_internal/).
"""
import os
import sys

from PyInstaller.archive.readers import CArchiveReader

exe = sys.argv[1]
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ar = CArchiveReader(exe)
pyz_name = next(n for n in ar.toc if n.startswith("PYZ") and n.endswith(".pyz"))
bundled = set(ar.open_embedded_archive(pyz_name).toc)

missing = []
for pkg in ("reports", "settings"):
    d = os.path.join(root, "views", pkg)
    for f in sorted(os.listdir(d)):
        if f.endswith(".py") and f != "__init__.py":
            mod = f"views.{pkg}.{f[:-3]}"
            if mod not in bundled:
                missing.append(mod)

internal = os.path.join(os.path.dirname(os.path.abspath(exe)), "_internal")
for rel in ("assets/icon.ico", "assets/fonts/Sora/Sora-Regular.ttf",
            "assets/fonts/Sora/Sora-Bold.ttf"):
    if not os.path.isfile(os.path.join(internal, rel)):
        missing.append("_internal/" + rel)

if missing:
    print("MISSING FROM BUNDLE:\n  " + "\n  ".join(missing))
    sys.exit(1)
print("Bundle check OK: screens, fonts and icon present.")
