"""
ATRIA hourly "Customer Movement" report importer for BackOfficePro.

Pulls the CustomerMovement.trdx report (customers, sales, items per customer
and $ per customer, by hour) one day at a time as MHTML, parses it, and stores
it in sales_hourly. Runs alongside the daily PLU import (fetch_atria_sales.py)
and reuses its login / client / download helpers.

    python scripts/fetch_atria_hourly.py                       # yesterday
    python scripts/fetch_atria_hourly.py --backfill START END  # YYYY-MM-DD
    python scripts/fetch_atria_hourly.py --backfill START END --force
    python scripts/fetch_atria_hourly.py --from-files DIR      # no Atria access

Sales $ are GST-inclusive. Only hours with activity appear in the report; no
zero rows are invented.

Only import modules that also exist in the 6am runner folder
(config, database, models, utils, scripts).
"""

import datetime
import email
import html
import logging
import os
import re
import sys
import time
from pathlib import Path

if getattr(sys, "frozen", False):
    _BASE = sys._MEIPASS
else:
    _BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BASE not in sys.path:
    sys.path.insert(0, _BASE)

import requests

import scripts.fetch_atria_sales as F
from database.connection import get_connection

logging.getLogger("urllib3.connection").setLevel(logging.ERROR)

REPORT_NAME = "CustomerMovement.trdx"
HOURLY_DIR = F.OUTPUT_DIR / "CustomerMovement"
BACKFILL_DELAY_SECONDS = 0.5
SALES_TOLERANCE = 0.02

_HOUR_RE = re.compile(r"^(\d{1,2})(AM|PM) - (\d{1,2})(AM|PM)$")

_DDL = """
CREATE TABLE IF NOT EXISTS sales_hourly (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_date          TEXT    NOT NULL,
    hour               INTEGER NOT NULL,
    customers          INTEGER NOT NULL,
    sales_dollars      REAL    NOT NULL,
    items_per_customer REAL,
    sales_per_customer REAL,
    imported_at        TEXT DEFAULT (datetime('now','localtime')),
    UNIQUE (sale_date, hour)
);
CREATE INDEX IF NOT EXISTS idx_sales_hourly_date ON sales_hourly(sale_date);
CREATE TABLE IF NOT EXISTS atria_hourly_import_log (
    sale_date     TEXT PRIMARY KEY,
    imported_at   TEXT DEFAULT (datetime('now','localtime')),
    row_count     INTEGER,
    customers     INTEGER,
    sales_dollars REAL,
    status        TEXT,
    error_message TEXT
);
"""


# ── Parsing ───────────────────────────────────────────────────────────────────

def _num(s: str) -> float:
    return float(s.replace("$", "").replace(",", ""))


def _lines_of(mhtml: bytes) -> list:
    msg = email.message_from_bytes(mhtml)
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            h = part.get_payload(decode=True).decode("utf-8", "replace")
            h = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", h, flags=re.S | re.I)
            t = html.unescape(re.sub(r"<[^>]+>", "\n", h))
            return [l.strip() for l in t.splitlines() if l.strip()]
    raise ValueError("MHTML has no text/html part")


def hour_from_label(label: str) -> int:
    """'12PM - 1PM' -> 12, '12AM - 1AM' -> 0, '7PM - 8PM' -> 19."""
    m = _HOUR_RE.match(label)
    if not m:
        raise ValueError(f"not an hour label: {label!r}")
    return int(m.group(1)) % 12 + (12 if m.group(2) == "PM" else 0)


def parse_customer_movement(mhtml_bytes: bytes) -> tuple:
    """Pure parser. Returns (rows, totals).

    rows:   [{hour, customers, sales, items_per_customer, sales_per_customer}]
    totals: {customers, sales}
    A day with no hour rows and no "Total Sales" is a closed day -> ([], zeros).
    Raises ValueError if the hour rows don't add up to the report's total.
    """
    lines = _lines_of(mhtml_bytes)
    rows = []
    for i, line in enumerate(lines):
        if _HOUR_RE.match(line):
            vals = lines[i + 1:i + 5]
            if len(vals) < 4:
                raise ValueError(f"truncated hour row at {line!r}")
            rows.append({
                "hour": hour_from_label(line),
                "customers": int(_num(vals[0])),
                "sales": _num(vals[1]),
                "items_per_customer": _num(vals[2]),
                "sales_per_customer": _num(vals[3]),
            })

    if "Total Sales" not in lines:
        if rows:
            raise ValueError("hour rows found but no 'Total Sales' line")
        return [], {"customers": 0, "sales": 0.0}

    i = lines.index("Total Sales")
    totals = {"customers": int(_num(lines[i + 1])), "sales": _num(lines[i + 2])}

    cust = sum(r["customers"] for r in rows)
    sales = sum(r["sales"] for r in rows)
    if cust != totals["customers"] or abs(sales - totals["sales"]) > SALES_TOLERANCE:
        raise ValueError(
            f"hour rows ({cust} customers, ${sales:,.2f}) do not match report total "
            f"({totals['customers']} customers, ${totals['sales']:,.2f})"
        )
    return rows, totals


