"""Weather forecast from MET Norway (api.met.no), saved as issued each day.

Their terms (https://api.met.no/doc/TermsOfService) require each request to say
who is asking, so nothing is fetched until a contact has been entered in
Settings. The data is CC BY 4.0: show ATTRIBUTION wherever it appears.
"""
import logging
from datetime import date, datetime, timedelta

import requests

import models.settings as settings_model
import models.weather as weather_model
from version import VERSION

URL = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
ATTRIBUTION = "Based on data from MET Norway"
LAT_KEY, LON_KEY, CONTACT_KEY = "weather_latitude", "weather_longitude", "weather_contact"
REFRESH_AFTER = timedelta(hours=3)
MAX_DAYS = 9


def get_config() -> dict:
    return {k: settings_model.get_setting(k, "").strip()
            for k in (LAT_KEY, LON_KEY, CONTACT_KEY)}


def is_configured() -> bool:
    return all(get_config().values())


def save_config(latitude: str, longitude: str, contact: str) -> None:
    """All three blank switches the weather off. Raises ValueError on bad input."""
    values = [str(v).strip() for v in (latitude, longitude, contact)]
    if any(values):
        if not all(values):
            raise ValueError("Enter the latitude, longitude and contact, or clear all three.")
        try:
            lat, lon = float(values[0]), float(values[1])
        except ValueError:
            raise ValueError("Latitude and longitude must be numbers.") from None
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("Latitude or longitude is out of range.")
        if not values[2].isascii() or not values[2].isprintable():
            raise ValueError("The contact must be plain text, such as a website or email.")
        # Four decimals is the most MET Norway accepts.
        values[0], values[1] = f"{lat:.4f}", f"{lon:.4f}"
    for key, value in zip((LAT_KEY, LON_KEY, CONTACT_KEY), values):
        settings_model.set_setting(key, value)


def parse(payload: dict) -> list[dict]:
    """Turn MET Norway's hourly/6-hourly series into one entry per local day."""
    days: dict = {}
    covered_until = None
    for item in payload["properties"]["timeseries"]:
        start = datetime.fromisoformat(item["time"].replace("Z", "+00:00"))
        local = start.astimezone()
        data = item["data"]
        day = days.setdefault(local.date(), {"temps": [], "rain": 0.0, "symbols": []})
        temp = data["instant"]["details"].get("air_temperature")
        if temp is not None:
            day["temps"].append(temp)
        for key, hours in (("next_1_hours", 1), ("next_6_hours", 6)):
            block = data.get(key)
            if not block:
                continue
            # 6-hour blocks repeat on hourly entries: count each hour once.
            if covered_until is None or start >= covered_until:
                day["rain"] += block.get("details", {}).get("precipitation_amount", 0.0)
                covered_until = start + timedelta(hours=hours)
            break
        for key in ("next_12_hours", "next_6_hours", "next_1_hours"):
            symbol = data.get(key, {}).get("summary", {}).get("symbol_code")
            if symbol:
                day["symbols"].append((abs(local.hour - 9), symbol))
                break

    out: list[dict] = []
    for when, day in sorted(days.items()):
        # The series ends part-way through a day; one reading is not a forecast.
        if not day["temps"] or (out and len(day["temps"]) < 2):
            continue
        out.append({"date": when.isoformat(),
                    "temp_max": max(day["temps"]), "temp_min": min(day["temps"]),
                    "rain_mm": round(day["rain"], 1),
                    "symbol": min(day["symbols"])[1] if day["symbols"] else ""})
    return out[:MAX_DAYS]


def fetch_and_save(now: datetime | None = None) -> int:
    """Fetch a new forecast and save it. Returns the number of days. Raises on failure."""
    cfg = get_config()
    now = now or datetime.now()
    response = requests.get(
        URL, params={"lat": cfg[LAT_KEY], "lon": cfg[LON_KEY]},
        headers={"User-Agent": f"BackOfficePro/{VERSION} {cfg[CONTACT_KEY]}"}, timeout=20)
    response.raise_for_status()
    days = parse(response.json())
    today = now.date().isoformat()
    # A fetch late in the day only covers the hours left, so keep the day's
    # earlier high, low and rain rather than losing them.
    earlier = weather_model.get_by_issue_and_date(today, today)
    for d in days:
        if d["date"] == today and earlier:
            d["temp_max"] = max(d["temp_max"], earlier["temp_max"])
            d["temp_min"] = min(d["temp_min"], earlier["temp_min"])
            d["rain_mm"] = max(d["rain_mm"], earlier["rain_mm"])
    weather_model.add(today, days, now.isoformat(timespec="seconds"))
    return len(days)


def get_forecast(today: date | None = None) -> list[dict]:
    return weather_model.get_latest((today or date.today()).isoformat())


def refresh_if_due(now: datetime | None = None) -> str:
    """Never raises. Returns off, fresh, updated or failed."""
    now = now or datetime.now()
    try:
        if not is_configured():
            return "off"
        saved = get_forecast(now.date())
        if saved and now - datetime.fromisoformat(saved[0]["fetched_at"]) < REFRESH_AFTER:
            return "fresh"
        fetch_and_save(now)
        return "updated"
    except Exception:
        logging.warning("Weather forecast could not be updated", exc_info=True)
        return "failed"
