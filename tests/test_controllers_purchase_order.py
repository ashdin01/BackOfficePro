"""Tests for controllers/purchase_order_controller.py — DB-backed tests."""
import pytest
from controllers.purchase_order_controller import (
    create_po,
    get_po_by_id,
    get_po_with_supplier,
    get_all_pos,
    get_po_lines,
    add_po_line,
    update_po_line,
    delete_po_line,
    add_po_note_line,
    update_po_status,
    cancel_po,
    delete_draft_po,
    get_unreceived_lines,
    get_received_line_count,
    receive_po_atomic,
    close_po,
    get_po_charges,
    get_upcoming_deliveries,
)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_po(supplier_id, **kwargs):
    return create_po(supplier_id, **kwargs)


def _add_line(po_id, barcode, desc='Widget', qty=5, cost=2.50):
    add_po_line(po_id, barcode, desc, qty, unit_cost=cost)


def _get_lines(po_id):
    return get_po_lines(po_id)


# ── Create PO ─────────────────────────────────────────────────────────────────

class TestCreatePO:
    def test_returns_positive_integer_id(self, test_db, supplier_id):
        po_id = _make_po(supplier_id)
        assert isinstance(po_id, int) and po_id > 0

    def test_creates_with_draft_status(self, test_db, supplier_id):
        po_id = _make_po(supplier_id)
        po = get_po_by_id(po_id)
        assert po['status'] == 'DRAFT'

    def test_po_number_uses_prefix(self, test_db, supplier_id):
        po_id = _make_po(supplier_id)
        po = get_po_by_id(po_id)
        assert po['po_number'].startswith('PO-')

    def test_sequential_po_numbers(self, test_db, supplier_id):
        id1 = _make_po(supplier_id)
        id2 = _make_po(supplier_id)
        po1 = get_po_by_id(id1)
        po2 = get_po_by_id(id2)
        seq1 = int(po1['po_number'].split('-')[1])
        seq2 = int(po2['po_number'].split('-')[1])
        assert seq2 == seq1 + 1

    def test_optional_fields_stored(self, test_db, supplier_id):
        po_id = _make_po(supplier_id, delivery_date='2026-06-01',
                         notes='Test notes', created_by='alice')
        po = get_po_by_id(po_id)
        assert po['delivery_date'] == '2026-06-01'
        assert po['notes'] == 'Test notes'
        assert po['created_by'] == 'alice'

    def test_po_type_stored(self, test_db, supplier_id):
        po_id = _make_po(supplier_id, po_type='CREDIT')
        po = get_po_by_id(po_id)
        assert po['po_type'] == 'CREDIT'

    def test_get_po_with_supplier_returns_supplier_name(self, test_db, supplier_id):
        po_id = _make_po(supplier_id)
        po = get_po_with_supplier(po_id)
        assert po is not None
        assert po['supplier_name'] == 'Test Supplier'

    def test_get_po_with_supplier_returns_none_for_missing(self, test_db, supplier_id):
        result = get_po_with_supplier(999999)
        assert result is None


# ── Get / List POs ────────────────────────────────────────────────────────────

class TestListPOs:
    def test_get_all_pos_returns_draft_by_default(self, test_db, supplier_id):
        _make_po(supplier_id)
        pos = get_all_pos()
        assert len(pos) >= 1
        for po in pos:
            assert po['status'] in ('DRAFT', 'SENT', 'PARTIAL')

    def test_filter_by_status(self, test_db, supplier_id):
        po_id = _make_po(supplier_id)
        update_po_status(po_id, 'SENT')
        sent = get_all_pos(status='SENT')
        assert any(p['id'] == po_id for p in sent)

    def test_archived_returns_received_cancelled(self, test_db, supplier_id):
        po_id = _make_po(supplier_id)
        cancel_po(po_id)
        archived = get_all_pos(archived=True)
        assert any(p['id'] == po_id for p in archived)

    def test_supplier_search_filters_archived_by_name(self, test_db, db_conn, supplier_id):
        other_id = db_conn.execute(
            "INSERT INTO suppliers (code, name) VALUES ('FORDS', 'Fords Dairy')"
        ).lastrowid
        db_conn.commit()
        po_id = _make_po(supplier_id)
        other_po_id = _make_po(other_id)
        cancel_po(po_id)
        cancel_po(other_po_id)

        results = get_all_pos(archived=True, supplier_search='fords')

        ids = {p['id'] for p in results}
        assert other_po_id in ids
        assert po_id not in ids

    def test_supplier_search_combines_with_status(self, test_db, db_conn, supplier_id):
        other_id = db_conn.execute(
            "INSERT INTO suppliers (code, name) VALUES ('FORDS', 'Fords Dairy')"
        ).lastrowid
        db_conn.commit()
        po_id = _make_po(supplier_id)
        other_po_id = _make_po(other_id)
        update_po_status(po_id, 'SENT')
        update_po_status(other_po_id, 'SENT')

        results = get_all_pos(status='SENT', supplier_search='fords')

        ids = {p['id'] for p in results}
        assert other_po_id in ids
        assert po_id not in ids

    def test_get_po_by_id_returns_none_for_missing(self, test_db, supplier_id):
        assert get_po_by_id(999999) is None

    def test_get_po_by_id_includes_supplier_name(self, test_db, supplier_id):
        po_id = _make_po(supplier_id)
        po = get_po_by_id(po_id)
        assert po['supplier_name'] == 'Test Supplier'


