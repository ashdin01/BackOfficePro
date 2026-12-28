import os
import sys

from config.resources import resource_path

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_from_source_finds_the_bundled_fonts():
    for name in ("Sora-Regular.ttf", "Sora-Bold.ttf"):
        assert os.path.isfile(resource_path("assets", "fonts", "Sora", name))


def test_frozen_build_uses_meipass_not_the_exe_folder(monkeypatch, tmp_path):
    internal = tmp_path / "_internal"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(internal), raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "BackOfficePro.exe"))
    assert resource_path("assets", "icon.ico") == str(internal / "assets" / "icon.ico")


def test_no_module_builds_an_asset_path_from_the_exe_folder():
    for rel in ("main.py", "utils/label_pdf.py", "utils/receipt_pdf.py"):
        with open(os.path.join(_ROOT, rel), encoding="utf-8") as f:
            source = f.read()
        assert "BASE_DIR, 'assets'" not in source, rel