# ── Fetch ─────────────────────────────────────────────────────────────────────

def fetch_day(session: requests.Session, day: datetime.date, client_id: str = None) -> bytes:
    """Download the Customer Movement MHTML for one day and save it to disk."""
    if client_id is None:
        client_id = F.create_client(session)
    d = f"{day.isoformat()}T00:00:00.000Z"
    params = {
        "DateSelector": None, "StartDate": d, "EndDate": d,
        "StoreId": [F.STORE_ID], "StoreCount": 1, "AllowedStores": [F.STORE_ID],
    }
    r = session.post(
        f"{F.BASE_URL}/api/rptsvr/clients/{client_id}/instances",
        json={"report": REPORT_NAME, "parameterValues": params},
        timeout=F.REQUEST_TIMEOUT,
    )
    r.raise_for_status()
    iid = F.extract_id(r.json(), ["instanceId", "instanceID", "InstanceID", "id", "Id"])
    r = session.post(
        f"{F.BASE_URL}/api/rptsvr/clients/{client_id}/instances/{iid}/documents",
        json={"format": "MHTML", "deviceInfo": {"BasePath": "/ATRIA/api/rptsvr"}, "useCache": True},
        timeout=F.REQUEST_TIMEOUT,
    )
    r.raise_for_status()
    doc = F.extract_id(r.json(), ["documentId", "documentID", "DocumentID", "id", "Id"])
    raw = F.download_document(session, client_id, iid, doc)

    HOURLY_DIR.mkdir(parents=True, exist_ok=True)
    (HOURLY_DIR / f"CustomerMovement_{day.isoformat()}.mhtml").write_bytes(raw)
    return raw


# ── Database ──────────────────────────────────────────────────────────────────

def ensure_tables() -> None:
    conn = get_connection()
    try:
        conn.executescript(_DDL)
        conn.commit()
    finally:
        conn.release()


def import_day(day: datetime.date, rows: list, totals: dict) -> None:
    """Replace one day's hourly rows and log it, in one transaction."""
    ds = day.isoformat()
    conn = get_connection()
    try:
        conn.execute("DELETE FROM sales_hourly WHERE sale_date=?", (ds,))
        conn.executemany(
            "INSERT INTO sales_hourly (sale_date, hour, customers, sales_dollars, "
            "items_per_customer, sales_per_customer) VALUES (?,?,?,?,?,?)",
            [(ds, r["hour"], r["customers"], r["sales"],
              r["items_per_customer"], r["sales_per_customer"]) for r in rows],
        )
        _upsert_log(conn, ds, len(rows), totals["customers"], totals["sales"], "OK", "")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.release()


def _upsert_log(conn, ds, row_count, customers, sales, status, message) -> None:
    conn.execute("""
        INSERT INTO atria_hourly_import_log
            (sale_date, row_count, customers, sales_dollars, status, error_message)
        VALUES (?,?,?,?,?,?)
        ON CONFLICT(sale_date) DO UPDATE SET
            imported_at   = datetime('now','localtime'),
            row_count     = excluded.row_count,
            customers     = excluded.customers,
            sales_dollars = excluded.sales_dollars,
            status        = excluded.status,
            error_message = excluded.error_message
    """, (ds, row_count, customers, sales, status, message))


def record_fetch_error(day: datetime.date, message: str) -> None:
    """Log a day that could not be downloaded or saved. Nothing new was learnt
    about it, so a day already imported OK keeps its rows and its OK entry."""
    conn = get_connection()
    try:
        ds = day.isoformat()
        row = conn.execute(
            "SELECT status FROM atria_hourly_import_log WHERE sale_date=?", (ds,)
        ).fetchone()
        if row and row["status"] == "OK":
            logging.warning("Keeping the earlier good import for %s: %s", ds, message)
            return
        _upsert_log(conn, ds, 0, 0, 0.0, "ERROR", message)
        conn.commit()
    finally:
        conn.release()


def record_error(day: datetime.date, message: str) -> None:
    """Log a report that failed to parse or add up. Stores nothing in
    sales_hourly for that day."""
    conn = get_connection()
    try:
        conn.execute("DELETE FROM sales_hourly WHERE sale_date=?", (day.isoformat(),))
        _upsert_log(conn, day.isoformat(), 0, 0, 0.0, "ERROR", message)
        conn.commit()
    finally:
        conn.release()


def _import_raw(day: datetime.date, raw: bytes) -> int:
    """Parse + import one day's MHTML; logs ERROR and re-raises on failure."""
    try:
        rows, totals = parse_customer_movement(raw)
    except Exception as exc:
        record_error(day, str(exc))
        raise
    try:
        import_day(day, rows, totals)
    except Exception as exc:
        _try_record_fetch_error(day, str(exc))
        raise
    return len(rows)


