"""What goods are bought as (Tray, Bin, Dec...), apart from what is inside."""
import pytest

import controllers.market_controller as market_ctrl
import models.product_suppliers as ps_model
import controllers.purchase_order_controller as po_ctrl
from utils.buy_unit import count_text, describe, fixed_size, normalise, option_label


@pytest.mark.parametrize("args, expected", [
    (('Tray', 12, 'EA'), 'Tray (12 ea)'),
    (('Bin', 300.0, 'KG'), 'Bin (300 kg)'),
    (('Dec', 10, 'Bunch'), 'Dec (10 Bunch)'),
    (('Carton', 1, 'EA'), 'ea'),
    (('Carton', 6, 'ctn'), 'Carton (6 ea)'),
    ((None, 13, 'kg'), 'Carton (13 kg)'),
])
def test_describe(args, expected):
    assert describe(*args) == expected


def test_names_and_sizes():
    assert (count_text(1, 'Bin'), count_text(3, 'tray')) == ('1 Bin', '3 Trays')
    assert (fixed_size('Dec'), fixed_size('Half-Dec'), fixed_size('Tray')) == (10, 5, None)
    assert option_label('Half-Dec') == 'Half-Dec (5)'
    assert normalise('nonsense') == 'Carton'


def _link(barcode, supplier_id, buy_unit='Bin', pack=300):
    ps_model.save_for_barcode(barcode, [{
        'supplier_id': supplier_id, 'is_default': True, 'supplier_sku': '',
        'pack_qty': pack, 'pack_unit': 'kg', 'buy_unit': buy_unit}])


def test_order_line_copies_supplier_name_and_keeps_it(supplier_id, product_barcode):
    _link(product_barcode, supplier_id)
    po_id = po_ctrl.create_po(supplier_id)
    po_ctrl.add_po_line(po_id, product_barcode, 'Pumpkin', 1, unit_cost=0.9, pack_qty=300)
    _link(product_barcode, supplier_id, 'Bag', 20)
    assert po_ctrl.get_po_lines(po_id)[0]['buy_unit'] == 'Bin'


def test_add_line_dialog_prices_by_the_bin(qtbot, supplier_id, product_barcode):
    from views.purchase_orders.add_line_dialog import AddLineDialog
    _link(product_barcode, supplier_id)
    po_id = po_ctrl.create_po(supplier_id)
    dlg = AddLineDialog(po_id=po_id, supplier_id=supplier_id)
    qtbot.addWidget(dlg)
    dlg.barcode.setText(product_barcode)
    dlg._lookup()
    assert dlg.buy_unit.currentData() == 'Bin' and dlg.contains.value() == 300
    dlg.pack_price.setValue(270)
    assert dlg.unit_cost.value() == pytest.approx(0.9)
    dlg.buy_unit.setCurrentIndex(dlg.buy_unit.findData('Dec'))
    assert dlg.contains.value() == 10 and not dlg.contains.isEnabled()
    dlg.buy_unit.setCurrentIndex(dlg.buy_unit.findData('Bin'))
    dlg.contains.setValue(300)
    dlg.qty.setValue(2)
    dlg._add()
    line = po_ctrl.get_po_lines(po_id)[0]
    assert (line['buy_unit'], line['pack_qty'], line['ordered_qty']) == ('Bin', 300, 2)


def test_order_screen_counts_packs_and_keeps_exact_cost(qtbot, supplier_id, product_barcode):
    from views.purchase_orders.po_detail import PODetail
    _link(product_barcode, supplier_id, 'Tray', 13)
    po_id = po_ctrl.create_po(supplier_id)
    po_ctrl.add_po_line(po_id, product_barcode, 'Berries', 2, unit_cost=3.2308, pack_qty=13)
    view = PODetail(po_id=po_id)
    qtbot.addWidget(view)
    assert [view.table.item(0, c).text() for c in (2, 10, 11)] == ['13', 'kg', 'Tray']
    hdr = view.table.horizontalHeader()
    assert [hdr.visualIndex(c) for c in (2, 10, 11)] == [2, 3, 4]
    assert view.table.item(0, 6).text() == '26'          # Order Qty shows units
    assert view.table.item(0, 7).text() == '42.00'
    view.table.item(0, 6).setText('27')                    # rounds up to whole trays
    assert view.table.item(0, 6).text() == '39'
    line = po_ctrl.get_po_lines(po_id)[0]
    assert (line['ordered_qty'], line['unit_cost']) == (3, 3.2308)
    assert view.table.item(0, 8).text() == '$126.00'


