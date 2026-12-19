"""Updates screen — check for a newer BackOfficePro, install it, or go back."""
import logging
import queue
import threading
from datetime import datetime

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton,
    QTextEdit, QVBoxLayout, QWidget,
)

import config.styles as styles
from config.settings import APP_VERSION
from utils import updater
from utils.error_dialog import show_error


def _when(iso) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m/%Y at %H:%M")
    except ValueError:
        return iso


class _Worker:
    """Runs one job on a thread. The thread only fills a queue; the screen's own
    timer reads it. A thread that talked to the screen directly could do so after
    the window was closed."""

    def __init__(self):
        self.messages = queue.Queue()

    def run(self, job):
        def _go():
            try:
                result, error = job(lambda done, total: self.messages.put(("progress", done, total))), None
            except Exception as e:              # shown to the user, never lost
                logging.exception("Update step failed")
                result, error = None, e
            self.messages.put(("done", result, error))
        threading.Thread(target=_go, daemon=True).start()


class UpdatesScreen(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Updates")
        self.setMinimumWidth(620)
        self._release = None
        self._busy = False
        self._worker = _Worker()
        self._on_done = None
        self._poll = QTimer(self)
        self._poll.timeout.connect(self._drain)
        self._poll.start(100)
        self._build_ui()
        self._refresh_rollback()
        QShortcut(QKeySequence("Escape"), self, self.close)
        self.check_now()

    # ── layout ────────────────────────────────────────────────────────
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        title = QLabel("Updates")
        title.setStyleSheet("font-size: 18px; font-weight: bold;")
        root.addWidget(title)
        root.addWidget(QLabel(f"You are running BackOfficePro {APP_VERSION}"))

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("font-size: 13px; font-weight: bold;")
        root.addWidget(self.status)

        self.notes = QTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setMaximumHeight(170)
        self.notes.hide()
        root.addWidget(self.notes)

        self.bar = QProgressBar()
        self.bar.hide()
        root.addWidget(self.bar)

        row = QHBoxLayout()
        self.btn_check = QPushButton("Check Now")
        self.btn_check.clicked.connect(self.check_now)
        self.btn_update = QPushButton("Update Now")
        self.btn_update.setEnabled(False)
        self.btn_update.setStyleSheet(
            f"QPushButton {{ background: {styles.CLR_ACCENT}; color: white; font-weight: bold; "
            "border-radius: 4px; padding: 6px 18px; }"
            "QPushButton:disabled { background: #444; color: #999; }")
        self.btn_update.clicked.connect(self.update_now)
        row.addWidget(self.btn_check)
        row.addWidget(self.btn_update)
        row.addStretch()
        root.addLayout(row)

        self.note = QLabel(
            "Updating backs up your data first, then closes BackOfficePro, installs the new "
            "version and reopens it. It takes about a minute. The tills and the mobile app "
            "lose their connection for that time. Nothing updates unless you click the button.")
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color: grey; font-size: 9pt;")
        root.addWidget(self.note)

        self.back_box = QLabel("")
        self.back_box.setWordWrap(True)
        self.back_box.setStyleSheet("color: grey; font-size: 9pt;")
        self.btn_back = QPushButton("")
        self.btn_back.clicked.connect(self.go_back)
        root.addSpacing(8)
        root.addWidget(self.back_box)
        root.addWidget(self.btn_back, alignment=Qt.AlignmentFlag.AlignLeft)
        root.addStretch()

        if not updater.can_self_update():
            self.btn_update.setToolTip("Updating only works in the installed Windows app.")
            self.note.setText("Updating only works in the installed Windows app. "
                              "This copy can check, but not install.")

    # ── state helpers ─────────────────────────────────────────────────
    def _set_busy(self, busy, text=None):
        self._busy = busy
        self.btn_check.setEnabled(not busy)
        self.btn_update.setEnabled(not busy and self._release is not None
                                   and updater.can_self_update())
        self.btn_back.setEnabled(not busy)
        if text is not None:
            self.status.setText(text)
        if not busy:
            self.bar.hide()

    def _on_progress(self, done, total):
        self.bar.show()
        self.bar.setMaximum(max(total, 1))
        self.bar.setValue(done)

    def _run(self, job, on_done, text):
        self._set_busy(True, text)
        self._on_done = on_done
        self._worker.run(job)

    def _drain(self):
        latest = None
        while True:
            try:
                msg = self._worker.messages.get_nowait()
            except queue.Empty:
                break
            if msg[0] == "progress":
                latest = msg
            else:
                done, self._on_done = self._on_done, None
                if done:
                    done(msg[1], msg[2])
        if latest and self._busy:
            self._on_progress(latest[1], latest[2])

    # ── check ─────────────────────────────────────────────────────────
    def check_now(self):
        if self._busy:
            return
        self._run(lambda progress: updater.check_for_update(APP_VERSION),
                  self._checked, "Checking for updates…")

    def _checked(self, release, error):
        self._release = release
        if error:
            self._set_busy(False, str(error))
            return
        if release is None:
            self.notes.hide()
            self._set_busy(False, "✓ You have the latest version.")
            return
        self.notes.setPlainText(f"What's new in {release.version}:\n\n{release.notes}")
        self.notes.show()
        self._set_busy(False, f"BackOfficePro {release.version} is available "
                              f"(released {release.published}).")

    # ── update ────────────────────────────────────────────────────────
    def update_now(self):
        if self._busy or self._release is None:
            return
        if QMessageBox.question(
                self, "Update BackOfficePro",
                f"Update to {self._release.version}?\n\nYour data will be backed up first. "
                "BackOfficePro will close and reopen in about a minute.\n\n"
                "Make sure nobody is in the middle of a sale or a stock count.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        release = self._release

        def job(progress):
            updater.prepare_update(APP_VERSION)
            return updater.download_installer(release, progress)
        self._run(job, lambda path, err: self._install(path, err),
                  "Backing up, then downloading the update…")

    def _install(self, installer, error):
        if error:
            self._set_busy(False, "The update did not start. Nothing has been changed.")
            show_error(self, "Could not update.", error)
            return
        self._hand_over(installer, "Installing — BackOfficePro will reopen by itself…")

    def _hand_over(self, installer, text):
        self.status.setText(text)
        updater.launch_installer(installer)
        QApplication.instance().quit()

    # ── go back ───────────────────────────────────────────────────────
    def _refresh_rollback(self):
        self._plan = updater.rollback_plan()
        if self._plan is None or not updater.can_self_update():
            self.back_box.setText("")
            self.btn_back.hide()
            return
        text = f"Before the last update you were on {self._plan.previous_version}."
        if self._plan.restores:
            names = ", ".join(r["name"] for r in self._plan.restores)
            text += (f" The update changed the database for {names}, so going back puts the "
                     f"data back as it was just before the update ({_when(self._plan.updated_at)}). "
                     "Anything entered since then would be lost. A copy of the current data "
                     "is kept first.")
        else:
            text += " Your data was not changed by the update, so nothing is lost by going back."
        self.back_box.setText(text)
        self.btn_back.setText(f"Go back to {self._plan.previous_version}")
        self.btn_back.show()

    def go_back(self):
        plan = self._plan
        if self._busy or plan is None:
            return
        if plan.problem:
            QMessageBox.critical(self, "Cannot go back", plan.problem)
            return
        lost = ("\n\nData entered since the update will be lost." if plan.restores else "")
        if QMessageBox.warning(
                self, "Go back",
                f"Go back to BackOfficePro {plan.previous_version}?{lost}\n\n"
                "BackOfficePro will close and reopen in about a minute.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return

        def job(progress):
            release = updater.find_release(plan.previous_version, APP_VERSION)
            path = updater.download_installer(release, progress)     # fetch first: if this
            updater.restore_databases(plan)                          # fails, nothing changed
            return path
        self._run(job, self._go_back_install, "Downloading the previous version…")

    def _go_back_install(self, installer, error):
        if error:
            self._set_busy(False, "Going back did not start. Nothing has been changed.")
            show_error(self, "Could not go back.", error)
            return
        updater.clear_state()
        self._hand_over(installer, "Installing — BackOfficePro will reopen by itself…")
