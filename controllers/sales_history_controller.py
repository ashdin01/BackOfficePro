"""Sales of one product over time, grouped by day, week or month."""
from datetime import date, timedelta

import models.product as product_model
import models.sales_daily as sales_daily_model

GROUPS = (("week", "Week"), ("month", "Month"), ("day", "Day"))
RANGES = ((91, "3 months"), (182, "6 months"), (365, "12 months"), (None, "All"))


def _period_start(day: date, group: str) -> date:
    if group == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1) if group == "month" else day


def _next_period(start: date, group: str) -> date:
    if group == "month":
        return (start + timedelta(days=32)).replace(day=1)
    return start + timedelta(days=7 if group == "week" else 1)


def get_history(barcode, group="week", range_days=182, today=None) -> dict:
    """Periods oldest first. Weighed products are measured in kg, others in units.

    A period is 'current' when it has not finished, and 'missing_days' counts its
    past days with no sales imported for the whole store. The weekly average uses
    only days that have an import, so gaps and today do not drag it down.
    """
    today = today or date.today()
    product = product_model.get_by_barcode(barcode)
    weighed = bool(product and product['variable_weight'])
    history = sales_daily_model.get_daily_history(barcode)
    imported = set(sales_daily_model.get_imported_dates())
    result = {"unit": "kg" if weighed else "units", "has_key": history["has_key"],
              "periods": [], "total": 0.0, "dollars": 0.0, "weekly_average": 0.0}
    if not imported or not history["has_key"]:
        return result

    start = date.fromisoformat(min(imported))
    if range_days:
        start = max(start, today - timedelta(days=range_days))
    start = _period_start(start, group)

    covered_days, covered_qty = 0, 0.0
    while start <= today:
        end = _next_period(start, group)
        period = {"start": start, "qty": 0.0, "dollars": 0.0,
                  "current": end > today, "missing_days": 0}
        day = start
        while day < end and day <= today:
            key = day.isoformat()
            units, kg, dollars = history["days"].get(key, (0.0, 0.0, 0.0))
            qty = kg if weighed else units
            period["qty"] += qty
            period["dollars"] += dollars
            if day < today:
                if key in imported:
                    covered_days += 1
                    covered_qty += qty
                else:
                    period["missing_days"] += 1
            day += timedelta(days=1)
        result["total"] += period["qty"]
        result["dollars"] += period["dollars"]
        result["periods"].append(period)
        start = end
    if covered_days:
        result["weekly_average"] = covered_qty / covered_days * 7
    return result