def test_kg_item_weight_is_asked_once(qtbot, db_conn, supplier_id, product_barcode):
    from views.purchase_orders.po_receive import POReceive
    db_conn.execute("UPDATE products SET unit='kg', variable_weight=1 WHERE barcode=?",
                    (product_barcode,))
    db_conn.commit()
    po_id = po_ctrl.create_po(supplier_id)
    po_ctrl.add_po_line(po_id, product_barcode, 'Pumpkin', 1, unit_cost=0.9, pack_qty=300,
                        buy_unit='Bin')
    po_ctrl.update_po_status(po_id, 'SENT')
    view = POReceive(po_id=po_id)
    qtbot.addWidget(view)
    assert view.table.cellWidget(0, 6) is None
    view._inputs[0][2].setValue(312.5)
    view._inputs[0][3].setValue(0.9)       # cost box starts at the product's current cost
    receipt = view._build_line_receipts()[0][0]
    assert (receipt['qty_units'], receipt['new_received_weight']) == (312.5, 312.5)
    assert view._inputs[0][5].text() == '$281.25'


def test_supplier_dialog_dec_sets_the_size(qtbot):
    from views.products.supplier_links_dialog import SupplierLinksDialog
    rows = [{'supplier_id': 1, 'supplier_name': 'x', 'is_default': True, 'supplier_sku': '',
             'pack_qty': 3, 'pack_unit': 'Bunch', 'buy_unit': 'Carton'}]
    dlg = SupplierLinksDialog(rows, [], False)
    qtbot.addWidget(dlg)
    combo = dlg.table.cellWidget(0, 7)
    combo.setCurrentIndex(combo.findData('Dec'))
    assert (rows[0]['buy_unit'], rows[0]['pack_qty']) == ('Dec', 10)


def test_phone_invoice_records_bought_as(db_conn, dept_id, supplier_id, product_barcode):
    result = market_ctrl.record_invoice({
        'client_ref': 'ref-buy-unit-1', 'supplier_id': supplier_id, 'invoice_number': '9',
        'invoice_total': 13.2,
        'lines': [{'barcode': product_barcode, 'cartons': 1, 'carton_size': 99,
                   'carton_price': 12.0, 'buy_unit': 'Dec'}]})
    po = po_ctrl.get_po_by_number(result['po_number'])
    line = po_ctrl.get_po_lines(po['id'])[0]
    assert (line['buy_unit'], line['pack_qty'], line['received_units']) == ('Dec', 10, 10)
    data = market_ctrl.get_reference_data()
    assert next(p for p in data['products'] if p['barcode'] == product_barcode)['buy_unit'] == 'Dec'


@pytest.mark.parametrize("pack_unit, product_unit, expected", [
    ('ctn', 'kg', 'kg'), ('EA', 'KG', 'kg'), ('ea', 'Bunch', 'Bunch'), ('ctn', 'ea', 'ea'),
])
def test_product_unit_wins_for_contents(pack_unit, product_unit, expected):
    from utils.buy_unit import contents_unit
    assert contents_unit(pack_unit, product_unit) == expected


def test_pdf_leaves_variable_weight_total_blank(db_conn, supplier_id, product_barcode, tmp_path):
    import shutil
    import subprocess
    from utils.po_pdf import generate_po_pdf
    if not shutil.which('pdftotext'):
        pytest.skip('pdftotext not installed')
    db_conn.execute("UPDATE products SET unit='kg', variable_weight=1 WHERE barcode=?",
                    (product_barcode,))
    db_conn.commit()
    po_id = po_ctrl.create_po(supplier_id)
    po_ctrl.add_po_line(po_id, product_barcode, 'Pumpkin', 2, unit_cost=1.2, pack_qty=20,
                        buy_unit='Bag')
    out = str(tmp_path / 'po.pdf')
    generate_po_pdf(po_id, out)
    text = subprocess.run(['pdftotext', '-layout', out, '-'], capture_output=True, text=True).stdout
    assert 'TBC' in text and 'Bag' in text and '$24.00' not in text
    assert '$0.00' not in text
    assert '$48.00' not in text
    row = next(l for l in text.splitlines() if 'Pumpkin' in l)
    assert ' 40 ' not in row and '40 units' not in text      # no unit total when weighed


