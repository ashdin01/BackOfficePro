"""Where the files shipped with the app (fonts, icon) live."""
import os
import sys


def resource_dir() -> str:
    """The folder that holds assets/.

    In a PyInstaller build this is sys._MEIPASS (the _internal folder), not the
    folder BackOfficePro.exe is in. From source it is the project root.
    """
    if getattr(sys, "frozen", False):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resource_path(*parts) -> str:
    return os.path.join(resource_dir(), *parts)
