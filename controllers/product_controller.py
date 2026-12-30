from utils.quantity import pack_size
from utils.dates import local_timestamp
import logging
import os
import re
import models.label_format as label_format_model
import models.product as product_model
import models.product_plu as product_plu_model
import models.product_queries as product_queries_model
import models.product_suppliers as ps_model
import models.stock_on_hand as soh_model
import models.barcode_alias as alias_model
import models.plu_barcode_map as plu_map_model
import models.product_selling_units as selling_units_model
import models.stock_movements as movements_model
import models.po_lines as po_lines_model
import models.group as group_model
import models.product_batches as product_batches_model
import models.sales_daily as sales_daily_model

_IMPORTED_SALE = re.compile(r"SALE-(\d{4}-\d{2}-\d{2})-")


def update_cost_price(barcode, cost) -> None:
    """Update the cost_price on the product master record."""
    product_model.update_cost_price(barcode, cost)


def get_selling_unit_master(barcode) -> dict | None:
    """
    If barcode is an active selling unit, return a dict with master_barcode,
    master_desc, label, unit_qty. Returns None if it is not a selling unit.
    """
    return selling_units_model.get_master(barcode)


def check_barcode_available(barcode) -> str | None:
    """Returns the description of the product using this barcode, or None if free."""
    return product_model.check_barcode_available(barcode)


def rename_barcode(old_bc, new_bc) -> None:
    """
    Rename a barcode across all referencing tables atomically.
    Raises ValueError if new_bc is already in use.
    Raises on DB error after rolling back.
    """
    product_model.rename_barcode(old_bc, new_bc)


def get_stock_on_order(barcode) -> float:
    """Returns total outstanding units across open POs for a barcode."""
    return po_lines_model.get_on_order_total(barcode)


def get_stock_on_order_totals() -> dict:
    """{barcode: outstanding units on open POs}."""
    return po_lines_model.get_on_order_totals()


def get_volume_sold(barcode) -> dict | None:
    """
    Weight sold in kg for a variable-weight product (last_week, two_weeks,
    this_month, ytd). Returns None if the product has no PLU mapping.
    """
    return sales_daily_model.get_weight_for_barcode(barcode)


def get_stock_on_order_detail(barcode) -> list[dict]:
    """Returns per-PO breakdown of outstanding units for a barcode."""
    return po_lines_model.get_on_order_detail(barcode)


def save_product(barcode, description, brand, plu, supplier_sku, pack_qty, pack_unit,
                 group_id, department_id, supplier_id, unit, sell_price, cost_price,
                 tax_rate, reorder_point, reorder_max, variable_weight, expected,
                 active, auto_reorder, product_suppliers, online_available=0,
                 online_notes='', order_prep_include=0, carton_sku='',
                 warehouse_order_include=0, tare_g=0, shelf_life_days=0,
                 date_type='best_before', label_format_id=None, ingredients='',
                 allergens='', country_of_origin='') -> None:
    """
    Save product fields and supplier associations.
    Raises ValueError on validation failure.
    Raises on DB error.
    """
    from utils.validators import positive_number, percentage
    if not description.strip():
        raise ValueError("Description is required.")
    positive_number(sell_price,   "Sell price")
    positive_number(cost_price,   "Cost price")
    percentage(tax_rate,          "Tax rate")
    positive_number(reorder_point, "Reorder point")
    positive_number(reorder_max,   "Reorder max")
    if int(tare_g) < 0:
        raise ValueError("Tare (g) cannot be negative.")
    if int(shelf_life_days) < 0:
        raise ValueError("Shelf life (days) cannot be negative.")
    if date_type not in ('best_before', 'use_by', 'packed_on', 'baked_on'):
        raise ValueError("Date type must be Best Before, Use By, Packed On or Baked On.")

    product_model.update(
        barcode=barcode,
        description=description,
        brand=brand,
        plu=plu,
        supplier_sku=supplier_sku,
        pack_qty=pack_qty,
        pack_unit=pack_unit,
        group_id=group_id,
        department_id=department_id,
        supplier_id=supplier_id,
        unit=unit,
        sell_price=sell_price,
        cost_price=cost_price,
        tax_rate=tax_rate,
        reorder_point=reorder_point,
        reorder_max=reorder_max,
        variable_weight=variable_weight,
        expected=expected,
        active=active,
        auto_reorder=auto_reorder,
        online_available=online_available,
        online_notes=online_notes,
        order_prep_include=order_prep_include,
        carton_sku=carton_sku,
        warehouse_order_include=warehouse_order_include,
        tare_g=int(tare_g),
        shelf_life_days=int(shelf_life_days),
        date_type=date_type,
        label_format_id=label_format_id,
        ingredients=(ingredients or '').strip(),
        allergens=(allergens or '').strip(),
        country_of_origin=(country_of_origin or '').strip(),
    )
    ps_model.save_for_barcode(barcode, product_suppliers)
    # Changing a part's price on its own page changes the selling unit too.
    if selling_units_model.get_price(barcode) not in (None, sell_price):
        selling_units_model.set_price(barcode, sell_price)