def test_added_unit_types():
    assert (count_text(2, 'Box'), count_text(3, 'bunch'), count_text(2, 'Punnet')) == (
        '2 Boxes', '3 Bunches', '2 Punnets')
    assert normalise('kg') == 'Carton'        # kg is a unit, not a unit type


def test_a_pack_of_one_is_kept(qtbot, db_conn, supplier_id, product_barcode):
    from views.purchase_orders.po_detail import PODetail
    db_conn.execute("UPDATE products SET pack_qty=20 WHERE barcode=?", (product_barcode,))
    db_conn.commit()
    po_id = po_ctrl.create_po(supplier_id)
    po_ctrl.add_po_line(po_id, product_barcode, 'Herbs', 15, unit_cost=1.2, pack_qty=1,
                        buy_unit='Bunch')
    view = PODetail(po_id=po_id)
    qtbot.addWidget(view)
    assert [view.table.item(0, c).text() for c in (2, 11, 6)] == ['1', 'Bunch', '15']


def test_pdf_hides_our_price_on_fresh_items_only(db_conn, supplier_id, product_barcode, tmp_path):
    import shutil
    import subprocess
    from utils.po_pdf import generate_po_pdf
    if not shutil.which('pdftotext'):
        pytest.skip('pdftotext not installed')
    db_conn.execute("INSERT OR IGNORE INTO departments (code, name) VALUES ('FRESH', 'Fresh')")
    fresh = db_conn.execute("SELECT id FROM departments WHERE code='FRESH'").fetchone()['id']
    db_conn.execute("""
        INSERT INTO products (barcode, description, department_id, supplier_id, unit,
                              sell_price, cost_price)
        VALUES ('AVO', 'Avocado', ?, ?, 'ea', 3, 1.75)
    """, (fresh, supplier_id))
    db_conn.commit()
    po_id = po_ctrl.create_po(supplier_id)
    po_ctrl.add_po_line(po_id, 'AVO', 'Avocado', 2, unit_cost=1.75, pack_qty=20)
    po_ctrl.add_po_line(po_id, product_barcode, 'Tinned Thing', 1, unit_cost=2.0, pack_qty=6)

    def text():
        out = str(tmp_path / 'po.pdf')
        generate_po_pdf(po_id, out)
        return subprocess.run(['pdftotext', '-layout', out, '-'],
                              capture_output=True, text=True).stdout

    body = text()
    avocado = next(l for l in body.splitlines() if 'Avocado' in l)
    assert 'TBC' in avocado and '$' not in avocado and ' 40 ' in avocado
    assert '$35.00' not in body and '$70.00' not in body
    assert '$12.00' in next(l for l in body.splitlines() if 'Tinned Thing' in l)


def test_no_unit_type(qtbot, supplier_id, product_barcode):
    from views.purchase_orders.po_detail import PODetail
    assert normalise('-') == '-'
    assert (count_text(3, '-'), describe('-', 1, 'ea'), describe('-', 12, 'ea')) == ('3', 'ea', '12 ea')
    _link(product_barcode, supplier_id, '-', 12)
    po_id = po_ctrl.create_po(supplier_id)
    po_ctrl.add_po_line(po_id, product_barcode, 'Thing', 2, unit_cost=1, pack_qty=12)
    view = PODetail(po_id=po_id)
    qtbot.addWidget(view)
    assert [view.table.item(0, c).text() for c in (2, 11, 6)] == ['12', '', '24']


class TestEachAndCrate:
    def test_both_are_offered_as_unit_types(self):
        from config.constants import BUY_UNITS
        assert "Each" in BUY_UNITS and "Crate" in BUY_UNITS
        assert len(BUY_UNITS) == len(set(BUY_UNITS))

    def test_they_are_recognised_whatever_the_case(self):
        assert (normalise("each"), normalise(" CRATE ")) == ("Each", "Crate")

    def test_wording(self):
        assert (count_text(1, "Crate"), count_text(3, "Crate"), count_text(1, "Each"), count_text(3, "Each")) == (
            "1 Crate", "3 Crates", "1 Each", "3 Each")

    def test_a_single_each_is_just_the_item_but_a_crate_is_a_pack(self):
        assert describe("Each", 1, "ea") == "ea"
        assert describe("Crate", 1, "ea") == "Crate (1 ea)"
        assert describe("Crate", 12, "ea") == "Crate (12 ea)"
        assert describe("Each", 6, "ea") == "Each (6 ea)"

    def test_neither_has_a_fixed_size(self):
        assert fixed_size("Each") is None and fixed_size("Crate") is None


