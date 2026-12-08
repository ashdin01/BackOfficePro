"""Validation and totals for market invoices sent from the phone."""
import math
import os
from datetime import datetime

import models.market_invoice as market_model
import models.purchase_order as po_model
import models.sales_daily as sales_model
import models.supplier as supplier_model
import controllers.settings_controller as settings_ctrl
from config.constants import CASH_SUPPLIER_CODE, DEFAULT_BUY_UNIT, PO_CHARGE_TYPE_OTHER
from utils.buy_unit import fixed_size, normalise
from utils.calculations import round_half_up

DuplicateInvoice = market_model.DuplicateInvoice

OUTPUT_DIR_SETTING = "market_output_dir"
TOTAL_TOLERANCE = 0.02      # dollars of rounding allowed before totals "differ"
MAX_LINES = 200
MAX_VALUE = 100_000


def unit_basis(unit) -> str:
    """Whether a product is bought and stocked by weight or by count."""
    return 'kg' if (unit or '').strip().lower() == 'kg' else 'ea'


def _sold(sales, barcode, basis):
    """Kilograms for a kg product, otherwise the number sold; None if unknown."""
    row = sales.get(barcode)
    if row is None:
        return None
    if basis == 'kg' and row['kg']:
        return row['kg']
    return round(row['units'], 3)


def get_reference_data() -> dict:
    data = market_model.get_reference_data()
    recent = sales_model.get_recent_sales()
    return {
        'sales_from': recent['from'],
        'sales_to':   recent['to'],
        'as_of': datetime.now().isoformat(timespec='minutes'),
        'sellers': [{'id': s['id'], 'name': s['name'], 'is_cash': s['code'] == CASH_SUPPLIER_CODE}
                    for s in data['sellers']],
        'vendor_names': po_model.get_vendor_names(),
        'order_suppliers': data['order_suppliers'],
        'open_orders': [{
            'po_id': o['id'], 'po_number': o['po_number'], 'status': o['status'],
            'supplier_id': o['supplier_id'], 'supplier_name': o['supplier_name'],
            'lines': [{'barcode': l['barcode'], 'description': l['description'],
                       'packs': l['ordered_qty'], 'pack_size': l['pack_qty'],
                       'buy_unit': l['buy_unit']} for l in o['lines']],
        } for o in data['open_orders']],
        'products': [{
            'barcode':     p['barcode'],
            'sold_7d':     _sold(recent['products'], p['barcode'], unit_basis(p['unit'])),
            'plu':         p['plu'] or '',
            'description': p['description'],
            'group':       p['group_name'] or '',
            'basis':       unit_basis(p['unit']),
            'sell_price':  p['sell_price'] or 0,
            'cost_price':  p['cost_price'] or 0,
            'tax_rate':    p['tax_rate'] or 0,
            'market':      bool(p['order_prep_include']),
            'carton_sku':  p['carton_sku'] or '',
            'supplier_id': p['supplier_id'] or 0,
            'buy_unit':    p['last_buy_unit'] or p['default_buy_unit'] or DEFAULT_BUY_UNIT,
            'carton_size': p['last_size'] or (p['pack_qty'] if (p['pack_qty'] or 1) != 1 else 0),
        } for p in data['products']],
    }


def _number(value, name, *, minimum=0.0, allow_minimum=False) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number")
    too_low = number < minimum if allow_minimum else number <= minimum
    if not math.isfinite(number) or too_low or number > MAX_VALUE:
        raise ValueError(f"{name} is out of range")
    return number


def _text(value, limit) -> str:
    return str(value or '').strip()[:limit]


