# -*- mode: python ; coding: utf-8 -*-

import os

# Every module in these packages is bundled automatically. The hubs load their
# screens via importlib.import_module (invisible to PyInstaller's static
# analysis), so a new report/settings screen needs no spec edit.
#
# The list is built by scanning the source tree rather than with
# PyInstaller's collect_submodules(): that helper imports the package at
# spec-evaluation time and, if the import fails (cwd/sys.path differences on
# the CI runner), only prints a warning and returns [] -- silently dropping
# every dynamically-loaded screen (Settings > Music / Labels crashed in the
# Windows build this way). A filesystem scan cannot fail silently.
_DYNAMIC_PACKAGES = ['views.reports', 'views.settings']


def _scan_package(pkg):
    root = os.path.join(SPECPATH, *pkg.split('.'))
    mods = [pkg]
    for name in sorted(os.listdir(root)):
        base, ext = os.path.splitext(name)
        if ext == '.py' and base != '__init__':
            mods.append(pkg + '.' + base)
    if len(mods) < 2:
        raise SystemExit('spec: no modules found in ' + root)
    return mods


_auto_hidden = [m for pkg in _DYNAMIC_PACKAGES for m in _scan_package(pkg)]

a = Analysis(
    ['main.py'],
    pathex=['.'],
    binaries=[],
    datas=[
        ('assets',     'assets'),
        ('version.py', '.'),
        ('scripts',    'scripts'),
    ],
    hiddenimports=_auto_hidden + [
        # Flask API server — loaded in a daemon thread, not directly imported
        'api_server',
        'flask',
        'werkzeug',
        'werkzeug.serving',
        # Image handling
        'PIL',
        'PIL.Image',
        'PIL.ImageOps',
        # Reporting
        'reportlab',
        'reportlab.lib',
        'reportlab.lib.pagesizes',
        'reportlab.lib.units',
        'reportlab.lib.colors',
        'reportlab.lib.styles',
        'reportlab.lib.enums',
        'reportlab.platypus',
        'reportlab.pdfgen',
        # Barcode widgets (used by utils/label_pdf.py for product labels).
        # reportlab.graphics.barcode.widgets builds its submodule imports as
        # a string and exec()'s it (see _BCW in that file), so PyInstaller's
        # static analysis can't see them — every barcode symbology it can
        # produce must be hidden-imported explicitly or the exe crashes with
        # ModuleNotFoundError the first time a label is printed.
        'reportlab.graphics',
        'reportlab.graphics.shapes',
        'reportlab.graphics.barcode',
        'reportlab.graphics.barcode.widgets',
        'reportlab.graphics.barcode.common',
        'reportlab.graphics.barcode.code128',
        'reportlab.graphics.barcode.code93',
        'reportlab.graphics.barcode.code39',
        'reportlab.graphics.barcode.usps',
        'reportlab.graphics.barcode.usps4s',
        'reportlab.graphics.barcode.ecc200datamatrix',
        # Microsoft auth (PO and report emails)
        'msal',
        'msal.application',
        'requests',
        # OS keystore for secure credential storage
        'keyring',
        'keyring.backends',
        # Sales import — the manual "Import Sales" button and the automatic
        # ATRIA sync must both import this from the frozen archive (never
        # load the loose copy in scripts/ off disk), so bundle it explicitly.
        'scripts.import_sales',
        'scripts.fetch_atria_sales',
        'scripts.fetch_atria_hourly',
        'utils.hourly_compare_pdf',
        # Reports hub — all report screens are loaded via importlib.import_module,
        # so PyInstaller cannot detect them through static analysis.
        'controllers.report_controller',
        'views.reports.supplier_sales_report',
        'views.reports.gst_report',
        'views.reports.gp_report',
        'views.reports.stock_valuation',
        'views.reports.reorder_report',
        'views.reports.movement_history',
        'views.reports.writeoff_report',
        'views.reports.weight_variance_report',
        'views.reports.top_sellers_report',
        'views.reports.liquor_report',
        'views.products.plu_manager',
        'views.ar.aged_debtors',
        'views.purchase_orders.item_lookup_dialog',
        'views.purchase_orders.add_line_dialog',
        'views.widgets.text_popup',
        # Settings hub — all settings screens are loaded via importlib.import_module,
        # so PyInstaller cannot detect them through static analysis.
        'views.settings.settings_store',
        'views.settings.settings_users',
        'views.settings.settings_purchase_orders',
        'views.settings.settings_backup',
        'views.settings.settings_api',
        'views.settings.settings_tax',
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        # Dev / test tools — never needed at runtime
        'pytest',
        'pytest_cov',
        'coverage',
        '_pytest',
        # Unused Qt subsystems (saves ~30 MB)
        'PyQt6.QtWebEngineWidgets',
        'PyQt6.QtWebEngineCore',
        'PyQt6.Qt3DCore',
        'PyQt6.Qt3DRender',
        'PyQt6.QtBluetooth',
        'PyQt6.QtLocation',
        'PyQt6.QtNfc',
        'PyQt6.QtSensors',
        'PyQt6.QtSerialPort',
        'PyQt6.QtCharts',
        # Unused stdlib heavyweights
        'tkinter',
        '_tkinter',
        'unittest',
        'xmlrpc',
        'distutils',
        'setuptools',
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,   # binaries go in COLLECT, not the exe
    name='BackOfficePro',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,               # UPX causes antivirus false positives on Windows
    console=False,
    icon='assets/icon.ico',
)

# --onedir: instant launch, no temp-extraction on every run
#
# contents_directory='.' pins the pre-6.0 flat layout (bundled datas sit
# directly beside the exe). Without this, PyInstaller 6.0+ defaults to
# putting them under _internal/ instead, which breaks every BASE_DIR =
# dirname(sys.executable) path in this codebase (main.py, config/settings.py,
# utils/label_pdf.py, utils/receipt_pdf.py) without raising — assets/icon.ico
# and the bundled fonts just silently fail to resolve.
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name='BackOfficePro',
    contents_directory='.',
)
