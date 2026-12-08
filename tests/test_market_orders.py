"""Afternoon orders from the phone, and invoices received onto them."""
import uuid

import pytest

import api_server
import controllers.market_controller as market_ctrl
import controllers.purchase_order_controller as po_ctrl


@pytest.fixture()
def setup(db_conn, dept_id, supplier_id):
    db_conn.execute("INSERT INTO suppliers (code, name, market_placeholder) "
                    "VALUES ('MKT', 'Wholesale Market', 1)")
    for barcode, name in [('PUMP', 'Pumpkin'), ('CAPS', 'Capsicum'), ('BANA', 'Banana')]:
        db_conn.execute("""
            INSERT INTO products (barcode, description, department_id, supplier_id, unit,
                                  sell_price, cost_price)
            VALUES (?, ?, ?, ?, 'kg', 4, 1)
        """, (barcode, name, dept_id, supplier_id))
    db_conn.execute("INSERT INTO product_suppliers (barcode, supplier_id, pack_qty, pack_unit, "
                    "buy_unit) VALUES ('PUMP', ?, 20, 'kg', 'Bag')", (supplier_id,))
    db_conn.commit()
    placeholder = db_conn.execute("SELECT id FROM suppliers WHERE code='MKT'").fetchone()['id']
    return {'seller': supplier_id, 'placeholder': placeholder}


def _send(setup, **packs):
    orders = [{'supplier_id': setup['seller'],
               'lines': [{'barcode': b, 'packs': n} for b, n in packs.items()]}] if packs else []
    return market_ctrl.send_orders(orders)


def _lines(po_number):
    po = po_ctrl.get_po_by_number(po_number)
    return {l['barcode']: l for l in po_ctrl.get_po_lines(po['id'])}


def _po_count(db_conn):
    return db_conn.execute("SELECT COUNT(*) FROM purchase_orders").fetchone()[0]


def test_send_makes_one_draft_with_supplier_pack(db_conn, setup):
    [draft] = _send(setup, PUMP=2, CAPS=1)
    assert po_ctrl.get_po_by_number(draft['po_number'])['status'] == 'DRAFT'
    pump = _lines(draft['po_number'])['PUMP']
    assert (pump['ordered_qty'], pump['pack_qty'], pump['buy_unit']) == (2, 20, 'Bag')


def test_resend_updates_same_draft(db_conn, setup):
    [first] = _send(setup, PUMP=2, CAPS=1)
    [again] = _send(setup, PUMP=3, BANA=1)
    assert again['po_number'] == first['po_number'] and _po_count(db_conn) == 1
    lines = _lines(again['po_number'])
    assert set(lines) == {'PUMP', 'BANA'} and lines['PUMP']['ordered_qty'] == 3


def test_emptied_list_removes_the_draft(db_conn, setup):
    _send(setup, PUMP=2)
    assert _send(setup) == [] and _po_count(db_conn) == 0


def test_line_added_on_the_pc_survives_a_resend(setup):
    [draft] = _send(setup, PUMP=2)
    po = po_ctrl.get_po_by_number(draft['po_number'])
    po_ctrl.add_po_line(po['id'], 'BANA', 'Banana', 4)
    _send(setup, PUMP=2)
    assert _lines(draft['po_number'])['BANA']['ordered_qty'] == 4


def test_sent_order_is_not_repeated_extras_go_on_a_new_draft(db_conn, setup):
    [first] = _send(setup, PUMP=2)
    po = po_ctrl.get_po_by_number(first['po_number'])
    po_ctrl.update_po_status(po['id'], 'SENT')
    assert _send(setup, PUMP=2) == []
    [extra] = _send(setup, PUMP=3)
    assert extra['po_number'] != first['po_number']
    assert _lines(extra['po_number'])['PUMP']['ordered_qty'] == 1
    assert _lines(first['po_number'])['PUMP']['ordered_qty'] == 2


def test_placeholder_takes_no_orders(setup):
    with pytest.raises(ValueError, match="does not take orders"):
        market_ctrl.send_orders([{'supplier_id': setup['placeholder'], 'lines': []}])


def _invoice(setup, po_id, lines, total):
    return {'client_ref': str(uuid.uuid4()), 'supplier_id': setup['seller'], 'po_id': po_id,
            'invoice_number': str(uuid.uuid4())[:6], 'invoice_total': total,
            'lines': [{'barcode': b, 'cartons': n, 'carton_size': s, 'carton_price': p}
                      for b, n, s, p in lines]}


def _soh(db_conn, barcode):
    row = db_conn.execute("SELECT quantity FROM stock_on_hand WHERE barcode=?", (barcode,)).fetchone()
    return row['quantity'] if row else 0


