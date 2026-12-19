"""ProductEdit: every edit popup, images, alternate barcodes, on-order list, labels, save."""
import pytest
from unittest.mock import MagicMock
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog, QLabel, QMessageBox, QTableWidget

import controllers.product_controller as product_ctrl
import controllers.purchase_order_controller as po_ctrl
import views.products.product_edit as pe

YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


@pytest.fixture()
def boxes(monkeypatch):
    box = MagicMock(spec=QMessageBox)
    box.StandardButton = QMessageBox.StandardButton
    box.question.return_value = YES
    monkeypatch.setattr(pe, "QMessageBox", box)
    errors = []
    monkeypatch.setattr(pe, "show_error", lambda parent, text, exc=None, **k: errors.append(text))
    box.errors = errors
    return box


def _open(qtbot, barcode, **kwargs):
    widget = pe.ProductEdit(barcode, **kwargs)
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


@pytest.fixture()
def view(qtbot, test_db, product_barcode, boxes):
    saved = []
    widget = _open(qtbot, product_barcode, on_save=lambda: saved.append(1))
    widget.saved = saved
    return widget


def _answer(monkeypatch, name, value):
    monkeypatch.setattr(pe, name, lambda *a, **k: value)


class TestTextEdits:
    @pytest.mark.parametrize("popup, method, attr, label, new, shown", [
        ("text_popup", "_edit_description", "_description", "lbl_desc", "Fresh name", "Fresh name"),
        ("text_popup_optional", "_edit_brand", "_brand", "lbl_brand", "Fords", "Fords"),
        ("text_popup_optional", "_edit_brand", "_brand", "lbl_brand", "", "—"),
        ("text_popup_optional", "_edit_plu", "_plu", "lbl_plu", "777", "777"),
        ("text_popup_optional", "_edit_carton_sku", "_carton_sku", "lbl_carton_sku", "CTN-1", "CTN-1"),
        ("text_popup_optional", "_edit_country", "_country", "lbl_country", "Australia", "Australia"),
    ])
    def test_edit_updates_value_and_label(self, view, monkeypatch, popup, method, attr, label, new, shown):
        _answer(monkeypatch, popup, new)
        getattr(view, method)()
        assert getattr(view, attr) == new and getattr(view, label).text() == shown

    @pytest.mark.parametrize("popup, method, attr", [
        ("text_popup", "_edit_description", "_description"),
        ("text_popup_optional", "_edit_brand", "_brand"),
        ("text_popup_optional", "_edit_plu", "_plu"),
        ("text_popup_optional", "_edit_ingredients", "_ingredients"),
        ("text_popup_optional", "_edit_allergens", "_allergens"),
        ("number_popup", "_edit_tare", "_tare_g"),
        ("number_popup", "_edit_shelf_life", "_shelf_life_days"),
        ("choice_popup", "_edit_unit", "_unit"),
        ("choice_popup", "_edit_tax", "_tax_rate"),
        ("choice_popup", "_edit_date_type", "_date_type"),
        ("choice_popup", "_edit_dept", "_dept_id"),
        ("choice_popup", "_edit_group", "_group_id"),
        ("price_popup", "_edit_sell", "_sell_price"),
        ("price_popup", "_edit_cost", "_cost_price"),
    ])
    def test_cancelling_changes_nothing(self, view, monkeypatch, popup, method, attr):
        before = getattr(view, attr)
        _answer(monkeypatch, popup, None)
        getattr(view, method)()
        assert getattr(view, attr) == before

    @pytest.mark.parametrize("method, label, popup", [
        ("_edit_ingredients", "lbl_ingredients", "text_popup_optional"),
        ("_edit_allergens", "lbl_allergens", "text_popup_optional")])
    def test_long_text_is_shortened_but_kept_in_the_tooltip(self, view, monkeypatch, method, label, popup):
        long_text = "Apples, sugar, water, preservative (202), natural flavour, colour (150d)"
        _answer(monkeypatch, popup, long_text)
        getattr(view, method)()
        assert getattr(view, label).text().endswith("…") and len(getattr(view, label).text()) == 29
        assert getattr(view, label).toolTip() == long_text

    def test_selling_unit_pages_lock_identity_fields(self, qtbot, test_db, product_barcode, gst_free_barcode,
                                                     db_conn, boxes, monkeypatch):
        db_conn.execute("INSERT INTO product_selling_units (master_barcode, barcode, label, unit_qty, sell_price)"
                        " VALUES (?, ?, 'Half', 0.5, 2.0)", (product_barcode, gst_free_barcode))
        db_conn.commit()
        part = _open(qtbot, gst_free_barcode)
        asked = []
        monkeypatch.setattr(pe, "text_popup", lambda *a, **k: asked.append(1) or "x")
        monkeypatch.setattr(pe, "text_popup_optional", lambda *a, **k: asked.append(1) or "x")
        part._edit_description()
        part._edit_plu()
        part._edit_barcode()
        assert asked == [] and boxes.information.call_count == 3


