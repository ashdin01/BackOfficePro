"""Invoices entered on the phone at the wholesale market."""
import uuid

import pytest

import api_server
import controllers.market_controller as market_ctrl
import controllers.purchase_order_controller as po_ctrl
import database.migrations as migrations


@pytest.fixture()
def setup(db_conn, dept_id, supplier_id):
    migrations.migrate_v84(db_conn)
    db_conn.execute("UPDATE suppliers SET trades_at_market=1 WHERE id=?", (supplier_id,))
    for barcode, name, unit, vw, tax in [('NECT', 'Nectarines', 'kg', 1, 0),
                                         ('CORI', 'Coriander', 'EA', 0, 0),
                                         ('TAXD', 'Dips', 'EA', 0, 10)]:
        db_conn.execute("""
            INSERT INTO products (barcode, description, department_id, unit, variable_weight,
                                  sell_price, cost_price, tax_rate, order_prep_include, plu)
            VALUES (?, ?, ?, ?, ?, 4.95, 2.90, ?, 1, '104')
        """, (barcode, name, dept_id, unit, vw, tax))
    db_conn.commit()
    cash = db_conn.execute("SELECT id FROM suppliers WHERE code='CASH'").fetchone()['id']
    return {'seller': supplier_id, 'cash': cash}


def _line(barcode='NECT', cartons=2, size=13, price=42.0, sell=5.99, **extra):
    return {'barcode': barcode, 'cartons': cartons, 'carton_size': size,
            'carton_price': price, 'new_sell': sell, **extra}


def _invoice(setup, lines=None, total=84.0, **extra):
    return {'client_ref': str(uuid.uuid4()), 'supplier_id': setup['seller'],
            'invoice_number': '4471', 'invoice_total': total,
            'lines': lines or [_line()], **extra}


def _row(db_conn, sql, *args):
    return db_conn.execute(sql, args).fetchone()


def _soh(db_conn, barcode):
    row = _row(db_conn, "SELECT quantity FROM stock_on_hand WHERE barcode=?", barcode)
    return row['quantity'] if row else 0


def test_invoice_adds_stock_and_updates_prices(db_conn, setup):
    result = market_ctrl.record_invoice(_invoice(setup))
    po = po_ctrl.get_po_by_number(result['po_number'])
    assert po['status'] == 'RECEIVED' and po['supplier_invoice_number'] == '4471'
    assert _soh(db_conn, 'NECT') == 26
    product = _row(db_conn, "SELECT * FROM products WHERE barcode='NECT'")
    assert product['cost_price'] == pytest.approx(3.2308)
    assert product['sell_price'] == 5.99
    assert product['supplier_id'] is None          # default supplier untouched
    line = po_ctrl.get_po_lines(po['id'])[0]
    assert (line['pack_qty'], line['received_units'], line['received_weight']) == (13, 26, 26)
    link = _row(db_conn, "SELECT * FROM product_suppliers WHERE barcode='NECT'")
    assert (link['supplier_id'], link['is_default'], link['pack_qty']) == (setup['seller'], 0, 13)
    assert _row(db_conn, "SELECT 1 FROM audit_log WHERE entity_key='NECT' AND field='sell_price'")


def test_resend_books_once(db_conn, setup):
    invoice = _invoice(setup)
    first = market_ctrl.record_invoice(invoice)
    again = market_ctrl.record_invoice(invoice)
    assert again == {'po_number': first['po_number'], 'already_recorded': True}
    assert _soh(db_conn, 'NECT') == 26


def test_same_invoice_number_rejected(db_conn, setup):
    market_ctrl.record_invoice(_invoice(setup))
    with pytest.raises(market_ctrl.DuplicateInvoice):
        market_ctrl.record_invoice(_invoice(setup))
    assert _soh(db_conn, 'NECT') == 26


def test_total_must_match_unless_reason_given(db_conn, setup):
    with pytest.raises(ValueError, match="invoice total"):
        market_ctrl.record_invoice(_invoice(setup, total=90.0))
    assert _soh(db_conn, 'NECT') == 0
    result = market_ctrl.record_invoice(_invoice(setup, total=90.0, mismatch_reason="short note"))
    assert "short note" in po_ctrl.get_po_by_number(result['po_number'])['notes']


def test_total_includes_gst_and_charges(setup):
    market_ctrl.record_invoice(_invoice(
        setup, [_line('TAXD', 1, 6, 10.0, None)], total=17.0,
        charges=[{'description': 'Crate deposit', 'amount': 6.0}]))


def test_cash_seller_needs_name_not_invoice_number(db_conn, setup):
    with pytest.raises(ValueError, match="name"):
        market_ctrl.record_invoice(_invoice(setup, supplier_id=setup['cash']))
    result = market_ctrl.record_invoice(_invoice(
        setup, supplier_id=setup['cash'], vendor_name="Joe's Herbs", invoice_number=''))
    assert po_ctrl.get_po_by_number(result['po_number'])['supplier_name'] == "CASH – Joe's Herbs"
    assert not _row(db_conn, "SELECT 1 FROM product_suppliers")


def test_new_item_balances_total_without_stock(db_conn, setup):
    lines = [_line(), _line(None, 1, 10, 20.0, None, description='Yuzu', basis='kg')]
    result = market_ctrl.record_invoice(_invoice(setup, lines, total=104.0))
    po = po_ctrl.get_po_by_number(result['po_number'])
    notes = [l['description'] for l in po_ctrl.get_po_lines(po['id']) if l['is_note']]
    assert notes and 'Yuzu' in notes[0]


