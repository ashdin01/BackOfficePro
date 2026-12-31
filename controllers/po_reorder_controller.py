"""Reorder recommendation and demand-forecast logic for purchase orders."""
from utils.quantity import pack_size, as_qty
import math
from datetime import date, timedelta
import models.season as season_model
import models.po_lines as lines_model
import models.sales_daily as sales_daily_model
import models.product_queries as product_queries_model
import models.supplier as supplier_model
import models.stock_movements as stock_movements_model

SAFETY_DAYS  = 2   # 1.5 days of buffer, rounded up
SALES_WINDOW = 28

# Write-offs with this reason count as consumption for demand forecasting —
# staff meals/feeding still represents real product movement out the door.
CI_WRITEOFF_TYPE = 'CI - Consumed Instore (Staff feeding/meals)'


def get_reorder_recommendations(supplier_id) -> list[dict]:
    """
    Products linked to supplier_id whose effective stock (SOH + on open POs)
    has fallen below their reorder point (the minimum). Negative SOH counts as
    zero here; the stored figure is not changed. Stock sitting exactly
    at the minimum is not yet a trigger — only once it drops below.
    Returns dicts with barcode, description, reorder_point, reorder_max,
    cost_price, on_hand, on_order, effective_stock, pack_qty, pack_unit, supplier_sku.
    """
    candidates = product_queries_model.get_reorder_candidates(supplier_id)
    if not candidates:
        return []
    on_order = lines_model.get_on_order_units([r['barcode'] for r in candidates])
    result = []
    for r in candidates:
        on_order_qty    = on_order.get(r['barcode'], 0.0)
        effective_stock = max(0.0, float(r['on_hand'])) + on_order_qty
        if effective_stock < float(r['reorder_point']):
            d = dict(r)
            d['on_order']        = on_order_qty
            d['effective_stock'] = effective_stock
            result.append(d)
    return result


def get_auto_reorder_items(supplier_id) -> list[dict]:
    """Products flagged auto_reorder = 1 for this supplier."""
    return product_queries_model.get_auto_reorder_items(supplier_id)


def get_items_for_supplier(supplier_id=None, search_term='') -> list[dict]:
    """
    Return active products for the item lookup dialog.
    If supplier_id is given, return all products linked to that supplier via
    product_suppliers (not just those whose default supplier matches).
    Rows include: supplier_name, barcode, description, pack_qty, pack_unit,
    cost_price, supplier_sku.
    search_term applies the same multi-word search as the main Products
    window — see models.product_queries.get_items_for_supplier.
    """
    return product_queries_model.get_items_for_supplier(supplier_id, search_term)


def get_sales_for_barcode(barcode) -> dict | None:
    """
    Return a dict of sales totals (last_week, two_weeks, this_month, ytd)
    by looking up the product's PLU in the plu_barcode_map and aggregating sales_daily.
    Returns None if no PLU mapping exists.
    """
    return sales_daily_model.get_sales_for_barcode(barcode)


def get_sales_for_barcode_range(barcode, date_from, date_to) -> int | None:
    """
    Return total sales quantity for barcode between date_from and date_to (inclusive).
    Returns None if no PLU mapping exists, otherwise an int.
    """
    return sales_daily_model.get_sales_for_barcode_range(barcode, date_from, date_to)


def get_sales_for_barcodes_range(barcodes, date_from, date_to) -> dict:
    """
    Bulk version of get_sales_for_barcode_range.
    Returns {barcode: int|None} — None means no PLU mapping exists.
    """
    return sales_daily_model.get_sales_for_barcodes_range(barcodes, date_from, date_to)


def get_received_line_count(po_id) -> int:
    """Number of po_lines with at least one unit received."""
    return lines_model.get_received_count(po_id)


def _days_to_next_delivery(delivery_days_str, from_date=None) -> tuple[int, date]:
    """
    Given a comma-separated delivery day string ('MON,THU'), return
    (days_ahead, next_delivery_date) for the next upcoming delivery.
    Never returns 0 — if delivery is today, returns 7 (next week).
    """
    if from_date is None:
        from_date = date.today()
    days_map = {'MON': 0, 'TUE': 1, 'WED': 2, 'THU': 3, 'FRI': 4, 'SAT': 5, 'SUN': 6}
    codes    = [d.strip().upper() for d in delivery_days_str.split(',') if d.strip()]
    weekdays = [days_map[d] for d in codes if d in days_map]
    if not weekdays:
        return 3, from_date + timedelta(days=3)
    today_wd = from_date.weekday()
    min_days = min(((dw - today_wd) % 7) or 7 for dw in weekdays)
    return min_days, from_date + timedelta(days=min_days)


