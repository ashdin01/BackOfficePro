"""Order Prep (mobile market ordering): item list and draft PO creation."""
import pytest

import controllers.purchase_order_controller as po_ctrl
import models.po_lines as lines_model


@pytest.fixture()
def prep_item(db_conn, product_barcode, supplier_id):
    db_conn.execute("UPDATE products SET order_prep_include=1, reorder_point=2, reorder_max=10"
                    " WHERE barcode=?", (product_barcode,))
    db_conn.execute("INSERT INTO product_suppliers (barcode, supplier_id, is_default, pack_qty, pack_unit)"
                    " VALUES (?, ?, 1, 12, 'EA')", (product_barcode, supplier_id))
    db_conn.commit()
    return product_barcode


class TestOrderPrepItems:
    def test_no_items_for_a_supplier_with_none_opted_in(self, test_db, supplier_id):
        assert po_ctrl.get_order_prep_items(supplier_id) == []

    def test_item_with_no_order_history(self, prep_item, supplier_id):
        [item] = po_ctrl.get_order_prep_items(supplier_id)
        assert item["barcode"] == prep_item and item["pack_qty"] == 12
        assert item["last_ordered_qty"] is None and item["last_ordered_date"] is None

    def test_last_ordered_quantity_is_shown(self, prep_item, supplier_id):
        po_id = po_ctrl.create_po(supplier_id)
        lines_model.add(po_id, prep_item, "Test Product", 3, 2.0, "", 12)
        [item] = po_ctrl.get_order_prep_items(supplier_id)
        assert item["last_ordered_qty"] == 3 and item["last_ordered_date"]


class TestOrderPrepDraft:
    def test_creates_a_draft_with_the_suppliers_pack_size(self, prep_item, supplier_id):
        made = po_ctrl.create_order_prep_draft(
            supplier_id, [{"barcode": prep_item, "cartons": 2.5}], notes="Friday market")
        assert made["line_count"] == 1
        po = po_ctrl.get_po_by_id(made["po_id"])
        assert (po["status"], po["notes"], po["created_by"]) == ("DRAFT", "Friday market", "Android")
        [line] = lines_model.get_by_po(made["po_id"])
        assert (line["ordered_qty"], line["pack_qty"], line["unit_cost"]) == (2.5, 12, 2.0)

    def test_falls_back_to_the_products_pack_size(self, db_conn, product_barcode, supplier_id):
        db_conn.execute("UPDATE products SET pack_qty=6 WHERE barcode=?", (product_barcode,))
        db_conn.commit()
        made = po_ctrl.create_order_prep_draft(supplier_id, [{"barcode": product_barcode, "cartons": 1}])
        assert lines_model.get_by_po(made["po_id"])[0]["pack_qty"] == 6

    def test_zero_quantity_lines_are_skipped(self, prep_item, gst_free_barcode, supplier_id):
        made = po_ctrl.create_order_prep_draft(supplier_id, [
            {"barcode": prep_item, "cartons": 1}, {"barcode": gst_free_barcode, "cartons": 0}])
        assert made["line_count"] == 1

    @pytest.mark.parametrize("lines, message", [
        ([], "No lines to order"),
        ([{"barcode": "9300000000001", "cartons": 0}], "No lines with quantity > 0"),
        ([{"barcode": "0000000000000", "cartons": 1}], "Unknown barcode"),
    ])
    def test_bad_requests_are_refused_without_creating_an_order(
            self, prep_item, supplier_id, db_conn, lines, message):
        before = db_conn.execute("SELECT COUNT(*) FROM purchase_orders").fetchone()[0]
        with pytest.raises(ValueError, match=message):
            po_ctrl.create_order_prep_draft(supplier_id, lines)
        assert db_conn.execute("SELECT COUNT(*) FROM purchase_orders").fetchone()[0] == before
