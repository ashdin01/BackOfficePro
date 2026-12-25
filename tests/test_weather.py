from datetime import datetime, timedelta, timezone

import pytest

from controllers import weather_controller as weather


def _payload(start, count, temps, rain=1.0, block="next_1_hours"):
    series = []
    for i in range(count):
        series.append({
            "time": (start + timedelta(hours=i)).astimezone(timezone.utc)
                    .strftime("%Y-%m-%dT%H:%M:%SZ"),
            "data": {"instant": {"details": {"air_temperature": temps[i % len(temps)]}},
                     block: {"summary": {"symbol_code": "rainshowers_day"},
                             "details": {"precipitation_amount": rain}}}})
    return {"properties": {"timeseries": series}}


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


MORNING = datetime(2026, 12, 1, 6, 0)


def _configure():
    weather.save_config("-37.812345", "144.96", "shop.example")


def test_parse_gives_high_low_and_rain_per_local_day():
    days = weather.parse(_payload(datetime(2026, 12, 1), 48, [10, 25, 18], rain=0.5))
    assert [d["date"] for d in days] == ["2026-12-01", "2026-12-02"]
    assert (days[0]["temp_max"], days[0]["temp_min"], days[0]["rain_mm"]) == (25, 10, 12.0)


def test_parse_does_not_count_overlapping_six_hour_blocks_twice():
    days = weather.parse(_payload(datetime(2026, 12, 1), 12, [10, 20],
                                  rain=6.0, block="next_6_hours"))
    assert days[0]["rain_mm"] == 12.0


def test_nothing_is_requested_until_set_up(test_db, monkeypatch):
    monkeypatch.setattr(weather.requests, "get", lambda *a, **k: pytest.fail("requested"))
    assert weather.refresh_if_due() == "off"


def test_fetch_identifies_itself_and_is_not_repeated_too_soon(test_db, monkeypatch):
    calls = []

    def get(url, params, headers, timeout):
        calls.append((params, headers))
        return _Response(_payload(MORNING, 30, [12, 22]))

    monkeypatch.setattr(weather.requests, "get", get)
    _configure()
    assert weather.refresh_if_due(MORNING) == "updated"
    assert weather.refresh_if_due(MORNING + timedelta(hours=1)) == "fresh"
    assert len(calls) == 1
    assert calls[0][0] == {"lat": "-37.8123", "lon": "144.9600"}
    assert calls[0][1]["User-Agent"].endswith(" shop.example")
    assert len(weather.get_forecast(MORNING.date())) == 2


def test_later_fetches_keep_todays_high_and_earlier_days_forecasts(test_db, db_conn, monkeypatch):
    temps = [[30, 15], [18, 16], [20, 14]]
    monkeypatch.setattr(weather.requests, "get",
                        lambda *a, **k: _Response(_payload(MORNING, 6, temps.pop(0))))
    _configure()
    weather.fetch_and_save(MORNING)
    weather.fetch_and_save(MORNING + timedelta(hours=8))
    today = weather.get_forecast(MORNING.date())[0]
    assert (today["temp_max"], today["temp_min"]) == (30, 15)
    weather.fetch_and_save(MORNING + timedelta(days=1))
    issued = db_conn.execute("SELECT COUNT(DISTINCT issued_date) FROM weather_forecasts").fetchone()[0]
    assert issued == 2


def test_failure_is_reported_not_raised(test_db, monkeypatch):
    def get(*a, **k):
        raise OSError("offline")
    monkeypatch.setattr(weather.requests, "get", get)
    _configure()
    assert weather.refresh_if_due() == "failed"


@pytest.mark.parametrize("args", [("1", "", ""), ("x", "1", "a"), ("91", "1", "a"), ("1", "1", "a\nb")])
def test_bad_settings_are_refused(test_db, args):
    with pytest.raises(ValueError):
        weather.save_config(*args)


def test_panel_and_settings_screen(test_db, qtbot, monkeypatch):
    from views.settings.settings_weather import WeatherScreen
    from views.widgets.weather_panel import WeatherPanel
    monkeypatch.setattr(weather.requests, "get",
                        lambda *a, **k: _Response(_payload(datetime.now(), 30, [12, 22])))
    panel = WeatherPanel()
    qtbot.addWidget(panel)
    panel.refresh()
    assert "Settings" in panel.status.text()

    screen = WeatherScreen()
    qtbot.addWidget(screen)
    screen.latitude.setText("-37.81")
    screen.longitude.setText("144.96")
    screen.contact.setText("shop.example")
    screen._save()
    panel.refresh()
    qtbot.waitUntil(lambda: panel.status.text().startswith("Updated"))
    assert panel.days.count() >= 1


def test_an_existing_database_gets_the_table(test_db, db_conn):
    from database.migrations import apply_migrations
    db_conn.execute("DROP TABLE weather_forecasts")
    db_conn.execute("DELETE FROM migration_log WHERE version >= 92")
    db_conn.execute("UPDATE db_meta SET version = 91")
    db_conn.commit()
    apply_migrations()
    assert db_conn.execute("SELECT COUNT(*) FROM weather_forecasts").fetchone()[0] == 0


def test_a_failed_fetch_is_not_retried_every_minute(test_db, qtbot, monkeypatch):
    from views.widgets.weather_panel import WeatherPanel
    calls = []

    def get(*a, **k):
        calls.append(1)
        raise OSError("offline")

    monkeypatch.setattr(weather.requests, "get", get)
    _configure()
    panel = WeatherPanel()
    qtbot.addWidget(panel)
    panel.refresh()
    qtbot.waitUntil(lambda: panel.status.text().startswith("⚠"))
    panel.refresh()
    assert len(calls) == 1
    assert panel.status.text().startswith("⚠")
