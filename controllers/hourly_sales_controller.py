"""Hourly customer/sales figures for the Sales Report > Hourly tab.

Two sources, same output shape:
  SOURCE_ATRIA  sales_hourly, imported from the ATRIA Customer Movement report
  SOURCE_POS    derived on the fly from pos_sales (RetailPOSPro sales)

POS is derived rather than copied so it can never double-count with the ATRIA
import while both systems run. For POS a "customer" is one sale; sales $ are
GST-inclusive totals; hour comes from sold_at (falling back to received_at for
sales recorded before sold_at existed). Refunds are not netted off.
Pure data access, no Qt.
"""
import datetime

from database.connection import get_connection

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
SOURCE_ATRIA = "atria"
SOURCE_POS = "pos"

_POS_HOUR = "CAST(substr(COALESCE(sold_at, received_at), 12, 2) AS INTEGER)"
_POS_TOTAL = "COALESCE(total, COALESCE(subtotal, 0) + COALESCE(gst_amount, 0))"


def _fetch(sql, params=()):
    conn = get_connection()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.release()


def day_hours(day: str, source: str = SOURCE_ATRIA) -> list:
    """Rows for one trading day, ordered by hour."""
    if source == SOURCE_POS:
        rows = _fetch(f"""
            SELECT {_POS_HOUR} AS hour, COUNT(*) AS customers,
                   ROUND(SUM({_POS_TOTAL}), 2) AS sales_dollars,
                   AVG(item_count) AS items_per_customer
            FROM pos_sales WHERE sale_date=? GROUP BY hour ORDER BY hour""", (day,))
        for r in rows:
            r["sales_per_customer"] = r["sales_dollars"] / r["customers"]
        return rows
    return _fetch(
        "SELECT hour, customers, sales_dollars, items_per_customer, sales_per_customer "
        "FROM sales_hourly WHERE sale_date=? ORDER BY hour", (day,))


def _range_rows(start, end, source):
    """(traded_dates, hour_rows[(sale_date, hour, customers, sales)])."""
    if source == SOURCE_POS:
        hours = _fetch(f"""
            SELECT sale_date, {_POS_HOUR} AS hour, COUNT(*) AS customers,
                   SUM({_POS_TOTAL}) AS sales_dollars
            FROM pos_sales WHERE sale_date BETWEEN ? AND ?
            GROUP BY sale_date, hour""", (start, end))
        traded = {r["sale_date"] for r in hours}
        return traded, hours
    traded = {r["sale_date"] for r in _fetch(
        "SELECT sale_date FROM atria_hourly_import_log "
        "WHERE status='OK' AND customers > 0 AND sale_date BETWEEN ? AND ?", (start, end))}
    hours = _fetch(
        "SELECT sale_date, hour, customers, sales_dollars FROM sales_hourly "
        "WHERE sale_date BETWEEN ? AND ?", (start, end))
    return traded, hours


def weekday_hour_averages(start: str, end: str, weekdays=None,
                          source: str = SOURCE_ATRIA) -> dict:
    """Average customers and sales by weekday x hour over [start, end].

    Averages are over days the shop traded that weekday, not calendar days; a
    missing hour on a traded day counts as 0.

    Returns {"days": {wd: n_traded_days}, "cells": {(wd, hour): (avg_customers, avg_sales)}}
    where wd is 0=Mon..6=Sun.
    """
    wanted = set(range(7) if weekdays is None else weekdays)
    traded, hours = _range_rows(start, end, source)

    days = {}
    for d in traded:
        wd = datetime.date.fromisoformat(d).weekday()
        if wd in wanted:
            days[wd] = days.get(wd, 0) + 1

    sums = {}
    for r in hours:
        wd = datetime.date.fromisoformat(r["sale_date"]).weekday()
        if wd not in wanted:
            continue
        c, s = sums.get((wd, r["hour"]), (0, 0.0))
        sums[(wd, r["hour"])] = (c + r["customers"], s + r["sales_dollars"])

    cells = {k: (c / days[k[0]], s / days[k[0]]) for k, (c, s) in sums.items() if days.get(k[0])}
    return {"days": days, "cells": cells}