def get_label_formats() -> list[dict]:
    """Active label formats for the Product Detail label-size chooser."""
    return label_format_model.get_all()


def set_online_available(barcode: str, value: bool) -> None:
    product_model.set_online_available(barcode, int(value))


def set_warehouse_order_include(barcode: str, value: bool) -> None:
    product_model.set_warehouse_order_include(barcode, int(value))


def set_order_prep_include(barcode: str, value: bool) -> None:
    product_model.set_order_prep_include(barcode, int(value))


def get_product_suppliers(barcode, fallback_supplier_id=None,
                          fallback_sku='', fallback_pack_qty=1, fallback_pack_unit='EA') -> list[dict]:
    """
    Return supplier entries for a product as a list of dicts:
    {supplier_id, supplier_name, is_default, supplier_sku, pack_qty, pack_unit,
     last_cost}
    last_cost is the most recent cost (ex GST) actually paid/quoted to that
    supplier for this barcode, read from PO history — None when this
    supplier has never had a PO line for it (shown blank, not $0.00). It is
    informational only; there is nowhere to edit it here.
    Falls back to a single-entry list when the junction table has no rows and
    fallback_supplier_id is given (products not yet migrated to v14+).
    """
    last_cost = po_lines_model.get_last_cost_by_supplier(barcode)
    rows = ps_model.get_by_barcode(barcode)
    if rows:
        return [
            {'supplier_id':   r['supplier_id'],
             'supplier_name': r['supplier_name'],
             'is_default':    bool(r['is_default']),
             'supplier_sku':  r['supplier_sku'] or '',
             'pack_qty':      pack_size(r['pack_qty']),
             'pack_unit':     r['pack_unit'] or 'EA',
             'buy_unit':      r['buy_unit'],
             'last_cost':     last_cost.get(r['supplier_id'])}
            for r in rows
        ]
    if fallback_supplier_id:
        import models.supplier as _sup_model
        sup = _sup_model.get_by_id(fallback_supplier_id)
        name = sup['name'] if sup else '-- None --'
        return [{'supplier_id': fallback_supplier_id, 'supplier_name': name, 'is_default': True,
                 'supplier_sku': fallback_sku, 'pack_qty': fallback_pack_qty,
                 'pack_unit': fallback_pack_unit, 'buy_unit': 'Carton',
                 'last_cost': last_cost.get(fallback_supplier_id)}]
    return []


