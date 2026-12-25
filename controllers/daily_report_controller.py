"""Daily sales report: the figures, the PDF, and emailing it after the ATRIA import."""
import html
import logging
import os
import tempfile
from datetime import date, timedelta

import controllers.settings_controller as settings_ctrl
import models.daily_report as report_model

ENABLED_KEY = "daily_report_enabled"
EMAIL_KEY = "daily_report_email"
SENT_KEY = "daily_report_last_sent"
FAILURE_KEY = "daily_report_last_failure_notice"


# ── Figures ──────────────────────────────────────────────────────────────────

def _cost_of(line) -> float | None:
    """Cost ex GST of what this line sold, or None if no cost price is on file."""
    if line["unit_qty"] is not None and line["master_cost"] is not None:
        if line["master_cost"] <= 0:
            return None
        each = line["master_cost"] * line["unit_qty"] + (line["packaging_cost"] or 0)
        return each * line["quantity"]
    cost = line["cost_price"] or 0
    if cost <= 0:
        return None
    by_weight = line["weight_kg"] and (
        line["variable_weight"] or (line["unit"] or "").strip().lower() == "kg")
    return cost * (line["weight_kg"] if by_weight else line["quantity"])


def _margin(ex: float, cost: float) -> float | None:
    return (ex - cost) / ex * 100 if ex > 0 else None


def build(sale_date: date) -> dict:
    """Every figure in the report for one day. Money is in dollars.

    Margin is worked out only over sales whose product has a cost price
    (using today's cost); `costed_pct` says how much of the day that covers.
    """
    day = sale_date.isoformat()
    inc = gst = costed_ex = costed_cost = 0.0
    departments: dict = {}
    products: dict = {}

    for line in report_model.get_lines(day):
        rate = line["master_tax"] if line["master_tax"] is not None else (line["tax_rate"] or 0)
        line_inc = float(line["sales_inc"])
        line_ex = line_inc / (1 + rate / 100)
        cost = _cost_of(line)
        inc += line_inc
        gst += line_inc - line_ex

        dept = departments.setdefault(line["department"] or "Unmatched", {
            "inc": 0.0, "gst": 0.0, "ex": 0.0, "costed_ex": 0.0, "cost": 0.0})
        dept["inc"] += line_inc
        dept["gst"] += line_inc - line_ex
        dept["ex"] += line_ex

        name = line["description"] or line["plu_name"] or f"PLU {line['plu']}"
        prod = products.setdefault(name, {
            "inc": 0.0, "qty": 0.0, "kg": 0.0, "costed_ex": 0.0, "cost": 0.0})
        prod["inc"] += line_inc
        prod["qty"] += line["quantity"]
        prod["kg"] += line["weight_kg"]

        if cost is not None:
            costed_ex += line_ex
            costed_cost += cost
            for bucket in (dept, prod):
                bucket["costed_ex"] += line_ex
                bucket["cost"] += cost

    ex = inc - gst
    customers = report_model.get_customers(day)
    last_week = sale_date - timedelta(days=7)
    last_week_inc = report_model.get_sales_total(last_week.isoformat(), last_week.isoformat())

    def rows(source):
        out = [{"name": name, **v, "margin": _margin(v["costed_ex"], v["cost"])}
               for name, v in source.items()]
        return sorted(out, key=lambda r: -r["inc"])

    product_rows = rows(products)
    return {
        "date": sale_date,
        "inc": inc, "gst": gst, "ex": ex,
        "margin": _margin(costed_ex, costed_cost),
        "costed_pct": costed_ex / ex * 100 if ex > 0 else 0.0,
        "customers": customers,
        "avg_spend": inc / customers if customers else None,
        "last_week_inc": last_week_inc,
        "last_week_customers": report_model.get_customers(last_week.isoformat()),
        "month_to_date": report_model.get_sales_total(sale_date.replace(day=1).isoformat(), day) or 0.0,
        "departments": rows(departments),
        "top_products": product_rows[:10],
        "no_cost": [r for r in product_rows if r["costed_ex"] <= 0 and r["inc"] > 0][:8],
    }


def change_pct(now, before) -> float | None:
    return (now - before) / before * 100 if before else None


# ── Output ───────────────────────────────────────────────────────────────────

def generate_pdf(sale_date: date, output_path: str | None = None) -> str:
    from utils.daily_report_pdf import render
    if output_path is None:
        output_path = os.path.join(tempfile.gettempdir(), f"Daily_Sales_{sale_date.isoformat()}.pdf")
    return render(build(sale_date), settings_ctrl.get_all_settings(), output_path)


def _health_section(checks) -> str:
    """Nothing to read when all is well beyond a reassuring line; problems first
    and prominent when not. checks is None when the checks could not be run."""
    if checks is None:
        return ""
    from controllers import health_controller as health
    found = health.problems(checks)
    if not found:
        return "<p style='color:#2e7d32'>✓ System checks: everything is working.</p>"
    items = "".join(
        f"<li><b>{html.escape(c.name)}</b>: {html.escape(c.detail)}</li>" for c in found)
    return ("<div style='border-left:4px solid #c62828;padding:4px 12px;background:#fdecea'>"
            f"<p><b>⚠ {len(found)} thing{'s' if len(found) != 1 else ''} need"
            f"{'' if len(found) != 1 else 's'} attention in BackOfficePro</b></p>"
            f"<ul>{items}</ul></div>")


