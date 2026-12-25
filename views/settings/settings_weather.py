"""Weather screen — where the shop is, and the contact MET Norway asks for."""
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QVBoxLayout, QWidget,
)

from controllers import weather_controller as weather


class WeatherScreen(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Weather")
        self.setMinimumWidth(520)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 20)
        outer.setSpacing(14)
        title = QLabel("Weather")
        title.setStyleSheet("font-size: 18px; font-weight: bold;")
        outer.addWidget(title)
        intro = QLabel(
            "Shows the coming days' forecast on the home screen, from MET Norway "
            "(free). Their terms require a contact with each request, such as your "
            "business website or email; it is sent to them with the location. "
            "Read the terms at api.met.no/doc/TermsOfService before switching it on. "
            "Clear all three boxes to switch the weather off.")
        intro.setWordWrap(True)
        intro.setStyleSheet("color: grey; font-size: 9pt;")
        outer.addWidget(intro)

        cfg = weather.get_config()
        form = QFormLayout()
        self.latitude = QLineEdit(cfg[weather.LAT_KEY])
        self.latitude.setPlaceholderText("e.g. -37.81")
        self.longitude = QLineEdit(cfg[weather.LON_KEY])
        self.longitude.setPlaceholderText("e.g. 144.96")
        self.contact = QLineEdit(cfg[weather.CONTACT_KEY])
        self.contact.setPlaceholderText("Website or email")
        form.addRow("Latitude", self.latitude)
        form.addRow("Longitude", self.longitude)
        form.addRow("Contact", self.contact)
        outer.addLayout(form)

        row = QHBoxLayout()
        row.addStretch()
        btn_cancel = QPushButton("Cancel  [Esc]")
        btn_cancel.clicked.connect(self.close)
        row.addWidget(btn_cancel)
        btn_save = QPushButton("Save  [Ctrl+S]")
        btn_save.clicked.connect(self._save)
        row.addWidget(btn_save)
        outer.addLayout(row)
        QShortcut(QKeySequence("Escape"), self, self.close)
        QShortcut(QKeySequence("Ctrl+S"), self, self._save)

    def _save(self):
        try:
            weather.save_config(self.latitude.text(), self.longitude.text(), self.contact.text())
        except ValueError as e:
            QMessageBox.warning(self, "Weather", str(e))
            return
        self.close()
