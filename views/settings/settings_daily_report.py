"""Daily Report settings — the manager's email address and automatic sending."""
import subprocess
import sys

from PyQt6.QtCore import QTime, Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTimeEdit, QVBoxLayout, QWidget,
)

import config.styles as styles
import controllers.daily_report_controller as report_ctrl
import controllers.settings_controller as settings_ctrl
from utils.error_dialog import show_error
from utils.validators import validate_email

TASK_NAME = "BackOfficePro Daily Report"


def _can_schedule() -> bool:
    """The one-click schedule needs Windows and the installed app."""
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


class DailyReportScreen(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Daily Report")
        self.setMinimumWidth(580)
        self._build_ui()
        self._load()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 20)
        outer.setSpacing(16)

        title = QLabel("Daily Sales Report")
        title.setStyleSheet("font-size: 18px; font-weight: bold;")
        outer.addWidget(title)

        group = QGroupBox("Email")
        form = QFormLayout(group)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(10)
        self.enabled = QCheckBox("Email yesterday's sales report automatically")
        form.addRow("", self.enabled)
        self.email = QLineEdit()
        self.email.setPlaceholderText("Store manager's email address")
        self.email.setMinimumWidth(340)
        form.addRow("Send to", self.email)
        self.last_sent = QLabel("")
        self.last_sent.setStyleSheet("color: grey;")
        form.addRow("Last sent", self.last_sent)
        row = QHBoxLayout()
        preview = QPushButton("Preview PDF")
        preview.clicked.connect(self._preview)
        test = QPushButton("Send test now")
        test.clicked.connect(self._send_test)
        row.addWidget(preview)
        row.addWidget(test)
        row.addStretch()
        form.addRow("", row)
        note = QLabel("Uses the Microsoft 365 email set up under Purchase Orders. Preview and "
                      "test use the most recent day that has sales.")
        note.setWordWrap(True)
        note.setStyleSheet("color: grey; font-size: 8pt;")
        form.addRow("", note)
        outer.addWidget(group)

        sched = QGroupBox("Send at a set time")
        sform = QFormLayout(sched)
        sform.setContentsMargins(16, 16, 16, 16)
        sform.setSpacing(10)
        self.time = QTimeEdit(QTime(6, 30))
        self.time.setDisplayFormat("h:mm AP")
        sform.addRow("Every day at", self.time)
        self.schedule_btn = QPushButton("Schedule on this PC")
        self.schedule_btn.clicked.connect(self._schedule)
        self.schedule_btn.setEnabled(_can_schedule())
        sform.addRow("", self.schedule_btn)
        help_text = ("Press once, on the shop PC. It adds a Windows scheduled task that runs a "
                     "little after the 6am ATRIA import, imports the sales if that didn't, and "
                     "sends the report if the email is switched on. The PC must be on and signed "
                     "in; BackOfficePro does not need to be open. After an update, open "
                     "BackOfficePro once and the task moves to the new version.")
        if not _can_schedule():
            help_text += " (Available in the installed app on Windows.)"
        help_lbl = QLabel(help_text)
        help_lbl.setWordWrap(True)
        help_lbl.setStyleSheet("color: grey; font-size: 8pt;")
        sform.addRow("", help_lbl)
        outer.addWidget(sched)
        outer.addStretch()

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel  [Esc]")
        cancel.clicked.connect(self.close)
        save = QPushButton("Save  [Ctrl+S]")
        save.setStyleSheet(
            f"QPushButton {{ background: {styles.CLR_ACCENT}; color: white; border: none; "
            f"border-radius: 4px; padding: 8px 18px; font-weight: bold; }}")
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        outer.addLayout(buttons)
        QShortcut(QKeySequence("Ctrl+S"), self, self._save)
        QShortcut(QKeySequence("Escape"), self, self.close)

    def _load(self):
        self.enabled.setChecked(report_ctrl.is_enabled())
        self.email.setText(settings_ctrl.get_setting(report_ctrl.EMAIL_KEY, ""))
        self.last_sent.setText(settings_ctrl.get_setting(report_ctrl.SENT_KEY, "") or "Never")

    def _address(self):
        """The validated address, or None after explaining what is wrong."""
        try:
            return validate_email(self.email.text())
        except ValueError as e:
            QMessageBox.warning(self, "Email address", str(e))
            return None

    def _save(self):
        address = self._address()
        if address is None:
            return
        if self.enabled.isChecked() and not address:
            QMessageBox.warning(self, "Email address", "Enter the address to send the report to.")
            return
        settings_ctrl.set_setting(report_ctrl.EMAIL_KEY, address)
        settings_ctrl.set_setting(report_ctrl.ENABLED_KEY, "1" if self.enabled.isChecked() else "0")
        QMessageBox.information(self, "Saved", "Daily report settings saved.")
        self.close()

    def _preview(self):
        day = report_ctrl.latest_sale_date()
        if day is None:
            QMessageBox.information(self, "Preview", "No sales have been imported yet.")
            return
        try:
            QDesktopServices.openUrl(QUrl.fromLocalFile(report_ctrl.generate_pdf(day)))
        except Exception as e:
            show_error(self, "Could not create the report.", e)

    def _send_test(self):
        address = self._address()
        if address is None:
            return
        if not address:
            QMessageBox.warning(self, "Email address", "Enter the address to send the test to.")
            return
        day = report_ctrl.latest_sale_date()
        if day is None:
            QMessageBox.information(self, "Send test", "No sales have been imported yet.")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        error = None
        try:
            report_ctrl.send_report(day, address)
        except Exception as e:
            error = e
        finally:
            QApplication.restoreOverrideCursor()
        if error is not None:
            show_error(self, "Could not send the test report.", error)
        else:
            QMessageBox.information(self, "Sent", f"Report for {day:%A %d %B} sent to {address}.")

    def _schedule(self):
        at = self.time.time().toString("HH:mm")
        command = ["schtasks", "/Create", "/F", "/TN", TASK_NAME, "/SC", "DAILY", "/ST", at,
                   "/TR", f'"{sys.executable}" --daily-report']
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=30,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as e:
            show_error(self, "Could not create the scheduled task.", e)
            return
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            QMessageBox.warning(self, "Not scheduled", f"Windows did not create the task.\n\n{detail}")
        else:
            QMessageBox.information(
                self, "Scheduled",
                f"Every day at {self.time.text()}, BackOfficePro will import any missing sales.\n\n"
                "To get the report emailed too, make sure the automatic email is ticked and saved.")