def last_import_status(source: str = SOURCE_ATRIA):
    """Latest import (ATRIA) or latest received sale (POS), as a dict, or None."""
    if source == SOURCE_POS:
        rows = _fetch("SELECT sale_date, received_at FROM pos_sales "
                      "ORDER BY received_at DESC LIMIT 1")
        return dict(rows[0], status="OK", error_message="") if rows else None
    rows = _fetch(
        "SELECT sale_date, status, error_message FROM atria_hourly_import_log "
        "ORDER BY sale_date DESC LIMIT 1")
    return rows[0] if rows else None


# ── Compare dates ──

METRIC_COMBINED = "combined"
METRIC_SALES = "sales"
METRIC_CUSTOMERS = "customers"
METRIC_PER_CUSTOMER = "per_customer"
METRICS = {METRIC_COMBINED: "Combined", METRIC_SALES: "Sales $ (inc GST)", METRIC_CUSTOMERS: "Customers",
           METRIC_PER_CUSTOMER: "$ per customer"}


def traded_dates(start: str, end: str, weekdays=None, source: str = SOURCE_ATRIA) -> list:
    """Dates with trade in [start, end] on the wanted weekdays (0=Mon), oldest first."""
    wanted = set(range(7) if weekdays is None else weekdays)
    traded, _ = _range_rows(start, end, source)
    return sorted(d for d in traded if datetime.date.fromisoformat(d).weekday() in wanted)


def compare_dates(dates: list, metric: str = METRIC_SALES, source: str = SOURCE_ATRIA) -> dict:
    """Date x hour comparison of the chosen dates.

    Returns {"hours": [h], "rows": [{date, values: [v|None], total, change}],
    "average": {values, total} | None}. change is the % difference of the total
    from the previous chosen date (None for the first, or if that was 0).
    Averages are over the chosen dates, a missing hour counting as 0; for
    $ per customer, totals and averages are total sales / total customers.
    """
    dates = sorted(set(dates))
    if not dates:
        return {"hours": [], "rows": [], "average": None}
    _, found = _range_rows(dates[0], dates[-1], source)
    cells = {(r["sale_date"], r["hour"]): (r["customers"], r["sales_dollars"])
             for r in found if r["sale_date"] in dates}
    hours = []
    if cells:
        used = [h for _, h in cells]
        hours = list(range(min(used), max(used) + 1))

    def value(pairs, divisor=1):
        customers = sum(c for c, _ in pairs)
        sales = sum(s for _, s in pairs)
        if metric == METRIC_PER_CUSTOMER:
            return sales / customers if customers else None
        return (sales if metric == METRIC_SALES else customers) / divisor

    rows, previous = [], None
    for d in dates:
        day = [cells[(d, h)] for h in hours if (d, h) in cells]
        total = value(day)
        change = ((total - previous) / previous * 100
                  if previous and total is not None else None)
        rows.append({"date": d, "total": total, "change": change,
                     "values": [value([cells[(d, h)]]) if (d, h) in cells else None
                                for h in hours]})
        previous = total
    n = len(dates)
    average = {
        "values": [value([cells[(d, h)] for d in dates if (d, h) in cells], n) for h in hours],
        "total": value(list(cells.values()), n),
    }
    return {"hours": hours, "rows": rows, "average": average}


def hour_label(h: int) -> str:
    return f"{h % 12 or 12}{'AM' if h < 12 else 'PM'}"


def _date_label(iso: str) -> str:
    d = datetime.date.fromisoformat(iso)
    return f"{WEEKDAYS[d.weekday()]} {d:%d/%m/%Y}"


def _hour_range(h: int) -> str:
    return f"{hour_label(h)} - {hour_label((h + 1) % 24)}"


def _share(value, total) -> float:
    return 100 * value / total if total else 0.0


def _change(v) -> str:
    return "-" if v is None else f"{v:+.1f}%"


def _headers(rows: list) -> list:
    n = len(rows)
    return (["Hour"] + [_date_label(r["date"]) for r in rows]
            + [f"Average ({n} date{'s' if n != 1 else ''})"])


def _combined_parts(dates: list, source: str):
    """(customers comparison, sales comparison) over the same dates and hours."""
    return (compare_dates(dates, METRIC_CUSTOMERS, source),
            compare_dates(dates, METRIC_SALES, source))