def test_failure_leaves_nothing_behind(db_conn, setup):
    bad = _invoice(setup, charges=[{'description': 'x', 'amount': 1, 'charge_type': 'NOPE'}],
                   total=85.0)
    with pytest.raises(ValueError):
        market_ctrl.record_invoice(bad)
    assert _soh(db_conn, 'NECT') == 0
    assert not _row(db_conn, "SELECT 1 FROM purchase_orders")


@pytest.mark.parametrize("field, value", [
    ('cartons', 0), ('carton_size', -1), ('carton_price', 'abc'), ('new_sell', 0),
    ('cartons', float('nan')),
])
def test_bad_numbers_rejected(setup, field, value):
    with pytest.raises(ValueError):
        market_ctrl.record_invoice(_invoice(setup, [{**_line(), field: value}]))


def test_price_change_pdf_lists_net_changes_only(setup, tmp_path):
    first = _invoice(setup, [_line(sell=5.49), _line('CORI', 1, 30, 36.0, None)], total=120.0)
    second = _invoice(setup, [_line(sell=5.99)], invoice_number='4472')
    market_ctrl.record_invoice(first)
    market_ctrl.record_invoice(second)
    refs = [first['client_ref'], second['client_ref']]
    changes = market_ctrl.market_model.get_price_changes(refs)
    assert [(c['barcode'], c['was'], c['now']) for c in changes] == [('NECT', 4.95, 5.99)]
    result = market_ctrl.write_price_change_pdf(refs, out_dir=str(tmp_path))
    assert result['count'] == 1 and result['pdf'].endswith('.pdf')


def test_price_change_pdf_not_written_when_nothing_changed(setup, tmp_path):
    invoice = _invoice(setup, [_line(sell=4.95)])
    market_ctrl.record_invoice(invoice)
    assert market_ctrl.write_price_change_pdf(
        [invoice['client_ref']], out_dir=str(tmp_path)) == {'count': 0, 'pdf': None}
    assert not list(tmp_path.glob('*.pdf'))


def test_api_round_trip(db_conn, setup):
    api_server.app.config['TESTING'] = True
    key = {'X-API-Key': api_server._get_api_key()}
    client = api_server.app.test_client()
    data = client.get('/api/v1/market/data', headers=key).get_json()
    assert {s['id'] for s in data['sellers']} == {setup['seller'], setup['cash']}
    nect = next(p for p in data['products'] if p['barcode'] == 'NECT')
    assert nect['basis'] == 'kg' and nect['market']
    invoice = _invoice(setup)
    assert client.post('/api/v1/market/invoices', json=invoice, headers=key).status_code == 201
    assert client.post('/api/v1/market/invoices', json=invoice, headers=key).status_code == 200
    dup = client.post('/api/v1/market/invoices', json=_invoice(setup), headers=key)
    assert dup.status_code == 409
    assert client.post('/api/v1/market/invoices', json={}, headers=key).status_code == 400
    assert client.post('/api/v1/market/invoices', json=invoice).status_code == 401


def _ids(**kwargs):
    return [r['id'] for r in po_ctrl.get_all_pos(**kwargs)]


def test_market_order_stays_active_until_closed(setup):
    result = market_ctrl.record_invoice(_invoice(setup))
    po_id = po_ctrl.get_po_by_number(result['po_number'])['id']
    assert po_id in _ids()
    assert po_id not in _ids(archived=True)
    assert po_id not in _ids(status='RECEIVED', archived=True)

    po_ctrl.close_held_po(po_id)
    assert po_id not in _ids()
    assert po_id in _ids(archived=True) and po_id in _ids(status='RECEIVED', archived=True)
    assert po_ctrl.get_po_by_id(po_id)['status'] == 'RECEIVED'
    with pytest.raises(ValueError):
        po_ctrl.close_held_po(po_id)


def test_reversed_then_cancelled_market_order_is_archived(setup):
    result = market_ctrl.record_invoice(_invoice(setup))
    po_id = po_ctrl.get_po_by_number(result['po_number'])['id']
    po_ctrl.reverse_po(po_id)
    assert po_id in _ids()
    po_ctrl.cancel_po(po_id)
    assert po_id not in _ids() and po_id in _ids(archived=True)


def test_po_list_closes_a_received_market_order(qtbot, setup, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox
    from views.purchase_orders.po_list import POList
    market_ctrl.record_invoice(_invoice(setup))
    view = POList()
    qtbot.addWidget(view)
    assert view.active_table.item(0, 3).text() == 'RECEIVED'
    view.active_table.selectRow(0)
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.StandardButton.Yes)
    view._close_po()
    assert view.active_table.rowCount() == 0


def test_invoice_keeps_the_suppliers_pack_unit(db_conn, setup):
    db_conn.execute("INSERT INTO product_suppliers (barcode, supplier_id, pack_qty, pack_unit) "
                    "VALUES ('NECT', ?, 10, 'Bunch')", (setup['seller'],))
    db_conn.commit()
    market_ctrl.record_invoice(_invoice(setup))
    link = _row(db_conn, "SELECT pack_qty, pack_unit FROM product_suppliers WHERE barcode='NECT'")
    assert (link['pack_qty'], link['pack_unit']) == (13, 'Bunch')
