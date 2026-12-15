"""Every screen that had no test opens with realistic data, shows it, and closes.

These catch the failures that only appear when a screen is built: a bad query, a
renamed field, a missing import. Each also checks one thing the screen should show.
"""
from datetime import date

import pytest
from PyQt6.QtWidgets import QApplication, QTableWidget

import controllers.ar_controller as ar_ctrl
import controllers.bundle_controller as bundle_ctrl
import models.bank_recon as bank_model

ADMIN = {"id": 1, "username": "admin", "role": "ADMIN", "full_name": "Admin"}


@pytest.fixture()
def world(db_conn, customer_id, product_barcode, supplier_id):
    """A shop with a customer and invoice, a bundle, and an imported bank statement."""
    invoice_id, number = ar_ctrl.create_invoice(customer_id, date.today())
    bundle_id = bundle_ctrl.create("Mixed case", "Any six", 6, 40.0)
    bundle_ctrl.add_eligible(bundle_id, product_barcode, "Test Product", 1)
    profile = bank_model.save_profile("Westpac", ",", 1, 0, "%d/%m/%Y", "single", col_date=0, col_amount=1)
    bank_model.insert_transactions(profile, "BATCH-1", [
        {"txn_date": date.today().isoformat(), "amount": 120.0, "description": "EFT Test Customer"},
        {"txn_date": date.today().isoformat(), "amount": 15.5, "description": "Bank fee"}])
    db_conn.execute("INSERT INTO products (barcode, description, department_id, reorder_point, sell_price,"
                    " cost_price, active, unit) SELECT '9300000000777', 'Low item', department_id, 5, 2, 1, 1, 'EA'"
                    " FROM products LIMIT 1")
    db_conn.commit()
    return {"customer": customer_id, "invoice": invoice_id, "number": number, "bundle": bundle_id}


def _show(qtbot, widget):
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


def _tables(widget):
    return widget.findChildren(QTableWidget)


class TestMainScreens:
    @pytest.mark.audio
    def test_main_window(self, qtbot, world):
        from views.main_window import MainWindow
        window = _show(qtbot, MainWindow(current_user=ADMIN))
        assert window.windowTitle().startswith("BackOfficePro v")

    def test_home_screen_counts(self, qtbot, world):
        from views.home_screen import HomeScreen
        home = _show(qtbot, HomeScreen())
        assert home._val_products.text() == "2" and home._val_low.text() == "1"
        assert home._store_lbl.text()

    def test_login_lists_the_users(self, qtbot, world):
        from views.login_screen import LoginScreen
        login = _show(qtbot, LoginScreen(on_login=lambda user: None))
        assert login.windowTitle() == "BackOfficePro — Login"
        assert login._users and any(u["username"] == "admin" for u in login._users)


class TestSettingsScreens:
    @pytest.mark.parametrize("module, cls", [
        ("views.settings.settings_store", "StoreDetailsScreen"),
        ("views.settings.settings_backup", "BackupScreen"),
        ("views.settings.settings_purchase_orders", "PurchaseOrdersScreen"),
    ])
    def test_opens_with_its_fields_loaded(self, qtbot, world, module, cls):
        import importlib
        screen = _show(qtbot, getattr(importlib.import_module(module), cls)())
        assert screen._fields


class TestReceivablesScreens:
    def test_invoice_list_shows_the_invoice(self, qtbot, world):
        from views.ar.invoice_list import InvoiceList
        invoices = _show(qtbot, InvoiceList())
        assert invoices.table.rowCount() == 1
        assert invoices.table.item(0, 0).text() == world["number"]
        assert invoices.table.item(0, 1).text() == "Test Customer"

    def test_invoice_search_narrows_the_list(self, qtbot, world):
        from views.ar.invoice_list import InvoiceList
        invoices = _show(qtbot, InvoiceList())
        invoices.search.setText("nobody")
        invoices._filter()
        assert invoices.table.rowCount() == 0

    def test_new_customer_form(self, qtbot, world):
        from views.ar.customer_edit import CustomerEdit
        assert _show(qtbot, CustomerEdit()).isVisible()

    def test_existing_customer_form_is_filled_in(self, qtbot, world):
        from PyQt6.QtWidgets import QLineEdit
        from views.ar.customer_edit import CustomerEdit
        form = _show(qtbot, CustomerEdit(customer_id=world["customer"]))
        assert "Test Customer" in [e.text() for e in form.findChildren(QLineEdit)]

    def test_reconcile_session_lists_bank_lines(self, qtbot, world):
        from views.ar.recon_session import ReconSession
        session = _show(qtbot, ReconSession("BATCH-1"))
        assert session.txn_table.rowCount() == 2
        assert "BATCH-1" in session.windowTitle()

    def test_bank_import_dialog(self, qtbot, world):
        from views.ar.recon_csv_mapper import ReconImportDialog
        assert _show(qtbot, ReconImportDialog()).isVisible()


class TestBundlesAndMusic:
    def test_new_bundle_form(self, qtbot, world):
        from views.bundles.bundle_edit import BundleEdit
        assert _show(qtbot, BundleEdit()).windowTitle() == "Add Bundle"

    def test_existing_bundle_lists_its_eligible_items(self, qtbot, world):
        from views.bundles.bundle_edit import BundleEdit
        form = _show(qtbot, BundleEdit(bundle_id=world["bundle"]))
        assert form.windowTitle() == "Edit Bundle"
        assert any(t.rowCount() == 1 for t in _tables(form))

    @pytest.mark.audio
    def test_music_panel(self, qtbot, world):
        from views.widgets.music_player import MusicPanel
        assert _show(qtbot, MusicPanel()).isVisible()