def _try_record_fetch_error(day: datetime.date, message: str) -> None:
    try:
        record_fetch_error(day, message)
    except Exception:
        logging.exception("could not record hourly error for %s", day)


def _fetch_and_import(day: datetime.date, get_raw) -> int:
    """Download (via get_raw) and import one day, logging whichever step fails."""
    try:
        raw = get_raw()
    except Exception as exc:
        _try_record_fetch_error(day, str(exc))
        raise
    return _import_raw(day, raw)


def _done_dates(start: datetime.date) -> set:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT sale_date FROM atria_hourly_import_log "
            "WHERE sale_date >= ? AND status='OK'", (start.isoformat(),)
        ).fetchall()
    finally:
        conn.release()
    return {r["sale_date"] for r in rows}


def _missing_hourly_dates(days: int) -> list:
    """Past `days` days (excluding today) with no OK entry, oldest first.
    A previous ERROR is retried."""
    today = datetime.date.today()
    cands = [today - datetime.timedelta(days=i) for i in range(1, days + 1)]
    done = _done_dates(min(cands))
    return sorted(d for d in cands if d.isoformat() not in done)


def _new_session() -> requests.Session:
    username, password = F.get_atria_credentials()
    s = requests.Session()
    s.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) atria-auto-download/1.0"})
    F.login(s, username, password)
    return s


def sync_missing_hourly_days(days: int = 7) -> dict:
    """Catch up hourly figures for the last `days` days. Never raises.

    Returns {"imported": [dates], "failed": [dates], "skipped_reason": str|None}.
    """
    result = {"imported": [], "failed": [], "skipped_reason": None}
    try:
        F.setup_logging()
        if not F._active_store_is_atria_store():
            result["skipped_reason"] = "active store is not the ATRIA store"
            logging.info("Atria hourly sync skipped: active store is not the ATRIA store")
            return result
        ensure_tables()
        missing = _missing_hourly_dates(days)
        if not missing:
            logging.info("Atria hourly sync: last %d days already accounted for", days)
            return result
        try:
            session = _new_session()
            client_id = F.create_client(session)
        except Exception as exc:
            logging.warning("Atria hourly sync skipped: %s", exc)
            result["skipped_reason"] = str(exc)
            return result
    except Exception as exc:  # setup problems must never escape
        logging.exception("Atria hourly sync setup failed")
        result["skipped_reason"] = str(exc)
        return result

    for day in missing:
        try:
            _fetch_and_import(day, lambda: fetch_day(session, day, client_id))
            result["imported"].append(day.isoformat())
        except Exception:
            logging.exception("Atria hourly sync: failed %s", day)
            result["failed"].append(day.isoformat())
    return result


# ── CLI ───────────────────────────────────────────────────────────────────────

def import_from_files(directory: str) -> int:
    ensure_tables()
    bad = 0
    for p in sorted(Path(directory).glob("CustomerMovement_*.mhtml")):
        m = re.search(r"(\d{4}-\d{2}-\d{2})", p.name)
        if not m:
            continue
        day = datetime.date.fromisoformat(m.group(1))
        try:
            n = _import_raw(day, p.read_bytes())
            print(f"{day} OK ({n} hours)")
        except Exception as exc:
            bad += 1
            print(f"{day} ERROR: {exc}")
    return 1 if bad else 0


def backfill(start: datetime.date, end: datetime.date, force: bool = False) -> int:
    ensure_tables()
    session = _new_session()
    client_id = F.create_client(session)
    done = set() if force else _done_dates(start)
    bad, day = 0, start
    while day <= end:
        if day.isoformat() in done:
            print(f"{day} skipped (already OK)")
        else:
            try:
                n = _fetch_and_import(day, lambda: fetch_day(session, day, client_id))
                print(f"{day} OK ({n} hours)")
            except Exception as exc:
                bad += 1
                print(f"{day} ERROR: {exc}")
            time.sleep(BACKFILL_DELAY_SECONDS)
        day += datetime.timedelta(days=1)
    return 1 if bad else 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    F.setup_logging()
    try:
        if "--from-files" in argv:
            return import_from_files(argv[argv.index("--from-files") + 1])
        if "--backfill" in argv:
            i = argv.index("--backfill")
            start = datetime.date.fromisoformat(argv[i + 1])
            end = datetime.date.fromisoformat(argv[i + 2])
            return backfill(start, end, force="--force" in argv)

        ensure_tables()
        yesterday = datetime.date.today() - datetime.timedelta(days=1)
        if "--force" not in argv and yesterday.isoformat() in _done_dates(yesterday):
            logging.info("Hourly import for %s already OK", yesterday)
            return 0
        try:
            _fetch_and_import(yesterday, lambda: fetch_day(_new_session(), yesterday))
            from controllers.backup_controller import backup_after_import
            backup_after_import()
            return 0
        except Exception:
            logging.exception("Hourly import failed")
            return 1
    except Exception:
        logging.exception("Hourly import crashed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
