"""
Shared pytest fixtures for BackOfficePro test suite.

Every test that touches the database receives a fresh, isolated SQLite DB
(via the test_db fixture).  The real DATABASE_PATH is patched so no test
ever reads or writes the production database.
"""
import os
import sqlite3
import sys
import pytest
from database.schema import SCHEMA

# Run Qt offscreen, as CI does: on a real desktop the window manager can withhold
# keyboard focus and fail tests. Set QT_QPA_PLATFORM to watch the windows.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item):
    """Stop any timer a test left running.

    Views poll on QTimers. One that survives its test fires during a later test,
    against a database that no longer exists, and can abort the whole run.
    """
    try:
        return (yield)
    finally:
        # Only tests that use Qt can leave one, and looking is not free.
        widgets_mod = sys.modules.get("PyQt6.QtWidgets") if "qtbot" in item.fixturenames else None
        app = widgets_mod.QApplication.instance() if widgets_mod else None
        if isinstance(app, widgets_mod.QApplication if widgets_mod else ()):
            from PyQt6.QtCore import QTimer
            for widget in app.topLevelWidgets():
                for timer in widget.findChildren(QTimer):
                    timer.stop()
        # The shop-music engine is one object for the whole process, owned by no
        # window, so the loop above never finds its timer. Left running it polls
        # settings every 30 s, whichever test (and database) happens to be current.
        music = sys.modules.get("views.widgets.music_player")
        engine = getattr(music, "_engine", None)
        if engine is not None:
            engine._timer.stop()


def _multimedia_loads() -> bool:
    try:
        import PyQt6.QtMultimedia  # noqa: F401
        return True
    except ImportError:
        return False


def pytest_collection_modifyitems(config, items):
    """Skip tests marked `audio` where QtMultimedia cannot load (a bare CI runner)."""
    if _multimedia_loads():
        return
    skip = pytest.mark.skip(reason="QtMultimedia cannot load here (audio libraries missing)")
    for item in items:
        if "audio" in item.keywords:
            item.add_marker(skip)


# ── Core DB fixture ───────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _isolated_backup_dir(tmp_path_factory, monkeypatch):
    """Safety/pre-migration/auto backups must never land in the real ~/BackOfficeBackups."""
    import controllers.backup_controller as backup_ctrl
    monkeypatch.setattr(backup_ctrl, "_BACKUP_DIR", str(tmp_path_factory.mktemp("backups")))
    # Likewise a USB backup test must not copy this PC's real product images.
    images = str(tmp_path_factory.mktemp("no_images") / "images")
    monkeypatch.setattr(backup_ctrl, "_images_dir", lambda: images)


@pytest.fixture()
def log_in(test_db):
    """log_in("MANAGER") makes that role the logged-in user, as the login screen does."""
    from database.audit_context import set_context
    names = iter(f"tester{n}" for n in range(1000))

    def _log_in(role):
        conn = sqlite3.connect(test_db)
        name = next(names)
        conn.execute("INSERT INTO users (username, full_name, role) VALUES (?, ?, ?)",
                     (name, name, role))
        conn.commit()
        conn.close()
        set_context(name, 'UI')
        return name

    yield _log_in
    set_context('', '')


@pytest.fixture()
def test_db(tmp_path, monkeypatch):
    """Create a temp database with the full schema and patch get_connection to use it."""
    db_path = str(tmp_path / "test.db")

    import database.connection as conn_module
    monkeypatch.setattr(conn_module, "DATABASE_PATH", db_path)

    # Apply schema (creates tables + inserts default departments, settings, admin user)
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)
    conn.close()

    yield db_path


@pytest.fixture()
def db_conn(test_db):
    """Live connection to the test database, closed after each test."""
    from database.connection import get_connection
    conn = get_connection()
    yield conn
    conn.close()


# ── Entity fixtures ───────────────────────────────────────────────────────────

@pytest.fixture()
def dept_id(db_conn):
    """Return the id of the default GROC department."""
    row = db_conn.execute("SELECT id FROM departments WHERE code='GROC'").fetchone()
    return row["id"]


@pytest.fixture()
def supplier_id(db_conn):
    """Insert and return the id of a minimal test supplier."""
    db_conn.execute(
        "INSERT INTO suppliers (code, name) VALUES ('TST', 'Test Supplier')"
    )
    db_conn.commit()
    row = db_conn.execute("SELECT id FROM suppliers WHERE code='TST'").fetchone()
    return row["id"]


@pytest.fixture()
def product_barcode(db_conn, dept_id, supplier_id):
    """Insert a standard taxable product and return its barcode."""
    bc = "9300000000001"
    db_conn.execute("""
        INSERT INTO products
            (barcode, description, department_id, supplier_id,
             sell_price, cost_price, tax_rate, pack_qty, pack_unit, active, unit)
        VALUES (?, 'Test Product', ?, ?, 3.50, 2.00, 10.0, 1, 'EA', 1, 'EA')
    """, (bc, dept_id, supplier_id))
    db_conn.commit()
    return bc


@pytest.fixture()
def customer_id(db_conn):
    """Insert and return the id of a minimal test customer."""
    db_conn.execute("""
        INSERT INTO customers (code, name, payment_terms_days)
        VALUES ('CUST001', 'Test Customer', 37)
    """)
    db_conn.commit()
    return db_conn.execute(
        "SELECT id FROM customers WHERE code='CUST001'"
    ).fetchone()["id"]


@pytest.fixture()
def gst_free_barcode(db_conn, dept_id, supplier_id):
    """Insert a GST-free product and return its barcode."""
    bc = "9300000000002"
    db_conn.execute("""
        INSERT INTO products
            (barcode, description, department_id, supplier_id,
             sell_price, cost_price, tax_rate, pack_qty, pack_unit, active, unit)
        VALUES (?, 'GST Free Product', ?, ?, 2.00, 1.50, 0.0, 1, 'EA', 1, 'EA')
    """, (bc, dept_id, supplier_id))
    db_conn.commit()
    return bc