def get_movement_history(barcode, move_type=None) -> list[dict]:
    """
    Return stock movement rows for a product, newest first.
    Each row: (movement_type, quantity, reference, notes, created_at)
    Optionally filter by a specific movement_type string.
    """
    rows = [dict(r) for r in movements_model.get_by_barcode(barcode, move_type)]
    if move_type in (None, "ALL", "PRICE_CHANGE"):
        rows.extend(_price_change_rows(barcode))

    # Imported sales carry the sale date in their reference; created_at is only
    # when the file was imported. A day's sales sort after its other movements.
    sort_keys = {}
    for row in rows:
        sold = _IMPORTED_SALE.match(row["reference"] or "")
        if row["movement_type"] == "SALE" and sold:
            row["created_at"] = sold.group(1)
            sort_keys[id(row)] = f"{sold.group(1)} 23:59:59"
        else:
            sort_keys[id(row)] = local_timestamp(row["created_at"])
    rows.sort(key=lambda r: sort_keys[id(r)], reverse=True)
    return rows


def _price_change_rows(barcode) -> list[dict]:
    """Sell- and cost-price changes made by hand, from the audit log, shaped like
    zero-quantity PRICE_CHANGE movement rows so they interleave with stock
    movements. A cost change that arrives with a purchase order is not here: it
    is already a REVALUE movement."""
    import models.audit_log as audit_model

    def _money(v, places):
        try:
            text = f"{float(v):.{places}f}"
        except (TypeError, ValueError):
            return "—"
        if places > 2:                      # costs are kept to 4 places; show only what matters
            text = text.rstrip("0")
            text += "0" * (2 - len(text.split(".")[1]))
        return f"${text}"

    out = []
    for field, label, places in (("sell_price", "Sell price", 2), ("cost_price", "Cost price", 4)):
        for a in audit_model.get_field_history("product", barcode, field):
            out.append({
                "movement_type": "PRICE_CHANGE",
                "quantity": 0.0,
                "reference": "",
                "notes": f"{label} {_money(a['old_value'], places)} → {_money(a['new_value'], places)}"
                         + (f"  |  by {a['changed_by']}" if a["changed_by"] else ""),
                "created_at": a["changed_at"],
            })
    return out


def get_transaction(reference: str) -> dict | None:
    """
    Return the full POS transaction for a receipt reference — a SALE (the
    pos_sales header: sale_date, operator, payment_method, subtotal,
    gst_amount, total — totals are None for sales recorded before
    migrate_v70) or a REFUND (the pos_refunds header, including
    original_reference — the sale it refunds) — plus every line item across
    all products under that reference. The returned dict's 'transaction_type'
    key is 'SALE' or 'REFUND' so callers can render either without guessing.
    Returns None if the reference is unknown to both ledgers (e.g. a
    pre-pos_sales-ledger import, or a non-POS reference such as a PO receipt).
    """
    header = soh_model.get_sale_header(reference)
    if header is not None:
        header['transaction_type'] = 'SALE'
        header['items'] = movements_model.get_by_reference(reference, 'SALE')
        return header

    header = soh_model.get_refund_header(reference)
    if header is not None:
        header['transaction_type'] = 'REFUND'
        header['items'] = movements_model.get_by_reference(reference, 'RETURN')
        return header

    return None


def generate_receipt_pdf(reference: str, output_path=None) -> str:
    """
    Render a printable reprint of a POS sale or refund receipt (see
    get_transaction) to a PDF and return the path written. Raises ValueError
    if the reference has no pos_sales or pos_refunds record (unknown
    reference, or a pre-migration/backfilled sale that was never posted
    through the POS-sale API).
    """
    import models.settings as settings_model
    from utils.receipt_pdf import render_receipt_pdf

    txn = get_transaction(reference)
    if txn is None:
        raise ValueError(f"No transaction record found for reference {reference!r}")

    store_info = {
        'store_name':    settings_model.get_setting('store_name',    'My Store'),
        'store_address': settings_model.get_setting('store_address', ''),
        'store_phone':   settings_model.get_setting('store_phone',   ''),
        'store_abn':     settings_model.get_setting('store_abn',     ''),
    }
    return render_receipt_pdf(reference, txn, store_info, output_path)


def get_all_plu_products() -> list[dict]:
    """All products that have a PLU assigned, ordered by PLU numerically then barcode."""
    return product_plu_model.get_all_plu()


