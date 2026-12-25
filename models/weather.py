from database.connection import db_conn


def get_by_issue_and_date(issued_date, forecast_date) -> dict | None:
    with db_conn() as conn:
        row = conn.execute(
            "SELECT * FROM weather_forecasts WHERE issued_date = ? AND forecast_date = ?",
            (issued_date, forecast_date)).fetchone()
        return dict(row) if row else None


def add(issued_date, days, fetched_at) -> None:
    """Save one fetch. A later fetch on the same day replaces that day's rows."""
    with db_conn() as conn:
        try:
            conn.executemany(
                "INSERT OR REPLACE INTO weather_forecasts "
                "(issued_date, forecast_date, temp_max, temp_min, rain_mm, symbol, fetched_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(issued_date, d["date"], d["temp_max"], d["temp_min"], d["rain_mm"],
                  d["symbol"], fetched_at) for d in days])
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def get_latest(from_date) -> list[dict]:
    """The newest saved forecast, from from_date onwards."""
    with db_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM weather_forecasts "
            "WHERE issued_date = (SELECT MAX(issued_date) FROM weather_forecasts) "
            "AND forecast_date >= ? ORDER BY forecast_date", (from_date,)).fetchall()
        return [dict(r) for r in rows]