def record_invoice(payload: dict) -> dict:
    """Check and book one invoice. Raises ValueError (or DuplicateInvoice)."""
    client_ref = _text(payload.get('client_ref'), 64)
    if len(client_ref) < 8:
        raise ValueError("client_ref is required")
    done = market_model.get_by_client_ref(client_ref)
    if done:    # a resend: answer before checking anything that may since have changed
        return {'po_number': done['po_number'], 'already_recorded': True}

    supplier = supplier_model.get_by_id(payload.get('supplier_id'))
    if not supplier:
        raise ValueError("Unknown seller")
    is_cash = supplier['code'] == CASH_SUPPLIER_CODE
    vendor_name = _text(payload.get('vendor_name'), 80) if is_cash else ''
    if is_cash and not vendor_name:
        raise ValueError("A cash purchase needs the seller's name")
    invoice_number = _text(payload.get('invoice_number'), 100)
    if not invoice_number and not is_cash:
        raise ValueError("Invoice number is required")

    raw_lines = payload.get('lines')
    if not isinstance(raw_lines, list) or not raw_lines or len(raw_lines) > MAX_LINES:
        raise ValueError("The invoice needs between 1 and 200 lines")
    if not all(isinstance(l, dict) for l in raw_lines):
        raise ValueError("Bad line")
    products = market_model.get_products({l['barcode'] for l in raw_lines if l.get('barcode')})

    lines, total = [], 0.0
    for raw in raw_lines:
        barcode = _text(raw.get('barcode'), 64) or None
        product = products.get(barcode)
        if barcode and not product:
            raise ValueError(f"Unknown or inactive product: {barcode}")
        name = product['description'] if product else _text(raw.get('description'), 100)
        if not name:
            raise ValueError("A new item needs a name")
        basis = unit_basis(product['unit']) if product else (
            'kg' if raw.get('basis') == 'kg' else 'ea')
        if product and raw.get('basis') not in (None, basis):
            raise ValueError(f"{name} is stocked by {basis}; refresh the product list")
        cartons = _number(raw.get('cartons'), f"{name}: cartons")
        buy_unit = normalise(raw['buy_unit']) if raw.get('buy_unit') else None
        size = (buy_unit and fixed_size(buy_unit)) or _number(
            raw.get('carton_size'), f"{name}: pack size")
        price = _number(raw.get('carton_price'), f"{name}: carton price", allow_minimum=True)
        new_sell = raw.get('new_sell')
        if new_sell is not None:
            new_sell = round(_number(new_sell, f"{name}: sell price"), 2)

        line_ex = round_half_up(cartons * price)
        tax = float(product['tax_rate'] or 0) if product else 0.0
        total += line_ex + round_half_up(line_ex * tax / 100)
        lines.append({'barcode': barcode, 'description': name, 'basis': basis,
                      'buy_unit': buy_unit, 'cartons': cartons, 'carton_size': size, 'carton_price': price,
                      'unit_cost': round(price / size, 4), 'new_sell': new_sell})

    charges = []
    for raw in payload.get('charges') or []:
        amount = _number(raw.get('amount'), "Charge amount", minimum=-MAX_VALUE)
        charges.append({
            'description':    _text(raw.get('description'), 100) or "Charge",
            'amount_inc_tax': round(amount, 2),
            'tax_rate':       _number(raw.get('tax_rate', 0), "Charge GST", allow_minimum=True),
            'charge_type':    raw.get('charge_type') or PO_CHARGE_TYPE_OTHER,
        })
        total += round(amount, 2)

    invoice_total = round(_number(payload.get('invoice_total'), "Invoice total",
                                  allow_minimum=True), 2)
    entered_total = round_half_up(total)
    reason = _text(payload.get('mismatch_reason'), 200)
    differs = abs(entered_total - invoice_total) > TOTAL_TOLERANCE + 1e-9
    if differs and not reason:
        raise ValueError(f"Lines add to ${entered_total:.2f} but the invoice total is "
                         f"${invoice_total:.2f}")

    return market_model.record({
        'client_ref': client_ref, 'supplier_id': supplier['id'], 'vendor_name': vendor_name,
        'invoice_number': invoice_number, 'invoice_total': invoice_total,
        'entered_total': entered_total, 'mismatch_reason': reason if differs else '',
        'po_id': payload.get('po_id') if isinstance(payload.get('po_id'), int) else None,
    }, lines, charges)


def send_orders(orders) -> list:
    """Draft purchase orders from the phone's shopping list.

    orders is [{supplier_id, lines: [{barcode, packs}]}]: the whole list each
    time, so items taken off it come off the drafts too. Raises ValueError.
    """
    if not isinstance(orders, list) or len(orders) > MAX_LINES:
        raise ValueError("'orders' must be a list")
    wanted = {}
    for order in orders:
        if not isinstance(order, dict) or not isinstance(order.get('lines'), list):
            raise ValueError("Bad order")
        supplier = supplier_model.get_by_id(order.get('supplier_id'))
        if not supplier or not supplier['active']:
            raise ValueError("Unknown supplier")
        if supplier['market_placeholder'] or supplier['code'] == CASH_SUPPLIER_CODE:
            raise ValueError(f"{supplier['name']} does not take orders")
        barcodes = {_text(l.get('barcode'), 64) for l in order['lines'] if isinstance(l, dict)}
        products = market_model.get_products(barcodes)
        for line in order['lines']:
            barcode = _text(line.get('barcode') if isinstance(line, dict) else '', 64)
            if barcode not in products:
                raise ValueError(f"Unknown or inactive product: {barcode}")
            packs = _number(line.get('packs'), f"{products[barcode]['description']}: quantity")
            items = wanted.setdefault(supplier['id'], {})
            items[barcode] = items.get(barcode, 0) + packs
    return market_model.sync_draft_orders(wanted)


def output_dir() -> str:
    configured = settings_ctrl.get_setting(OUTPUT_DIR_SETTING, '').strip()
    return configured or os.path.join(os.path.expanduser("~"), "Downloads")


def write_price_change_pdf(client_refs, now=None, out_dir=None) -> dict:
    """PDF of the sell prices changed on these invoices.

    Returns {'count', 'pdf'}; pdf is None when nothing changed. Raises
    ValueError if an invoice has not arrived yet, OSError if it can't be written.
    """
    if not isinstance(client_refs, list) or not client_refs or len(client_refs) > MAX_LINES:
        raise ValueError("client_refs must list the trip's invoices")
    refs = [str(r) for r in client_refs]
    missing = [r for r in refs if not market_model.get_by_client_ref(r)]
    if missing:
        raise ValueError(f"{len(missing)} invoice(s) have not been received yet")
    changes = market_model.get_price_changes(refs)
    if not changes:
        return {'count': 0, 'pdf': None}

    from utils.price_change_pdf import build_price_change_pdf
    now = now or datetime.now()
    out_dir = out_dir or output_dir()
    os.makedirs(out_dir, exist_ok=True)
    stem = f"PriceChanges_{now:%Y-%m-%d_%H%M}"
    path, n = os.path.join(out_dir, stem + ".pdf"), 2
    while os.path.exists(path):
        path, n = os.path.join(out_dir, f"{stem}_{n}.pdf"), n + 1
    build_price_change_pdf(path, changes, now,
                           store_name=settings_ctrl.get_setting("store_name", ''))
    return {'count': len(changes), 'pdf': path}