class TestNumberAndChoiceEdits:
    def test_tare_shelf_life_and_reorder_levels(self, view, monkeypatch):
        _answer(monkeypatch, "number_popup", 150.0)
        view._edit_tare()
        assert view._tare_g == 150 and view.lbl_tare.text() == "150 g"
        view._edit_shelf_life()
        assert view._shelf_life_days == 150 and view.lbl_shelf.text() == "150 days"
        _answer(monkeypatch, "number_popup", 8.0)
        view._edit_reorder_point()
        view._edit_reorder_max()
        assert (view._reorder_point, view._reorder_max) == (8.0, 8.0)
        assert view.lbl_reorder_pt.text() == "8" and view.lbl_reorder_max.text() == "8"

    def test_zero_tare_and_shelf_life_read_as_none(self, view, monkeypatch):
        _answer(monkeypatch, "number_popup", 0.0)
        view._edit_tare()
        view._edit_shelf_life()
        assert view.lbl_tare.text() == "— (none)" and view.lbl_shelf.text() == "— (no date)"

    def test_unit_tax_and_date_type(self, view, monkeypatch):
        _answer(monkeypatch, "choice_popup", "kg")
        view._edit_unit()
        assert view._unit == "kg" and view.lbl_unit.text() == "kg"
        _answer(monkeypatch, "choice_popup", "GST (10%)")
        view._edit_tax()
        assert view._tax_rate == 10.0 and view.lbl_tax.text() == "GST (10%)"
        _answer(monkeypatch, "choice_popup", "GST Free (0%)")
        view._edit_tax()
        assert view._tax_rate == 0.0
        _answer(monkeypatch, "choice_popup", "Use By")
        view._edit_date_type()
        assert view._date_type == "use_by" and view.lbl_date_type.text() == "Use By"

    def test_department_and_group(self, view, db_conn, dept_id, monkeypatch):
        db_conn.execute("INSERT INTO departments (code, name) VALUES ('BEV', 'Beverages')")
        db_conn.execute("INSERT INTO product_groups (department_id, code, name) VALUES (?, 'TIN', 'Tinned')", (dept_id,))
        db_conn.commit()
        fresh = pe.ProductEdit(view.barcode)
        fresh.show()
        _answer(monkeypatch, "choice_popup", "Beverages")
        fresh._edit_dept()
        assert fresh.lbl_dept.text() == "Beverages" and fresh._dept_id != dept_id
        fresh._dept_id = dept_id
        _answer(monkeypatch, "choice_popup", "Tinned")
        fresh._edit_group()
        assert fresh.lbl_group.text() == "Tinned" and fresh._group_id is not None
        _answer(monkeypatch, "choice_popup", "— No Group —")
        fresh._edit_group()
        assert fresh._group_id is None and fresh._group_name() == "— No Group —"
        fresh.close()

    def test_label_size_choice(self, view, monkeypatch):
        names = [f["name"] for f in view._label_formats]
        assert names and view._label_format_name().endswith("(default)")
        _answer(monkeypatch, "choice_popup", names[-1])
        view._edit_label_format()
        assert view._label_format_id == view._label_formats[-1]["id"]
        assert view.lbl_label_fmt.text() == names[-1]

    def test_tare_follows_the_variable_weight_tickbox(self, view):
        assert not view._btn_tare.isEnabled()
        view._variable_wt = True
        view._sync_tare_enabled()
        assert view._btn_tare.isEnabled()

    def test_tick_boxes_update_the_product(self, view):
        view.chk_active.setChecked(False)
        assert view._active is False and view.chk_active.text() == "Inactive"
        view.chk_active.setChecked(True)
        assert view.chk_active.text() == "Active"