# ── Upcoming Deliveries ───────────────────────────────────────────────────────

class TestUpcomingDeliveries:
    def test_open_po_within_window_included(self, test_db, supplier_id):
        from datetime import date, timedelta
        soon = (date.today() + timedelta(days=5)).isoformat()
        po_id = _make_po(supplier_id, delivery_date=soon)
        results = get_upcoming_deliveries(days=30)
        assert any(p['id'] == po_id for p in results)

    def test_po_beyond_window_excluded(self, test_db, supplier_id):
        from datetime import date, timedelta
        far = (date.today() + timedelta(days=90)).isoformat()
        po_id = _make_po(supplier_id, delivery_date=far)
        results = get_upcoming_deliveries(days=30)
        assert not any(p['id'] == po_id for p in results)

    def test_po_with_no_delivery_date_excluded(self, test_db, supplier_id):
        po_id = _make_po(supplier_id)
        results = get_upcoming_deliveries(days=30)
        assert not any(p['id'] == po_id for p in results)

    def test_received_po_excluded_even_within_window(self, test_db, supplier_id):
        from datetime import date, timedelta
        soon = (date.today() + timedelta(days=5)).isoformat()
        po_id = _make_po(supplier_id, delivery_date=soon)
        update_po_status(po_id, 'RECEIVED')
        results = get_upcoming_deliveries(days=30)
        assert not any(p['id'] == po_id for p in results)

    def test_overdue_po_included(self, test_db, supplier_id):
        from datetime import date, timedelta
        overdue = (date.today() - timedelta(days=3)).isoformat()
        po_id = _make_po(supplier_id, delivery_date=overdue)
        results = get_upcoming_deliveries(days=30)
        assert any(p['id'] == po_id for p in results)

    def test_ordered_soonest_first(self, test_db, supplier_id):
        from datetime import date, timedelta
        later = (date.today() + timedelta(days=20)).isoformat()
        sooner = (date.today() + timedelta(days=2)).isoformat()
        id_later = _make_po(supplier_id, delivery_date=later)
        id_sooner = _make_po(supplier_id, delivery_date=sooner)
        results = get_upcoming_deliveries(days=30)
        ids_in_order = [p['id'] for p in results if p['id'] in (id_later, id_sooner)]
        assert ids_in_order == [id_sooner, id_later]


# ── Add / Update / Delete PO Lines ───────────────────────────────────────────