def get_milk_order_recommendations(supplier_id) -> list[dict]:
    """
    Return demand-forecast order quantities for Dairy/Milk products linked to
    supplier_id.  Requires delivery_days to be set on the supplier; returns []
    if not configured (caller falls back to standard reorder logic).

    Stock ordered now arrives at the next delivery and must last until the
    delivery after that (the order isn't topped up again until then). Stock
    on hand today also keeps selling down between now and that arrival, so
    it's projected forward to the delivery date before being credited
    against the cover requirement.

    Algorithm per product:
        avg_daily         = (units sold + CI write-offs, last SALES_WINDOW days) / SALES_WINDOW
        cover_days        = days_between(next_delivery, following_delivery) + SAFETY_DAYS
        effective_stock   = max(0, SOH) + on_order
        projected_stock   = effective_stock - avg_daily * days_ahead  (sold down before arrival)
        forecast_target   = avg_daily * cover_days
        target            = max(forecast_target, MIN)   (MIN = product reorder_point)
        needed_units      = max(0, target - projected_stock)
        cartons           = ceil(needed_units / pack_qty)  (0 = no line)

    The MIN floor stops the order decaying to nothing as avg_daily falls.
    For the MIN top-up, projected stock is clamped at 0 (stock can't be
    negative); the forecast path uses the unclamped figure as before.
    There is no forced 1-carton minimum — use the product's on-reorder flag
    for that.
    """
    delivery_days = supplier_model.get_delivery_days(supplier_id)
    if not delivery_days:
        return []

    days_ahead, next_delivery = _days_to_next_delivery(delivery_days)
    days_between, following_delivery = _days_to_next_delivery(delivery_days, from_date=next_delivery)
    cover_days   = days_between + SAFETY_DAYS
    today        = date.today()
    window_start = today - timedelta(days=SALES_WINDOW)

    products = product_queries_model.get_milk_products(supplier_id)
    if not products:
        return []

    milk_on_order  = lines_model.get_on_order_units([p['barcode'] for p in products])
    barcodes       = [p['barcode'] for p in products]
    sales_map = sales_daily_model.get_sales_for_barcodes_range(barcodes, window_start, today)

    ci_writeoffs = stock_movements_model.get_writeoff_qty_for_barcodes_range(
        barcodes, window_start, today, CI_WRITEOFF_TYPE
    )

    recs = []
    for p in products:
        plu_qty         = float(sales_map.get(p['barcode']) or 0)
        ci_qty          = ci_writeoffs.get(p['barcode'], 0.0)
        total_sales     = plu_qty + ci_qty
        avg_daily       = total_sales / SALES_WINDOW
        on_hand         = max(0.0, float(p['on_hand']))   # clamp here only, not in the DB
        on_order        = milk_on_order.get(p['barcode'], 0.0)
        effective_stock = on_hand + on_order
        projected_stock = effective_stock - avg_daily * days_ahead
        reorder_min     = float(p.get('reorder_point') or 0)
        forecast_units  = max(0.0, avg_daily * cover_days - projected_stock)
        min_units       = max(0.0, reorder_min - max(0.0, projected_stock))
        needed_units    = max(forecast_units, min_units)
        floor_applied   = min_units > forecast_units
        pack_qty        = pack_size(p['pack_qty'])
        cartons         = math.ceil(needed_units / pack_qty - 1e-9)
        if cartons <= 0:
            continue
        recs.append({
            'barcode':          p['barcode'],
            'description':      p['description'],
            'cost_price':       p['cost_price'],
            'pack_qty':         pack_qty,
            'pack_unit':        p['pack_unit'],
            'on_hand':          on_hand,
            'on_order':         on_order,
            'effective_stock':  effective_stock,
            'projected_stock':  round(projected_stock, 1),
            'supplier_sku':     p['supplier_sku'],
            'cartons':          cartons,
            'avg_daily':        round(avg_daily, 1),
            'cover_days':       cover_days,
            'days_to_delivery': days_ahead,
            'next_delivery':    next_delivery,
            'following_delivery': following_delivery,
            'has_sales_data':   total_sales > 0,
            'reorder_min':      reorder_min,
            'floor_applied':    floor_applied,
        })
    return recs


def cartons_needed(reorder_qty, pack_qty) -> int:
    pack_qty = pack_qty if pack_qty and pack_qty > 0 else 1
    return max(1, math.ceil(reorder_qty / pack_qty))


def calc_order_units(reorder_max, reorder_qty, on_hand) -> int:
    reorder_max = reorder_max or 0
    on_hand = on_hand or 0
    if reorder_max > 0:
        needed = reorder_max - on_hand
        return max(1, int(needed))
    return max(1, int(reorder_qty or 1))