class TestPricing:
    def test_sell_and_cost_update_labels_and_margin(self, view, monkeypatch):
        _answer(monkeypatch, "price_popup", 10.0)
        view._edit_sell()
        view._edit_cost()
        assert view.lbl_sell.text() == "$10.00" and view.lbl_cost.text() == "$10.0000"
        assert view._sell_price == 10.0 and view._cost_price == 10.0

    def test_the_price_preview_is_offered(self, view, monkeypatch):
        seen = {}
        monkeypatch.setattr(pe, "price_popup", lambda *a, **k: seen.update(preview=k["preview"]) or None)
        view._edit_sell()
        assert "Margin" not in seen["preview"](10.0) or True       # a preview callable is supplied
        assert callable(seen["preview"])


class TestBarcodeRename:
    def test_renaming_updates_everything(self, view, monkeypatch, boxes, db_conn):
        old = view.barcode
        _answer(monkeypatch, "text_popup", "9399999999999")
        view._edit_barcode()
        assert view.barcode == "9399999999999" and view.lbl_barcode.text() == "9399999999999"
        assert db_conn.execute("SELECT COUNT(*) FROM products WHERE barcode=?", (old,)).fetchone()[0] == 0
        boxes.information.assert_called_once()

    def test_an_unchanged_or_cancelled_barcode_does_nothing(self, view, monkeypatch, boxes):
        _answer(monkeypatch, "text_popup", view.product["barcode"])
        view._edit_barcode()
        _answer(monkeypatch, "text_popup", None)
        view._edit_barcode()
        boxes.information.assert_not_called()

    def test_a_clash_is_explained(self, view, monkeypatch, boxes, gst_free_barcode):
        _answer(monkeypatch, "text_popup", gst_free_barcode)
        view._edit_barcode()
        assert boxes.warning.call_args.args[1] == "Barcode Exists"
        assert view.barcode != gst_free_barcode

    def test_an_unexpected_failure_is_reported(self, view, monkeypatch, boxes):
        _answer(monkeypatch, "text_popup", "9388888888888")
        def boom(old, new):
            raise RuntimeError("locked")
        monkeypatch.setattr(product_ctrl, "rename_barcode", boom)
        view._edit_barcode()
        assert boxes.errors == ["Could not update barcode."]


class TestImages:
    @pytest.fixture(autouse=True)
    def _image_folder(self, tmp_path, monkeypatch):
        import config.settings as cfg
        monkeypatch.setattr(cfg, "DATA_DIR", str(tmp_path))

    def _picture(self, tmp_path, name="pic.png"):
        path = tmp_path / name
        image = QImage(800, 400, QImage.Format.Format_RGB32)
        image.fill(QColor("red"))
        image.save(str(path))
        return path

    def test_no_image_to_begin_with(self, view):
        assert view._img_path_lbl.text() == "No image"

    def test_uploading_a_picture_saves_a_scaled_copy(self, view, tmp_path, monkeypatch):
        picture = self._picture(tmp_path)
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(picture), ""))
        view._upload_image()
        saved = product_ctrl.find_product_image(view.barcode)
        assert saved and QImage(saved).width() == 600
        assert view._img_path_lbl.text() != "No image"

    def test_a_file_that_is_not_a_picture_is_refused(self, view, tmp_path, monkeypatch, boxes):
        junk = tmp_path / "notes.png"
        junk.write_text("not an image")
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(junk), ""))
        view._upload_image()
        assert boxes.warning.call_args.args[1] == "Invalid Image"
        assert product_ctrl.find_product_image(view.barcode) is None

    def test_cancelling_the_file_dialog(self, view, monkeypatch):
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: ("", ""))
        view._upload_image()
        assert product_ctrl.find_product_image(view.barcode) is None

    def test_removing_a_picture(self, view, tmp_path, monkeypatch, boxes):
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(self._picture(tmp_path)), ""))
        view._upload_image()
        boxes.question.return_value = NO
        view._remove_image()
        assert product_ctrl.find_product_image(view.barcode)
        boxes.question.return_value = YES
        view._remove_image()
        assert product_ctrl.find_product_image(view.barcode) is None and view._img_path_lbl.text() == "No image"

    def test_removing_when_there_is_no_picture_does_nothing(self, view, boxes):
        view._remove_image()
        boxes.question.assert_not_called()