def get_duplicate_plu_groups() -> list[dict]:
    """
    Returns a list of dicts for every product sharing a PLU with at least one other product.
    Rows are grouped by PLU; within a group products are sorted by active desc then barcode.
    """
    return product_plu_model.get_duplicate_plu_groups()


def get_plu_map_conflicts() -> list[dict]:
    """
    Barcodes where plu_barcode_map.plu differs from products.plu.
    Returns list of dicts with keys: map_plu, barcode, prod_plu, description.
    """
    return product_plu_model.get_plu_map_conflicts()


def set_product_plu(barcode, new_plu) -> None:
    """
    Assign a PLU to a product. new_plu may be a string or int; pass '' or None to clear.
    Raises ValueError if new_plu is already used by a different product.
    """
    product_plu_model.set_plu(barcode, new_plu)


def delete_plu_map_entry(plu) -> None:
    """Delete a single plu_barcode_map row by PLU number (leaves the product record untouched)."""
    plu_map_model.delete(plu)


def sync_plu_map(barcode, plu) -> None:
    """
    Upsert plu_barcode_map so the map entry matches the products.plu value.
    Pass plu=None or '' to remove the map entry.
    """
    plu_map_model.sync(barcode, plu)


def get_selling_units(master_barcode) -> list[dict]:
    """All selling units for a product, ordered by unit_qty. Returns list of dicts."""
    return selling_units_model.get_by_master(master_barcode)


def get_selling_unit_by_id(su_id) -> dict | None:
    """Single selling unit row as a dict, or None."""
    return selling_units_model.get_by_id(su_id)


def find_product_to_link(master_barcode, barcode, plu) -> dict | None:
    """The existing product a new selling unit refers to, by barcode else PLU."""
    if not barcode and str(plu or '').isdigit():
        barcode = plu_map_model.find_barcode_by_plu(int(plu))
    if not barcode or barcode == master_barcode:
        return None
    row = product_model.get_by_barcode(barcode)
    return dict(row) if row else None


def add_selling_unit(master_barcode, barcode, plu, label, unit_qty, sell_price,
                     packaging_cost=0, cost_note='') -> None:
    """Insert a new selling unit row."""
    if not barcode:
        # Sales are matched to a selling unit through its barcode, so take the
        # barcode of the existing product that owns this PLU.
        found = find_product_to_link(master_barcode, '', plu)
        barcode = found['barcode'] if found else None
    if barcode == master_barcode:
        raise ValueError("A product cannot be a selling unit of itself")
    selling_units_model.add(master_barcode, barcode, plu, label, unit_qty, sell_price,
                            packaging_cost, cost_note)
    _price_linked_product(barcode, sell_price)


def get_selling_unit_costing(barcode) -> dict | None:
    return selling_units_model.get_costing(barcode)


def _price_linked_product(barcode, sell_price) -> None:
    """A selling unit that is also a product (a half, say) charges the price set
    on the selling unit, so the product's own price follows it."""
    if barcode and sell_price and sell_price > 0:
        product_model.update_sell_price(barcode, sell_price)


def get_selling_unit_costings() -> dict:
    return selling_units_model.get_all_costings()


def update_selling_unit(su_id, label, unit_qty, plu, barcode, sell_price,
                        packaging_cost=0, cost_note='') -> None:
    """Update label, qty, PLU, barcode and price on a selling unit row."""
    selling_units_model.update(su_id, label, unit_qty, plu, barcode, sell_price,
                               packaging_cost, cost_note)
    _price_linked_product(barcode, sell_price)


def delete_selling_unit(su_id) -> None:
    """Delete a selling unit row by id."""
    selling_units_model.delete(su_id)


def get_recent_adjustments(limit=100) -> list[dict]:
    """
    Return the most recent non-sale/receipt stock movements across all products.
    Each row: (created_at, barcode, description, movement_type, quantity, reference, notes)
    """
    return movements_model.get_recent_adjustments(limit)


