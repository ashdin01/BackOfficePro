"""Home-screen panel: the coming days' weather."""
import queue
import threading
from datetime import date, datetime, timedelta

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

import config.styles as styles
from controllers import weather_controller as weather

_ICONS = (("thunder", "⛈"), ("snow", "🌨"), ("sleet", "🌨"), ("rain", "🌧"), ("fog", "🌫"),
          ("partlycloudy", "⛅"), ("cloudy", "☁"), ("fair", "🌤"), ("clearsky", "☀"))

RETRY_AFTER_FAILURE = timedelta(minutes=30)


def icon_for(symbol: str) -> str:
    return next((icon for key, icon in _ICONS if key in (symbol or "")), "–")


class WeatherPanel(QFrame):
    """Fetching runs on a thread that only fills a queue, as in HealthPanel."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._running = False
        self._failed_at = None
        self._results: queue.Queue = queue.Queue()
        self.setStyleSheet(
            f"WeatherPanel {{ background: {styles.CLR_BG_PANEL}; border-radius: 8px; "
            f"border-left: 4px solid {styles.CLR_BLUE}; }}")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 10)
        outer.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(self._label("Weather", 12, styles.CLR_EXTRA_DIM))
        self.status = self._label("", 11, styles.CLR_MUTED)
        head.addWidget(self.status)
        head.addStretch()
        head.addWidget(self._label(weather.ATTRIBUTION, 10, styles.CLR_EXTRA_DIM))
        outer.addLayout(head)
        self.days = QHBoxLayout()
        self.days.setSpacing(4)
        outer.addLayout(self.days)

        self._poll = QTimer(self)
        self._poll.timeout.connect(self._drain)
        self._poll.start(300)
        # Keeps a screen left open up to date.
        self._hourly = QTimer(self)
        self._hourly.timeout.connect(self.refresh)
        self._hourly.start(3_600_000)

    @staticmethod
    def _label(text, size, colour):
        lbl = QLabel(text)
        lbl.setStyleSheet(f"font-size: {size}px; color: {colour}; background: transparent;")
        return lbl

    def refresh(self):
        failed = self._failed_at is not None
        self.show_forecast(failed)           # what is saved, straight away
        if self._running or not weather.is_configured():
            return
        if failed and datetime.now() - self._failed_at < RETRY_AFTER_FAILURE:
            return
        self._running = True
        threading.Thread(target=lambda: self._results.put(weather.refresh_if_due()),
                         daemon=True, name="weather").start()

    def _drain(self):
        try:
            result = self._results.get_nowait()
        except queue.Empty:
            return
        self._running = False
        self._failed_at = datetime.now() if result == "failed" else None
        self.show_forecast(failed=result == "failed")

    def show_forecast(self, failed=False):
        while self.days.count():
            item = self.days.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if not weather.is_configured():
            self.status.setText("Set up in Settings ▸ Weather")
            return
        forecast = weather.get_forecast()
        if forecast:
            fetched = datetime.fromisoformat(forecast[0]["fetched_at"])
            when = f"{fetched:%H:%M}" if fetched.date() == date.today() else f"{fetched:%a %d %b}"
            self.status.setText(f"⚠ Could not update · from {when}" if failed else f"Updated {when}")
        else:
            self.status.setText("⚠ Could not get the forecast" if failed else "Fetching…")
        for d in forecast:
            day = date.fromisoformat(d["forecast_date"])
            name = "Today" if day == date.today() else f"{day:%a} {day.day}"
            rain = f"{d['rain_mm']:.0f} mm" if d["rain_mm"] >= 0.5 else ""
            self.days.addWidget(self._day_cell(name, d, rain), 1)

    def _day_cell(self, name, d, rain) -> QWidget:
        """One column. The weather symbols differ in height, so each sits in a box
        of fixed height to keep the temperatures level across the days."""
        cell = QWidget()
        cell.setStyleSheet("background: transparent;")
        column = QVBoxLayout(cell)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        temps = (f"<b>{d['temp_max']:.0f}°</b> "
                 f"<span style='color:{styles.CLR_MUTED}'>{d['temp_min']:.0f}°</span>")
        for text, size, colour, height in (
                (name, 11, styles.CLR_MUTED, 16),
                (icon_for(d["symbol"]), 20, styles.CLR_TEXT, 32),
                (temps, 13, styles.CLR_TEXT, 20),
                (rain, 11, styles.CLR_BLUE, 16)):
            lbl = self._label(text, size, colour)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setFixedHeight(height)
            column.addWidget(lbl)
        return cell