def carton_note(pack_qty, pack_unit, barcode) -> str:
    pack_qty = pack_qty if pack_qty and pack_qty > 0 else 1
    return f"{pack_qty} × {pack_unit}  |  barcode: {barcode}"


def _milk_barcodes(supplier_id) -> set:
    """
    Barcodes the milk forecast governs for this supplier, including any it
    orders nothing for. Empty if the supplier has no delivery days.
    """
    if not supplier_model.get_delivery_days(supplier_id):
        return set()
    return {p['barcode'] for p in product_queries_model.get_milk_products(supplier_id)}


def _add_milk_line(po_id, r):
    """Add one milk forecast recommendation to the PO, with its working as a note."""
    nd            = r['next_delivery']
    fd            = r['following_delivery']
    delivery_str  = f"{nd.strftime('%a')} {nd.day} {nd.strftime('%b')}"
    following_str = f"{fd.strftime('%a')} {fd.day} {fd.strftime('%b')}"
    on_order_str  = f"  |  On order: {int(r['on_order'])}" if r['on_order'] > 0 else ""
    note = (
        f"🥛 Milk forecast: avg {r['avg_daily']}/day × {r['cover_days']} days "
        f"(delivery {delivery_str}, covering to {following_str} + {SAFETY_DAYS} day buffer)"
        f"  |  SOH: {as_qty(r['on_hand'])}{on_order_str}"
        f"  |  Projected at delivery: {r['projected_stock']}"
        f"  |  {r['pack_qty']} × {r['pack_unit']}"
    )
    if r['floor_applied']:
        note += f"  |  Min floor: topped up to min {int(r['reorder_min'])}"
    if not r['has_sales_data']:
        note += "  ⚠ no sales history"
    lines_model.add(
        po_id=po_id, barcode=r['barcode'], description=r['description'],
        ordered_qty=r['cartons'], unit_cost=r['cost_price'],
        notes=note, pack_qty=r['pack_qty'],
    )


def auto_populate_po_lines(po_id, supplier_id) -> str:
    """
    Populate a new PO with milk-forecast, reorder-point, and auto-reorder lines.
    Returns a banner text string summarising what was added.
    """
    banner_parts = []

    # Milk demand forecast
    milk_recs     = get_milk_order_recommendations(supplier_id)
    # Milk products are governed by the milk logic even when it orders
    # nothing for them — keep them out of the standard reorder pass.
    milk_barcodes = _milk_barcodes(supplier_id)
    if milk_recs:
        first          = milk_recs[0]
        nd             = first['next_delivery']
        delivery_str   = f"{nd.strftime('%a')} {nd.day} {nd.strftime('%b')}"
        fd             = first['following_delivery']
        following_str  = f"{fd.strftime('%a')} {fd.day} {fd.strftime('%b')}"
        for r in milk_recs:
            _add_milk_line(po_id, r)
            milk_barcodes.add(r['barcode'])
        floor_n = sum(1 for r in milk_recs if r['floor_applied'])
        banner_parts.append(
            f"🥛 {len(milk_recs)} milk line(s) — arriving {delivery_str}, covering to "
            f"{following_str} + {SAFETY_DAYS} day buffer"
            + (f" ({floor_n} topped up to min)" if floor_n else "")
        )

    # Standard reorder points (skip milk products already added)
    recs = [r for r in get_reorder_recommendations(supplier_id) if r['barcode'] not in milk_barcodes]
    for r in recs:
        pack_qty  = pack_size(r['pack_qty'])
        pack_unit = r['pack_unit'] or 'EA'
        order_units = calc_order_units(r['reorder_max'], 0, r['effective_stock'])
        lines_model.add(
            po_id=po_id, barcode=r['barcode'], description=r['description'],
            ordered_qty=cartons_needed(order_units, pack_qty), unit_cost=r['cost_price'],
            notes=carton_note(pack_qty, pack_unit, r['barcode']), pack_qty=pack_qty,
        )
    if recs:
        banner_parts.append(f"💡 {len(recs)} reorder line(s) from reorder points")

    # Auto-reorder items not yet on this PO
    existing_barcodes = {l['barcode'] for l in lines_model.get_by_po(po_id)}
    auto_added = 0
    for ar in get_auto_reorder_items(supplier_id):
        if ar['barcode'] in existing_barcodes:
            continue
        auto_pack_qty = pack_size(ar['pack_qty'])
        lines_model.add(
            po_id=po_id, barcode=ar['barcode'], description=ar['description'],
            ordered_qty=1, unit_cost=ar['cost_price'],
            notes=carton_note(auto_pack_qty, ar['pack_unit'], ar['barcode']),
            pack_qty=auto_pack_qty,
        )
        auto_added += 1
    if auto_added:
        banner_parts.append(f"{auto_added} on-reorder item(s) at 1 pack")

    if not banner_parts:
        return "✓ All stock levels are above reorder points for this supplier."
    return "  |  ".join(banner_parts)