def comparison_grid(dates: list, metric: str = METRIC_COMBINED,
                    source: str = SOURCE_ATRIA) -> tuple:
    """(headers, text_rows) for screen and PDF: hours down, dates across, then
    the average. The last two rows are the day total and the change from the
    previous chosen date. Combined cells read
    'customers (% of day's customers) / $sales (% of day's sales)'.
    """
    if metric == METRIC_COMBINED:
        cust, sales = _combined_parts(dates, source)
        if not cust["rows"]:
            return [], []
        columns = list(zip(cust["rows"] + [cust["average"]], sales["rows"] + [sales["average"]]))
        n = len(cust["rows"])

        def count(v, i):
            return f"{v:.1f}" if i == n else f"{v:.0f}"

        rows = []
        for h_index, h in enumerate(cust["hours"]):
            line = [_hour_range(h)]
            for i, (c, s) in enumerate(columns):
                cv, sv = c["values"][h_index], s["values"][h_index]
                line.append("" if cv is None else
                            f"{count(cv, i)} ({_share(cv, c['total']):.2f}%) / "
                            f"${sv:,.2f} ({_share(sv, s['total']):.2f}%)")
            rows.append(line)
        rows.append(["Day total"] + [f"{count(c['total'], i)} / ${s['total']:,.2f}"
                                     for i, (c, s) in enumerate(columns)])
        rows.append(["Sales change"] + [_change(r["change"]) for r in sales["rows"]] + [""])
        return _headers(cust["rows"]), rows

    data = compare_dates(dates, metric, source)
    if not data["rows"]:
        return [], []
    columns = data["rows"] + [data["average"]]
    n = len(data["rows"])

    def fmt(v, i):
        if v is None:
            return ""
        if metric == METRIC_CUSTOMERS:
            return f"{v:.1f}" if i == n else f"{v:.0f}"
        return f"${v:,.2f}"

    rows = [[_hour_range(h)] + [fmt(c["values"][k], i) for i, c in enumerate(columns)]
            for k, h in enumerate(data["hours"])]
    rows.append(["Whole day" if metric == METRIC_PER_CUSTOMER else "Day total"]
                + [fmt(c["total"], i) for i, c in enumerate(columns)])
    rows.append(["Change"] + [_change(r["change"]) for r in data["rows"]] + [""])
    return _headers(data["rows"]), rows


def comparison_csv(dates: list, metric: str = METRIC_COMBINED,
                   source: str = SOURCE_ATRIA) -> tuple:
    """(headers, rows) for CSV: plain numbers a spreadsheet can calculate with.
    Combined puts each measure on its own row under a Measure column.
    """
    if metric != METRIC_COMBINED:
        headers, rows = comparison_grid(dates, metric, source)
        return headers, [[r[0]] + [v.replace("$", "").replace(",", "") for v in r[1:]]
                         for r in rows]
    cust, sales = _combined_parts(dates, source)
    if not cust["rows"]:
        return [], []
    cust_cols = cust["rows"] + [cust["average"]]
    sales_cols = sales["rows"] + [sales["average"]]
    headers = _headers(cust["rows"])
    headers.insert(1, "Measure")

    def num(v):
        return "" if v is None else round(v, 2)

    def pct(v, total):
        return "" if v is None else round(_share(v, total), 2)

    rows = []
    for k, h in enumerate(cust["hours"]):
        label = _hour_range(h)
        for name, cols in (("Customers", cust_cols), ("Sales $", sales_cols)):
            rows.append([label, name] + [num(c["values"][k]) for c in cols])
            rows.append([label, "Customer %" if name == "Customers" else "Sales %"]
                        + [pct(c["values"][k], c["total"]) for c in cols])
    rows.append(["Day total", "Customers"] + [num(c["total"]) for c in cust_cols])
    rows.append(["Day total", "Sales $"] + [num(c["total"]) for c in sales_cols])
    rows.append(["Day total", "Sales change %"] + [num(r["change"]) for r in sales["rows"]] + [""])
    return headers, rows


def store_header() -> tuple:
    """(store name, 'address | Ph | ABN' line) for printed reports."""
    cfg = {r["key"]: r["value"] or "" for r in _fetch("SELECT key, value FROM settings")}
    details = [cfg.get("store_address", ""),
               f"Ph: {cfg['store_phone']}" if cfg.get("store_phone") else "",
               f"ABN: {cfg['store_abn']}" if cfg.get("store_abn") else ""]
    return cfg.get("store_name") or "BackOfficePro", " | ".join(d for d in details if d)