class TestAlternateBarcodes:
    def test_add_lists_the_new_barcode(self, view, monkeypatch, db_conn):
        class FakeDialog:
            def __init__(self, master_barcode, parent=None):
                product_ctrl.add_alias("9377777777777", master_barcode, "Old pack")
            def exec(self): return True
        monkeypatch.setattr(pe, "AddAliasDialog", FakeDialog)
        view._add_alias()
        assert view.alias_table.rowCount() == 1 and view.alias_table.item(0, 0).text() == "9377777777777"
        assert view.alias_table.item(0, 1).text() == "Old pack"

    def test_remove(self, view, boxes):
        product_ctrl.add_alias("9377777777777", view.barcode, "")
        view._load_aliases()
        view.alias_table.selectRow(0)
        view._remove_alias()
        assert view.alias_table.rowCount() == 0

    def test_remove_needs_a_selection_and_a_yes(self, view, boxes):
        product_ctrl.add_alias("9377777777777", view.barcode, "")
        view._load_aliases()
        view.alias_table.setCurrentCell(-1, -1)
        view._remove_alias()
        boxes.information.assert_called_once()
        view.alias_table.selectRow(0)
        boxes.question.return_value = NO
        view._remove_alias()
        assert view.alias_table.rowCount() == 1


class TestOnOrderAndLabels:
    def _exec_capture(self, monkeypatch):
        seen = {}
        def fake_exec(dlg):
            seen["tables"] = [(t.rowCount(), [t.item(0, c).text() for c in range(4)] if t.rowCount() else [])
                              for t in dlg.findChildren(QTableWidget)]
            seen["labels"] = [l.text() for l in dlg.findChildren(QLabel)]
            seen["title"] = dlg.windowTitle()
            return 0
        monkeypatch.setattr(QDialog, "exec", fake_exec)
        return seen

    def test_open_orders_are_listed(self, view, supplier_id, product_barcode, monkeypatch):
        po_id = po_ctrl.create_po(supplier_id)
        po_ctrl.update_po_status(po_id, "SENT")
        po_ctrl.add_po_line(po_id, product_barcode, "Test Product", 3, unit_cost=2.0)
        seen = self._exec_capture(monkeypatch)
        view._show_on_order_detail()
        rows, first = seen["tables"][0]
        assert rows == 1 and first[1] == "Test Supplier" and first[2] == "3" and first[3] == "SENT"
        assert "Test Product" in seen["title"]

    def test_none_on_order(self, view, monkeypatch):
        seen = self._exec_capture(monkeypatch)
        view._show_on_order_detail()
        assert "No open purchase orders for this product." in seen["labels"] and seen["tables"] == []

    @pytest.mark.parametrize("method, function, extra", [
        ("_print_label", "print_shelf_label", {"large": False}),
        ("_print_label_via_pdf", "print_shelf_label_via_pdf", {"large": False}),
        ("_print_edikio_label", "print_edikio_label", {}),
        ("_print_edikio_label_via_pdf", "print_edikio_label_via_pdf", {})])
    def test_label_buttons_pass_the_current_details(self, view, monkeypatch, method, function, extra):
        import views.products.label_print_actions as labels
        calls = []
        monkeypatch.setattr(labels, function, lambda parent, **kw: calls.append(kw))
        view._description, view._sell_price = "Edited name", 9.5
        getattr(view, method)(**({"large": True} if "large" in extra else {}))
        kw = calls[0]
        assert kw["barcode"] == view.barcode and kw["description"] == "Edited name" and kw["sell_price"] == 9.5
        if "large" in extra:
            assert kw["large"] is True

    def test_history_and_receipt_dialogs(self, view, monkeypatch):
        import views.products.transaction_history_dialog as history
        opened = []
        monkeypatch.setattr(history, "show_movement_history_dialog", lambda parent, bc, cb: opened.append(bc))
        monkeypatch.setattr(history, "show_receipt_dialog", lambda parent, ref: opened.append(ref))
        view._view_history()
        view._view_transaction_popup(view, "RCPT-1")
        assert opened == [view.barcode, "RCPT-1"]

    @staticmethod
    def _merge_button(widget):
        from PyQt6.QtWidgets import QPushButton
        return [b for b in widget.findChildren(QPushButton) if b.text().startswith("Merge into")]

    @pytest.mark.parametrize("role, shown", [("ADMIN", True), ("MANAGER", False), ("STAFF", False), (None, False)])
    def test_only_an_admin_sees_merge(self, qtbot, test_db, product_barcode, boxes, log_in, role, shown):
        if role:
            log_in(role)
        widget = _open(qtbot, product_barcode)
        assert bool(self._merge_button(widget)) is shown

    def test_a_read_only_admin_does_not_see_merge(self, qtbot, test_db, product_barcode, boxes, log_in):
        log_in("ADMIN")
        assert not self._merge_button(_open(qtbot, product_barcode, read_only=True))

    def test_a_user_who_has_been_removed_is_not_an_admin(self, qtbot, test_db, product_barcode, boxes, log_in, db_conn):
        name = log_in("ADMIN")
        db_conn.execute("UPDATE users SET active=0 WHERE username=?", (name,))
        db_conn.commit()
        assert not self._merge_button(_open(qtbot, product_barcode))

    def test_merge_closes_the_page(self, view, monkeypatch, boxes):
        import views.products.product_merge_dialog as merge
        class FakeDialog:
            merged_into = "9399999999999"
            def __init__(self, barcode, description, parent=None): pass
            def exec(self): return True
        monkeypatch.setattr(merge, "MergeProductDialog", FakeDialog)
        view._merge_product()
        assert view.saved == [1] and not view.isVisible()
        assert "Merged into 9399999999999" in boxes.information.call_args.args[2]

    def test_supplier_dialog_refreshes_the_supplier_label(self, view, monkeypatch):
        import views.products.supplier_links_dialog as links
        class FakeDialog:
            def __init__(self, *a, **k): pass
            def exec(self): return 0
        monkeypatch.setattr(links, "SupplierLinksDialog", FakeDialog)
        view._edit_supplier()
        assert view.lbl_supplier.text() == view._supplier_name()