# ── GP calculation ────────────────────────────────────────────────────────────

def calculate_gross_profit(sell_price, cost_price, tax_rate) -> float | None:
    """Return gross profit as a percentage of sell price, or None if sell_price is zero."""
    from utils.calculations import gross_profit_pct
    return gross_profit_pct(sell_price, cost_price, tax_rate)


# ── Product image helpers ─────────────────────────────────────────────────────

def find_product_image(barcode) -> str | None:
    """Return the path to an existing product image file, or None."""
    from config.settings import DATA_DIR
    img_dir = os.path.join(DATA_DIR, 'images')
    for ext in ('jpg', 'jpeg', 'png', 'webp'):
        p = os.path.join(img_dir, f"{barcode}.{ext}")
        if os.path.exists(p):
            return p
    return None


def prepare_image_destination(barcode) -> str:
    """
    Create the images directory, remove any alternate-extension copies of the
    product image, and return the canonical .jpg destination path.
    """
    from config.settings import DATA_DIR
    img_dir = os.path.join(DATA_DIR, 'images')
    os.makedirs(img_dir, exist_ok=True)
    for ext in ('jpeg', 'png', 'webp', 'bmp'):
        old = os.path.join(img_dir, f"{barcode}.{ext}")
        if os.path.exists(old):
            os.remove(old)
    return os.path.join(img_dir, f"{barcode}.jpg")


def delete_product_image(barcode) -> None:
    """Delete the product image file if one exists."""
    path = find_product_image(barcode)
    if path:
        os.remove(path)


# ── Product model wrappers ────────────────────────────────────────────────────

def get_all_products(active_only=True, include_nonzero_inactive=False) -> list[dict]:
    return product_model.get_all(active_only=active_only,
                                 include_nonzero_inactive=include_nonzero_inactive)


def get_product_by_barcode(barcode) -> dict | None:
    product = product_model.get_by_barcode(barcode)
    if product is None:
        # A weigh-and-label barcode has the PLU embedded, not a product barcode.
        resolved = _product_from_scale_label(barcode)
        if resolved:
            product = product_model.get_by_barcode(resolved['barcode'])
    return product


def _product_from_scale_label(barcode) -> dict | None:
    """POS-display product for a scale-label barcode, plus the embedded
    'scale_label' {'weight_kg', 'price'}; None if it isn't one or the PLU is unknown."""
    from models.barcode import decode_scale_label
    label = decode_scale_label(str(barcode))
    if not label:
        return None
    product = get_product_by_plu(label['plu'])
    if not product:
        return None
    product = dict(product)
    product['scale_label'] = {'weight_kg': label['weight_kg'], 'price': label['price']}
    return product


def get_products_by_barcodes(barcodes) -> list[dict]:
    return product_model.get_by_barcodes(barcodes)


def get_supplier_overrides_for_barcodes(barcodes, supplier_id) -> dict:
    """{barcode: {supplier_sku, pack_qty, pack_unit}} for one supplier — the
    per-supplier SKU/pack size that should be shown on a PO for that
    supplier, rather than the product's default supplier's values."""
    return ps_model.get_map_for_barcodes(barcodes, supplier_id)