class TestPOLines:
    def test_add_line_appears_in_get_lines(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        _add_line(po_id, product_barcode, qty=3, cost=1.50)
        lines = _get_lines(po_id)
        assert len(lines) == 1
        assert lines[0]['barcode'] == product_barcode
        assert lines[0]['ordered_qty'] == 3

    def test_add_multiple_lines(self, test_db, supplier_id, product_barcode, gst_free_barcode):
        po_id = _make_po(supplier_id)
        _add_line(po_id, product_barcode, qty=2, cost=1.00)
        _add_line(po_id, gst_free_barcode, desc='GST Free', qty=4, cost=0.80)
        lines = _get_lines(po_id)
        assert len(lines) == 2

    def test_update_po_line(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        _add_line(po_id, product_barcode, qty=2, cost=1.00)
        line = _get_lines(po_id)[0]
        update_po_line(line['id'], ordered_qty=10, unit_cost=3.00, notes='updated')
        updated = _get_lines(po_id)[0]
        assert updated['ordered_qty'] == 10
        assert updated['unit_cost'] == 3.00
        assert updated['notes'] == 'updated'

    def test_delete_po_line(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        _add_line(po_id, product_barcode)
        line = _get_lines(po_id)[0]
        delete_po_line(line['id'])
        assert _get_lines(po_id) == []

    def test_add_note_line(self, test_db, supplier_id):
        po_id = _make_po(supplier_id)
        add_po_note_line(po_id, 'Deliver before noon')
        lines = _get_lines(po_id)
        assert len(lines) == 1
        assert lines[0]['is_note'] == 1
        assert lines[0]['description'] == 'Deliver before noon'

    def test_add_line_zero_qty_raises(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        with pytest.raises(ValueError):
            add_po_line(po_id, product_barcode, 'Widget', ordered_qty=0, unit_cost=1.00)

    def test_add_line_negative_qty_raises(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        with pytest.raises(ValueError):
            add_po_line(po_id, product_barcode, 'Widget', ordered_qty=-5, unit_cost=1.00)

    def test_add_line_negative_cost_raises(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        with pytest.raises(ValueError):
            add_po_line(po_id, product_barcode, 'Widget', ordered_qty=5, unit_cost=-1.00)


# ── Status Transitions ────────────────────────────────────────────────────────

class TestStatusTransitions:
    def test_draft_to_sent(self, test_db, supplier_id):
        po_id = _make_po(supplier_id)
        update_po_status(po_id, 'SENT')
        assert get_po_by_id(po_id)['status'] == 'SENT'

    def test_sent_to_partial(self, test_db, supplier_id):
        po_id = _make_po(supplier_id)
        update_po_status(po_id, 'SENT')
        update_po_status(po_id, 'PARTIAL')
        assert get_po_by_id(po_id)['status'] == 'PARTIAL'

    def test_cancel_po_sets_cancelled(self, test_db, supplier_id):
        po_id = _make_po(supplier_id)
        cancel_po(po_id)
        assert get_po_by_id(po_id)['status'] == 'CANCELLED'

    def test_delete_draft_po_sets_cancelled(self, test_db, supplier_id):
        po_id = _make_po(supplier_id)
        delete_draft_po(po_id)
        assert get_po_by_id(po_id)['status'] == 'CANCELLED'

    def test_cancelled_po_not_in_active_list(self, test_db, supplier_id):
        po_id = _make_po(supplier_id)
        cancel_po(po_id)
        active = get_all_pos()
        assert not any(p['id'] == po_id for p in active)


# ── Receive PO (atomic) ───────────────────────────────────────────────────────

class TestReceivePO:
    def _make_receipt(self, line, qty_units, actual_cost=2.00, unit_cost=2.00):
        return {
            'line_id':         line['id'],
            'barcode':         line['barcode'],
            'new_received_qty': qty_units,
            'actual_cost':     actual_cost,
            'unit_cost':       unit_cost,
            'is_promo':        False,
            'qty_units':       qty_units,
        }

    def test_full_receipt_sets_status_received(self, test_db, supplier_id, product_barcode, db_conn):
        po_id = _make_po(supplier_id)
        update_po_status(po_id, 'SENT')
        _add_line(po_id, product_barcode, qty=5, cost=2.00)
        line = _get_lines(po_id)[0]
        po = get_po_by_id(po_id)
        receive_po_atomic(
            po_id, po['po_number'],
            [self._make_receipt(line, 5)],
            final_status='RECEIVED',
        )
        assert get_po_by_id(po_id)['status'] == 'RECEIVED'

    def test_receipt_increases_soh(self, test_db, supplier_id, product_barcode, db_conn):
        po_id = _make_po(supplier_id)
        update_po_status(po_id, 'SENT')
        _add_line(po_id, product_barcode, qty=10, cost=2.00)
        line = _get_lines(po_id)[0]
        po = get_po_by_id(po_id)
        receive_po_atomic(
            po_id, po['po_number'],
            [self._make_receipt(line, 10)],
            final_status='RECEIVED',
        )
        row = db_conn.execute(
            "SELECT quantity FROM stock_on_hand WHERE barcode=?", (product_barcode,)
        ).fetchone()
        assert row is not None
        assert row['quantity'] == 10

    def test_partial_receipt_sets_partial_status(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        update_po_status(po_id, 'SENT')
        _add_line(po_id, product_barcode, qty=10, cost=2.00)
        line = _get_lines(po_id)[0]
        po = get_po_by_id(po_id)
        receive_po_atomic(
            po_id, po['po_number'],
            [self._make_receipt(line, 3)],
            final_status='PARTIAL',
        )
        assert get_po_by_id(po_id)['status'] == 'PARTIAL'

    def test_get_unreceived_lines_after_partial(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        update_po_status(po_id, 'SENT')
        _add_line(po_id, product_barcode, qty=10, cost=2.00)
        line = _get_lines(po_id)[0]
        po = get_po_by_id(po_id)
        receive_po_atomic(
            po_id, po['po_number'],
            [self._make_receipt(line, 3)],
            final_status='PARTIAL',
        )
        unreceived = get_unreceived_lines(po_id)
        assert len(unreceived) == 1
        assert unreceived[0]['ordered_qty'] == 10

    def test_get_received_line_count(self, test_db, supplier_id, product_barcode, gst_free_barcode):
        po_id = _make_po(supplier_id)
        update_po_status(po_id, 'SENT')
        _add_line(po_id, product_barcode, qty=5, cost=2.00)
        _add_line(po_id, gst_free_barcode, desc='GST Free', qty=3, cost=1.00)
        lines = _get_lines(po_id)
        po = get_po_by_id(po_id)
        # Receive only the first line
        receive_po_atomic(
            po_id, po['po_number'],
            [self._make_receipt(lines[0], 5)],
            final_status='PARTIAL',
        )
        assert get_received_line_count(po_id) == 1

    def test_receipt_stores_supplier_invoice_number(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        update_po_status(po_id, 'SENT')
        _add_line(po_id, product_barcode, qty=5, cost=2.00)
        line = _get_lines(po_id)[0]
        po = get_po_by_id(po_id)
        receive_po_atomic(
            po_id, po['po_number'],
            [self._make_receipt(line, 5)],
            final_status='RECEIVED',
            supplier_invoice_number='INV-12345',
        )
        received_po = get_po_by_id(po_id)
        assert received_po['supplier_invoice_number'] == 'INV-12345'

    def test_receipt_with_charge_stored(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        update_po_status(po_id, 'SENT')
        _add_line(po_id, product_barcode, qty=5, cost=2.00)
        line = _get_lines(po_id)[0]
        po = get_po_by_id(po_id)
        charges = [{'description': 'Freight', 'tax_rate': 10.0, 'amount_inc_tax': 15.00}]
        receive_po_atomic(
            po_id, po['po_number'],
            [self._make_receipt(line, 5)],
            final_status='RECEIVED',
            charges=charges,
        )
        stored = get_po_charges(po_id)
        assert len(stored) == 1
        assert stored[0]['description'] == 'Freight'

    def test_invalid_charge_raises_before_db_write(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        _add_line(po_id, product_barcode, qty=5, cost=2.00)
        line = _get_lines(po_id)[0]
        po = get_po_by_id(po_id)
        bad_charges = [{'description': '', 'tax_rate': 10.0, 'amount_inc_tax': 5.00}]
        with pytest.raises(ValueError):
            receive_po_atomic(
                po_id, po['po_number'],
                [self._make_receipt(line, 5)],
                final_status='RECEIVED',
                charges=bad_charges,
            )
        # PO status must be unchanged after a rejected receipt
        assert get_po_by_id(po_id)['status'] == 'DRAFT'

    def test_charge_type_defaults_to_other_when_omitted(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        update_po_status(po_id, 'SENT')
        _add_line(po_id, product_barcode, qty=5, cost=2.00)
        line = _get_lines(po_id)[0]
        po = get_po_by_id(po_id)
        charges = [{'description': 'Handling fee', 'tax_rate': 0.0, 'amount_inc_tax': 5.00}]
        receive_po_atomic(
            po_id, po['po_number'],
            [self._make_receipt(line, 5)],
            final_status='RECEIVED',
            charges=charges,
        )
        stored = get_po_charges(po_id)
        assert stored[0]['charge_type'] == 'OTHER'

    def test_rounding_charge_may_be_negative(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        update_po_status(po_id, 'SENT')
        _add_line(po_id, product_barcode, qty=5, cost=2.00)
        line = _get_lines(po_id)[0]
        po = get_po_by_id(po_id)
        charges = [{
            'charge_type': 'ROUNDING', 'description': 'Rounding',
            'tax_rate': 0.0, 'amount_inc_tax': -0.04,
        }]
        receive_po_atomic(
            po_id, po['po_number'],
            [self._make_receipt(line, 5)],
            final_status='RECEIVED',
            charges=charges,
        )
        stored = get_po_charges(po_id)
        assert stored[0]['charge_type'] == 'ROUNDING'
        assert stored[0]['amount_inc_tax'] == pytest.approx(-0.04)

    def test_non_rounding_charge_rejects_negative_amount(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        _add_line(po_id, product_barcode, qty=5, cost=2.00)
        line = _get_lines(po_id)[0]
        po = get_po_by_id(po_id)
        bad_charges = [{
            'charge_type': 'FREIGHT', 'description': 'Freight',
            'tax_rate': 10.0, 'amount_inc_tax': -5.00,
        }]
        with pytest.raises(ValueError):
            receive_po_atomic(
                po_id, po['po_number'],
                [self._make_receipt(line, 5)],
                final_status='RECEIVED',
                charges=bad_charges,
            )

    def test_unrecognised_charge_type_rejected(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        _add_line(po_id, product_barcode, qty=5, cost=2.00)
        line = _get_lines(po_id)[0]
        po = get_po_by_id(po_id)
        bad_charges = [{
            'charge_type': 'NOT_A_REAL_TYPE', 'description': 'Mystery charge',
            'tax_rate': 10.0, 'amount_inc_tax': 5.00,
        }]
        with pytest.raises(ValueError):
            receive_po_atomic(
                po_id, po['po_number'],
                [self._make_receipt(line, 5)],
                final_status='RECEIVED',
                charges=bad_charges,
            )


# ── Close PO Force ─────────────────────────────────────────────────────────────

class TestClosePOForce:
    def test_close_force_marks_lines_not_supplied(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        _add_line(po_id, product_barcode, qty=5, cost=2.00)
        line = _get_lines(po_id)[0]
        update_po_status(po_id, 'PARTIAL')
        close_po(po_id, [line['id']], reason='Out of stock')
        updated_lines = _get_lines(po_id)
        assert 'NOT SUPPLIED' in (updated_lines[0]['notes'] or '')

    def test_close_sets_closed_status(self, test_db, supplier_id, product_barcode):
        po_id = _make_po(supplier_id)
        _add_line(po_id, product_barcode, qty=5, cost=2.00)
        line = _get_lines(po_id)[0]
        update_po_status(po_id, 'PARTIAL')
        close_po(po_id, [line['id']], reason='No stock')
        assert get_po_by_id(po_id)['status'] == 'CLOSED'


# ── Thin model wrapper delegation ───────────────────────────────────────────────
# (full behavior for these is tested at the model level in test_models_po.py /
# test_models_po_atomic.py — these just confirm the controller wires through)

class TestModelWrapperDelegation:
    def test_cleanup_old_pos_delegates(self, test_db, supplier_id, db_conn):
        from controllers.purchase_order_controller import cleanup_old_pos
        po_id = _make_po(supplier_id)
        update_po_status(po_id, "CANCELLED")
        db_conn.execute(
            "UPDATE purchase_orders SET updated_at = datetime('now', '-2 days') WHERE id=?",
            (po_id,)
        )
        db_conn.commit()
        assert cleanup_old_pos() == 1

    def test_reverse_po_delegates(self, test_db, supplier_id, product_barcode):
        from controllers.purchase_order_controller import reverse_po
        po_id = _make_po(supplier_id)
        update_po_status(po_id, 'SENT')
        _add_line(po_id, product_barcode, qty=5, cost=2.00)
        line = _get_lines(po_id)[0]
        po = get_po_by_id(po_id)
        receive_po_atomic(
            po_id, po['po_number'],
            [{'line_id': line['id'], 'barcode': product_barcode, 'new_received_qty': 5,
              'actual_cost': 2.00, 'unit_cost': 2.00, 'is_promo': False, 'qty_units': 5}],
            final_status='RECEIVED',
        )
        reverse_po(po_id, reversed_by='admin')
        assert get_po_by_id(po_id)['status'] == 'SENT'

    def test_get_setting_delegates(self, test_db):
        from controllers.purchase_order_controller import get_setting
        assert get_setting('nonexistent_key_xyz', default='fallback') == 'fallback'