def test_invoice_receives_its_order_with_short_and_extra(db_conn, setup):
    [draft] = _send(setup, PUMP=2, CAPS=1)
    po = po_ctrl.get_po_by_number(draft['po_number'])
    data = market_ctrl.get_reference_data()
    [open_order] = data['open_orders']
    assert open_order['po_id'] == po['id'] and setup['seller'] in {s['id'] for s in data['sellers']}

    result = market_ctrl.record_invoice(_invoice(
        setup, po['id'], [('PUMP', 1, 22, 26.0), ('BANA', 1, 13, 40.0)], 66.0))
    assert result['po_number'] == draft['po_number'] and _po_count(db_conn) == 1
    done = po_ctrl.get_po_by_id(po['id'])
    assert (done['status'], done['held_open']) == ('RECEIVED', 1)
    lines = _lines(draft['po_number'])
    assert (lines['PUMP']['ordered_qty'], lines['PUMP']['received_units'],
            lines['PUMP']['pack_qty']) == (2, 22, 22)
    assert lines['CAPS']['notes'].startswith('NOT SUPPLIED')
    assert lines['BANA']['received_units'] == 13
    assert (_soh(db_conn, 'PUMP'), _soh(db_conn, 'CAPS'), _soh(db_conn, 'BANA')) == (22, 0, 13)
    assert market_ctrl.get_reference_data()['open_orders'] == []


def test_cancelled_order_gets_a_new_one(db_conn, setup):
    [draft] = _send(setup, PUMP=2)
    po = po_ctrl.get_po_by_number(draft['po_number'])
    po_ctrl.cancel_po(po['id'])
    result = market_ctrl.record_invoice(_invoice(setup, po['id'], [('PUMP', 2, 20, 24.0)], 48.0))
    assert result['po_number'] != draft['po_number'] and _soh(db_conn, 'PUMP') == 40


def test_api_send_orders(setup):
    api_server.app.config['TESTING'] = True
    key = {'X-API-Key': api_server._get_api_key()}
    client = api_server.app.test_client()
    body = {'orders': [{'supplier_id': setup['seller'], 'lines': [{'barcode': 'PUMP', 'packs': 1}]}]}
    resp = client.post('/api/v1/market/orders', json=body, headers=key)
    assert resp.status_code == 200 and len(resp.get_json()['drafts']) == 1
    assert client.post('/api/v1/market/orders', json={'orders': 'x'}, headers=key).status_code == 400


def test_phone_gets_last_seven_days_of_sales(db_conn, setup, monkeypatch):
    from datetime import date
    import models.sales_daily as sales_model
    import scripts.import_sales as import_sales
    import_sales.ensure_tables()
    db_conn.execute("CREATE TABLE IF NOT EXISTS plu_barcode_map (plu INTEGER PRIMARY KEY, barcode TEXT)")
    db_conn.execute("UPDATE products SET unit='ea' WHERE barcode='CAPS'")
    for plu, barcode in [(1, 'PUMP'), (2, 'CAPS')]:
        db_conn.execute("INSERT INTO plu_barcode_map (plu, barcode) VALUES (?, ?)", (plu, barcode))
    for day, plu, qty, kg in [('2026-12-08', '1', 3, 1.23), ('2026-12-02', '1', 1, 0.5),
                              ('2026-12-01', '1', 9, 9.0),      # outside the week
                              ('2026-12-05', '2', 26, 0)]:
        db_conn.execute("INSERT INTO sales_daily (sale_date, plu, plu_name, quantity, weight_kg) "
                        "VALUES (?, ?, 'x', ?, ?)", (day, plu, qty, kg))
    db_conn.execute("INSERT INTO sales_daily (sale_date, plu, plu_name, quantity, weight_kg) "
                    "VALUES ('2026-12-09', '2', 'x', 100, 0)")      # today: not counted
    db_conn.commit()

    class Today(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 9)
    monkeypatch.setattr(sales_model, 'date', Today)
    data = market_ctrl.get_reference_data()
    sold = {p['barcode']: p['sold_7d'] for p in data['products']}
    assert (data['sales_from'], data['sales_to']) == ('2026-12-02', '2026-12-08')
    assert sold['PUMP'] == pytest.approx(1.73)      # kg, not the number of weighings
    assert sold['CAPS'] == 26
    assert sold['BANA'] is None                     # no PLU mapped


def test_phone_gets_product_group(db_conn, setup, dept_id):
    gid = db_conn.execute("INSERT INTO product_groups (department_id, code, name) "
                          "VALUES (?, 'APP', 'Apple')", (dept_id,)).lastrowid
    db_conn.execute("UPDATE products SET group_id=? WHERE barcode='PUMP'", (gid,))
    db_conn.commit()
    groups = {p['barcode']: p['group'] for p in market_ctrl.get_reference_data()['products']}
    assert (groups['PUMP'], groups['CAPS']) == ('Apple', '')