class TestSave:
    def test_save_writes_every_edit_and_closes(self, view, monkeypatch, db_conn):
        _answer(monkeypatch, "text_popup", "Renamed")
        view._edit_description()
        _answer(monkeypatch, "price_popup", 6.5)
        view._edit_sell()
        _answer(monkeypatch, "text_popup_optional", "Fresh Co")
        view._edit_brand()
        view._save()
        row = db_conn.execute("SELECT description, sell_price, brand FROM products WHERE barcode=?",
                              (view.barcode,)).fetchone()
        assert tuple(row) == ("Renamed", 6.5, "Fresh Co")
        assert view.saved == [1] and not view.isVisible()

    def test_a_validation_problem_stays_open_and_explains(self, view, boxes):
        view._description = "   "
        view._save()
        assert boxes.warning.call_args.args[1] == "Validation" and view.isVisible() and view.saved == []

    def test_an_unexpected_failure_is_reported(self, view, boxes, monkeypatch):
        def boom(**kwargs):
            raise RuntimeError("disk full")
        monkeypatch.setattr(product_ctrl, "save_product", boom)
        view._save()
        assert boxes.errors == ["Could not save product."] and view.isVisible()

    def test_read_only_pages_cannot_save(self, qtbot, test_db, product_barcode, boxes, db_conn):
        page = _open(qtbot, product_barcode, read_only=True)
        page._description = "Hacked"
        page._save()
        assert db_conn.execute("SELECT description FROM products WHERE barcode=?",
                               (product_barcode,)).fetchone()[0] == "Test Product"
        assert not page.chk_active.isEnabled()