def add_product(barcode, description, department_id, supplier_id=None, unit='ea',
                sell_price=0, cost_price=0, tax_rate=0, reorder_point=0,
                reorder_max=0, variable_weight=0, expected=1, brand='',
                plu='', supplier_sku='', base_sku='', pack_qty=1, pack_unit='ea',
                group_id=None) -> None:
    from utils.validators import positive_number, percentage
    if not str(description).strip():
        raise ValueError("Description is required.")
    positive_number(sell_price,   "Sell price")
    positive_number(cost_price,   "Cost price")
    percentage(tax_rate,          "Tax rate")
    positive_number(reorder_point, "Reorder point")
    positive_number(reorder_max,   "Reorder max")
    product_model.create(barcode, description, department_id, supplier_id=supplier_id,
                      unit=unit, sell_price=sell_price, cost_price=cost_price,
                      tax_rate=tax_rate, reorder_point=reorder_point,
                      reorder_max=reorder_max, variable_weight=variable_weight,
                      expected=expected, brand=brand, plu=plu,
                      supplier_sku=supplier_sku, base_sku=base_sku,
                      pack_qty=pack_qty, pack_unit=pack_unit, group_id=group_id)
    if supplier_id:
        # PO pickers find products through product_suppliers, so a product
        # added with a supplier must be linked here — not only on first edit.
        ps_model.save_for_barcode(barcode, [{
            'supplier_id':  supplier_id,
            'is_default':   True,
            'supplier_sku': supplier_sku,
            'pack_qty':     pack_qty,
            'pack_unit':    pack_unit,
        }])


def search_products(term, active_only=True, limit=None, offset=0) -> list[dict]:
    return product_model.search(term, active_only=active_only, limit=limit, offset=offset)


# ── Stock on hand wrappers ────────────────────────────────────────────────────

def get_soh_by_barcode(barcode) -> dict | None:
    return soh_model.get_by_barcode(barcode)


def get_soh_by_barcodes(barcodes) -> list[dict]:
    return soh_model.get_by_barcodes(barcodes)


def adjust_soh(barcode, quantity, movement_type, reference='', notes='', created_by='') -> None:
    soh_model.adjust(barcode, quantity, movement_type,
                     reference=reference, notes=notes, created_by=created_by)


def set_soh(barcode, new_qty, expected_qty=None, reference='', notes='', created_by=''):
    """Set SOH to an absolute quantity; returns (old, new, delta). May raise
    soh_model.StockChanged when expected_qty is stale."""
    return soh_model.set_soh(barcode, new_qty, expected_qty=expected_qty,
                             reference=reference, notes=notes, created_by=created_by)


def get_stock_info(barcode) -> dict | None:
    """Mobile stock-check view of a product: SOH, on-order, default supplier,
    cost inc GST, sell price. Resolves aliases and scale labels; None if unknown
    or inactive."""
    from models.barcode_alias import resolve as _resolve
    from utils.calculations import amount_inc_from_ex
    product = get_product_by_barcode(_resolve(barcode))
    if not product or not product['active']:
        return None
    bc = product['barcode']
    soh = soh_model.get_by_barcode(bc)
    links = ps_model.get_by_barcode(bc)
    default = next((l for l in links if l['is_default']), None) or (links[0] if links else None)
    tax = product['tax_rate'] or 0
    return {
        'barcode':         bc,
        'description':     product['description'],
        'unit':            product['unit'],
        'soh_qty':         soh['quantity'] if soh else 0,
        'on_order_qty':    po_lines_model.get_on_order_total(bc),
        'default_supplier': default['supplier_name'] if default else None,
        'cost_ex_gst':     product['cost_price'] or 0,
        'cost_inc_gst':    round(amount_inc_from_ex(product['cost_price'] or 0, tax), 4),
        'sell_price':      product['sell_price'] or 0,
        'tax_rate':        tax,
        'plu':             product['plu'] if 'plu' in product.keys() else None,
        'track_use_by':    bool(product['group_id'] and group_model.tracks_use_by(product['group_id'])),
        'use_by_batches':  [
            {'id': b['id'], 'use_by_date': b['use_by_date'], 'qty': b['qty_received']}
            for b in product_batches_model.get_open_batches(bc)],
    }


# ── Barcode alias wrappers ────────────────────────────────────────────────────

def get_aliases(master_barcode) -> list[dict]:
    return alias_model.get_aliases(master_barcode)