@pytest.mark.parametrize("unit, ordered, wording", [
    ("Crate", 1, "1 Crate"), ("Crate", 3, "3 Crates"), ("Tray", 2, "2 Trays"),
    ("Box", 2, "2 Boxes"), ("Carton", 2, "2 Cartons"), ("Each", 3, "3 Each")])
def test_pdf_pluralises_the_unit_type(db_conn, supplier_id, product_barcode, tmp_path, unit, ordered, wording):
    import re
    import shutil
    import subprocess
    from utils.po_pdf import generate_po_pdf
    if not shutil.which('pdftotext'):
        pytest.skip('pdftotext not installed')
    po_id = po_ctrl.create_po(supplier_id)
    po_ctrl.add_po_line(po_id, product_barcode, 'Test Product', ordered, unit_cost=2.0, pack_qty=12,
                        buy_unit=unit)
    out = str(tmp_path / 'po.pdf')
    generate_po_pdf(po_id, out)
    text = subprocess.run(['pdftotext', '-layout', out, '-'], capture_output=True, text=True).stdout
    row = next(l for l in text.splitlines() if 'Test Product' in l)
    assert re.search(rf"(?<![\w]){re.escape(wording)}(?![\w])", row), row


@pytest.mark.parametrize("unit, pack, ordered, wording", [
    ("-", 1, 1, "1 Each"), ("-", 1, 4, "4 Each"), ("Each", 1, 2, "2 Each"), ("Carton", 1, 1, "1 Carton")])
def test_pdf_says_each_for_a_single_item_with_no_unit_type(
        db_conn, supplier_id, product_barcode, tmp_path, unit, pack, ordered, wording):
    import shutil
    import subprocess
    from utils.po_pdf import generate_po_pdf
    if not shutil.which('pdftotext'):
        pytest.skip('pdftotext not installed')
    po_id = po_ctrl.create_po(supplier_id)
    po_ctrl.add_po_line(po_id, product_barcode, 'Test Product', ordered, unit_cost=2.0, pack_qty=pack,
                        buy_unit=unit)
    out = str(tmp_path / 'po.pdf')
    generate_po_pdf(po_id, out)
    text = subprocess.run(['pdftotext', '-layout', out, '-'], capture_output=True, text=True).stdout
    assert wording in next(l for l in text.splitlines() if 'Test Product' in l)


def test_pdf_leaves_a_pack_with_no_unit_type_as_a_plain_count(db_conn, supplier_id, product_barcode, tmp_path):
    """Two packs of 12 with no unit type must not read as '2 Each'."""
    import shutil
    import subprocess
    from utils.po_pdf import generate_po_pdf
    if not shutil.which('pdftotext'):
        pytest.skip('pdftotext not installed')
    po_id = po_ctrl.create_po(supplier_id)
    po_ctrl.add_po_line(po_id, product_barcode, 'Test Product', 2, unit_cost=2.0, pack_qty=12, buy_unit='-')
    out = str(tmp_path / 'po.pdf')
    generate_po_pdf(po_id, out)
    text = subprocess.run(['pdftotext', '-layout', out, '-'], capture_output=True, text=True).stdout
    assert 'Each' not in next(l for l in text.splitlines() if 'Test Product' in l)


class TestPack:
    def test_pack_is_offered_and_recognised(self):
        from config.constants import BUY_UNITS
        assert "Pack" in BUY_UNITS and len(BUY_UNITS) == len(set(BUY_UNITS))
        assert normalise(" pack ") == "Pack"

    def test_wording_and_size(self):
        assert (count_text(1, "Pack"), count_text(3, "Pack")) == ("1 Pack", "3 Packs")
        assert describe("Pack", 6, "ea") == "Pack (6 ea)" and fixed_size("Pack") is None

    def test_a_pack_is_a_real_unit_type_not_a_single_item(self):
        from utils.buy_unit import is_plain
        assert not is_plain("Pack")