def reload_reorder_recommendations(po_id, supplier_id) -> int | None:
    """
    Add new reorder recommendations to an existing PO. Milk products come from
    the milk forecast, not min/max, as on the first fill.
    Returns None if nothing needs ordering, 0 if all are already on the PO,
    or the positive count of lines added.
    """
    milk_recs     = get_milk_order_recommendations(supplier_id)
    milk_barcodes = _milk_barcodes(supplier_id)
    recs = [r for r in get_reorder_recommendations(supplier_id) if r['barcode'] not in milk_barcodes]
    if not recs and not milk_recs:
        return None
    existing  = {l['barcode'] for l in lines_model.get_by_po(po_id)}
    new_recs  = [r for r in recs if r['barcode'] not in existing]
    new_milk  = [r for r in milk_recs if r['barcode'] not in existing]
    if not new_recs and not new_milk:
        return 0
    for r in new_milk:
        _add_milk_line(po_id, r)
    for r in new_recs:
        pack_qty  = pack_size(r['pack_qty'])
        pack_unit = r['pack_unit'] or 'EA'
        order_units = calc_order_units(r['reorder_max'], 0, r['effective_stock'])
        lines_model.add(
            po_id=po_id, barcode=r['barcode'], description=r['description'],
            ordered_qty=cartons_needed(order_units, pack_qty), unit_cost=r['cost_price'],
            notes=carton_note(pack_qty, pack_unit, r['barcode']), pack_qty=pack_qty,
        )
    return len(new_recs) + len(new_milk)


def lookup_product_for_po(barcode, po_id, supplier_id, unit_mode) -> dict | None:
    """
    Validate a barcode for addition to a PO line and calculate a suggested quantity.

    Returns a dict with product info on success, or None if the barcode is not found.
    Raises ValueError with a structured code on validation failures:
      'already_on_po:{line_num}:{description}' — product is already on this PO
      'not_linked:{supplier_name}'              — product is not linked to the PO supplier
    """
    import models.product as product_model
    import models.product_suppliers as ps_model
    import models.stock_on_hand as stock_model

    existing_lines = lines_model.get_by_po(po_id)
    for line_num, existing in enumerate(existing_lines, start=1):
        if existing['barcode'] == barcode:
            raise ValueError(f"already_on_po:{line_num}:{existing['description']}")

    product = product_model.get_by_barcode(barcode)
    if not product:
        return None

    supplier_link = None
    if supplier_id:
        supplier_rows = ps_model.get_by_barcode(barcode)
        supplier_link = next((r for r in supplier_rows if r['supplier_id'] == supplier_id), None)
        if supplier_link is None:
            sup     = supplier_model.get_by_id(supplier_id)
            po_name = sup['name'] if sup else "Unknown"
            raise ValueError(f"not_linked:{po_name}")

    soh          = stock_model.get_by_barcode(barcode)
    on_hand      = as_qty(soh['quantity']) if soh else 0
    season       = season_model.get_current([product['barcode']]).get(product['barcode'])
    reorder_max  = int((season['max_qty'] if season else product['reorder_max']) or 0)
    # Prefer this supplier's own SKU/pack size over the product's default —
    # a product can be linked to multiple suppliers with different codes
    # and pack sizes (e.g. a case of 12 from one, a case of 6 from another).
    if supplier_link:
        pack_qty     = pack_size(supplier_link['pack_qty'])
        pack_unit    = supplier_link['pack_unit'] or 'EA'
        buy_unit     = supplier_link['buy_unit']
        supplier_sku = supplier_link['supplier_sku'] or ''
    else:
        pack_qty     = pack_size(product['pack_qty'])
        pack_unit    = product['pack_unit'] or 'EA'
        buy_unit     = 'Carton'
        supplier_sku = product['supplier_sku'] or ''
    reorder_point = int(season['min_qty'] if season else product['reorder_point'])

    if unit_mode:
        suggested_qty = 1
    else:
        order_units   = max(1, reorder_max - max(0, on_hand)) if reorder_max > 0 else pack_qty
        suggested_qty = max(1, math.ceil(order_units / pack_qty))

    return {
        'description':    product['description'],
        'cost_price':     product['cost_price'],
        'buy_unit':       buy_unit,
        'product_unit':   product['unit'],
        'on_hand':        on_hand,
        'reorder_point':  reorder_point,
        'pack_qty':       pack_qty,
        'pack_unit':      pack_unit,
        'supplier_sku':   supplier_sku,
        'suggested_qty':  suggested_qty,
    }