def add_alias(alias_barcode, master_barcode, description='') -> None:
    """Add an alternate barcode. Raises ValueError naming the conflict if the
    barcode is already in use (as a product, alias or selling-unit barcode)."""
    from database.connection import db_conn
    with db_conn() as conn:
        row = conn.execute(
            "SELECT p.barcode, p.description FROM products p WHERE p.barcode = ?",
            (alias_barcode,)).fetchone()
        if row:
            raise ValueError(f"{alias_barcode} is already a product: {row['description']}.")
        row = conn.execute(
            "SELECT a.master_barcode, p.description FROM barcode_aliases a "
            "LEFT JOIN products p ON p.barcode = a.master_barcode "
            "WHERE a.alias_barcode = ?", (alias_barcode,)).fetchone()
        if row:
            raise ValueError(
                f"{alias_barcode} is already an alternate barcode of "
                f"{row['master_barcode']} ({row['description'] or 'unknown product'}).")
        row = conn.execute(
            "SELECT master_barcode FROM product_selling_units WHERE barcode = ?",
            (alias_barcode,)).fetchone()
        if row:
            raise ValueError(
                f"{alias_barcode} is already a selling-unit barcode of {row['master_barcode']}.")
    alias_model.add(alias_barcode, master_barcode, description)


def find_merge_target(text):
    """Resolve a barcode, alias or PLU typed by the user to a product row (or None)."""
    from models import product_merge
    return product_merge.resolve_target(text)


def preview_merge(dup_barcode, keeper_barcode) -> dict:
    from models import product_merge
    return product_merge.preview(dup_barcode, keeper_barcode)


def merge_products(dup_barcode, keeper_barcode) -> None:
    """Merge a duplicate product into the keeper after a verified backup.
    The keeper's price and description are kept. Raises ValueError if refused,
    PermissionError unless an admin is logged in."""
    from controllers import backup_controller
    from models import product_merge
    from utils.role_access import current_user_is_admin
    if not current_user_is_admin():
        raise PermissionError("Only an admin can merge products.")
    product_merge.preview(dup_barcode, keeper_barcode)   # refuse before backing up
    backup_controller.pre_merge_backup()
    product_merge.merge(dup_barcode, keeper_barcode)


def delete_alias(alias_id) -> None:
    alias_model.delete(alias_id)


def get_all_for_pos(limit=200, offset=0) -> list[dict]:
    """Product list with POS-specific fields for cache sync."""
    return product_queries_model.get_all_for_pos(limit, offset)


def get_product_by_plu(plu: int) -> dict | None:
    """
    Look up a product by PLU for POS.
    Tries: plu_barcode_map → products.plu column → product_selling_units.plu column.
    Returns a POS-display dict or None.
    """
    barcode = plu_map_model.find_barcode_by_plu(plu)
    if not barcode:
        barcode = product_plu_model.find_barcode_by_plu(str(plu))
    if not barcode:
        su_barcode = selling_units_model.find_barcode_by_plu(str(plu))
        if su_barcode:
            return get_product_for_pos(su_barcode)
    if not barcode:
        return None
    return product_queries_model.get_with_soh(barcode)


def get_product_for_pos(barcode: str) -> dict | None:
    """
    Get a product with SOH for POS, with selling unit support. Returns dict or None.
    Resolves barcode aliases internally.
    """
    from models.barcode_alias import resolve as _resolve
    resolved = _resolve(barcode)

    row = product_queries_model.get_with_soh(resolved)
    if row:
        return row

    su = selling_units_model.get_for_pos(resolved)
    if su:
        unit_qty = su['unit_qty'] or 0
        soh_in_units = int(su['master_soh'] // unit_qty) if unit_qty > 0 else 0
        return {
            'barcode':        resolved,
            'master_barcode': su['master_barcode'],
            'plu':            su['su_plu'] or su['plu'] or '',
            'description':    su['label'],
            'sell_price':     su['sell_price'],
            'cost_price':     su['cost_price'],
            'tax_rate':       su['tax_rate'],
            'unit':           su['unit'],
            'brand':          su['brand'],
            'dept_name':      su['dept_name'],
            'unit_qty':       su['unit_qty'],
            'soh_qty':        soh_in_units,
        }
    return _product_from_scale_label(barcode)