def email_body(data: dict, health_checks=None) -> str:
    """The headline figures as HTML, readable on a phone without opening the PDF."""
    def row(label, value):
        return (f"<tr><td style='padding:4px 16px 4px 0'>{label}</td>"
                f"<td style='padding:4px 0;text-align:right'><b>{value}</b></td></tr>")

    margin = "n/a"
    if data["margin"] is not None:
        margin = f"{data['margin']:.1f}% (on {data['costed_pct']:.0f}% of sales that have a cost)"
    customers = "not available" if data["customers"] is None else f"{data['customers']:,}"
    lines = [
        row("Sales (inc. GST)", f"${data['inc']:,.2f}"),
        row("GST collected", f"${data['gst']:,.2f}"),
        row("Sales (ex. GST)", f"${data['ex']:,.2f}"),
        row("Average margin", margin),
        row("Customers", customers),
    ]
    if data["avg_spend"] is not None:
        lines.append(row("Average spend", f"${data['avg_spend']:,.2f}"))
    change = change_pct(data["inc"], data["last_week_inc"])
    if change is not None:
        lines.append(row("vs same day last week", f"{change:+.1f}%"))
    lines.append(row("Month to date (inc. GST)", f"${data['month_to_date']:,.2f}"))
    return (_health_section(health_checks)
            + f"<p>Daily sales for {data['date']:%A %d %B %Y}</p>"
            f"<table style='border-collapse:collapse;font-family:sans-serif'>{''.join(lines)}</table>"
            "<p>The full report is attached.</p>")


def send_report(sale_date: date, to_address: str) -> None:
    """Build and email the report for sale_date now. Raises on failure."""
    from utils.email_graph import send_email
    from utils.daily_report_pdf import render
    data = build(sale_date)
    try:
        from controllers import health_controller
        # Not the till connection: this can run while the app is closed.
        checks = health_controller.run_checks(include_live=False)
    except Exception:
        logging.exception("System checks for the daily report failed")
        checks = None
    store = settings_ctrl.get_setting("store_name", "") or "BackOfficePro"
    with tempfile.TemporaryDirectory() as folder:
        path = render(data, settings_ctrl.get_all_settings(),
                      os.path.join(folder, f"Daily_Sales_{sale_date.isoformat()}.pdf"))
        send_email(to_address, f"{store} — daily sales, {sale_date:%a %d %b}: ${data['inc']:,.2f}",
                   email_body(data, checks), attachment_path=path, body_type="HTML")


def latest_sale_date() -> date | None:
    latest = report_model.get_latest_sale_date()
    return date.fromisoformat(latest) if latest else None


# ── Automatic sending ────────────────────────────────────────────────────────

def is_enabled() -> bool:
    return settings_ctrl.get_setting(ENABLED_KEY, "0") == "1"


def send_if_due(today: date | None = None, report_problems: bool = False) -> str:
    """Email yesterday's report if it is switched on, imported and not already sent.

    Safe to call as often as you like, from the app and the scheduled task at
    once. With report_problems (the scheduled task), a missing or failed import
    sends a short notice instead, once per day. Never raises; returns what it
    did: off, no_address, sent, already_sent, no_sales, waiting, problem_reported
    or send_failed.
    """
    if not is_enabled():
        return "off"
    to_address = settings_ctrl.get_setting(EMAIL_KEY, "").strip()
    if not to_address:
        logging.warning("Daily report is on but no email address is set")
        return "no_address"

    yesterday = (today or date.today()) - timedelta(days=1)
    day = yesterday.isoformat()
    try:
        status = report_model.get_import_status(day)
        if status and status["status"] == "OK":
            if report_model.get_sales_total(day, day) is None:
                return "no_sales"          # shop closed: nothing to report
            if not report_model.claim(SENT_KEY, day):
                return "already_sent"
            try:
                send_report(yesterday, to_address)
            except Exception:
                report_model.release(SENT_KEY, day)
                raise
            logging.info("Daily report for %s sent to %s", day, to_address)
            return "sent"

        if not report_problems:
            return "waiting"
        if not report_model.claim(FAILURE_KEY, day):
            return "problem_reported"
        reason = (status or {}).get("error_message") or "The import has not run."
        try:
            from utils.email_graph import send_email
            send_email(to_address, f"No sales imported for {yesterday:%a %d %b}",
                       f"<p>BackOfficePro has no sales for {yesterday:%A %d %B %Y}, so there is no "
                       f"daily report.</p><p>Reason: {html.escape(reason)}</p>"
                       "<p>If the import succeeds later, the report will be sent then.</p>",
                       body_type="HTML")
        except Exception:
            report_model.release(FAILURE_KEY, day)
            raise
        return "problem_reported"
    except Exception:
        logging.exception("Daily report for %s could not be sent", day)
        return "send_failed"


def run_scheduled() -> str:
    """Entry point for `BackOfficePro.exe --daily-report` (Windows Task Scheduler).

    Catches up the ATRIA imports first (a no-op when the 6am task already did
    them), pulls the hourly figures for the customer count, then sends. The
    import runs even with the email switched off: this task follows the app
    across updates, so it is the backstop for a 6am task that stopped working.
    """
    try:
        import scripts.fetch_atria_sales as atria
        if not atria._active_store_is_atria_store():
            return "off"
        import models.daily_report as model
        yesterday = date.today() - timedelta(days=1)
        status = model.get_import_status(yesterday.isoformat())
        if status and status["status"] != "OK":
            # The 6am run failed: have one more go before reporting a problem.
            atria.main()
        else:
            atria.sync_missing_days(days=7)
        from scripts.fetch_atria_hourly import sync_missing_hourly_days
        sync_missing_hourly_days(days=7)
    except Exception:
        logging.exception("Daily report: ATRIA catch-up failed")
    # Also catches what the separate 6am task imported.
    from controllers.backup_controller import backup_after_import
    backup_after_import()
    return send_if_due(report_problems=True)
