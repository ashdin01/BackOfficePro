"""Backup settings screen — USB and offsite (OneDrive) backup folders."""
import os

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QPushButton, QLabel, QLineEdit, QMessageBox,
    QGroupBox, QSizePolicy, QScrollArea,
)
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtCore import Qt
import config.styles as styles
import controllers.settings_controller as settings_ctrl
from utils.error_dialog import show_error

class BackupScreen(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Backup")
        self.setMinimumWidth(580)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self._fields: dict[str, QLineEdit] = {}
        self._build_ui()
        self._load()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 20)
        outer.setSpacing(16)

        title = QLabel("Backup")
        title.setStyleSheet("font-size: 18px; font-weight: bold;")
        outer.addWidget(title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll_widget = QWidget()
        scroll_layout = QVBoxLayout(scroll_widget)
        scroll_layout.setSpacing(16)
        scroll_layout.setContentsMargins(0, 0, 0, 0)
        scroll.setWidget(scroll_widget)
        outer.addWidget(scroll, stretch=1)

        # ── Backup ────────────────────────────────────────────────────
        backup_group = QGroupBox("Backup")
        backup_group.setStyleSheet("QGroupBox { font-weight: bold; }")
        backup_form = QFormLayout(backup_group)
        backup_form.setContentsMargins(16, 16, 16, 16)
        backup_form.setSpacing(10)
        backup_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        # Extra backup destination — USB / external drive
        folder_row = QHBoxLayout()
        folder_edit = QLineEdit()
        folder_edit.setPlaceholderText("e.g. /media/usb or E:\\Backups — leave blank to disable")
        folder_row.addWidget(folder_edit, stretch=1)
        btn_browse = QPushButton("Browse…")
        btn_browse.setFixedWidth(80)
        btn_browse.clicked.connect(lambda: self._browse_folder("backup_local_path"))
        folder_row.addWidget(btn_browse)
        backup_form.addRow("Also back up to", folder_row)
        self._fields["backup_local_path"] = folder_edit

        folder_note = QLabel(
            "💡 Extra copy written to this folder (e.g. a USB drive) on every app close.\n"
            "    Includes product images. Keeps daily, weekly and monthly copies, with each\n"
            "    store in its own place — other files in the folder are never touched."
        )
        folder_note.setStyleSheet("color: grey; font-size: 8pt;")
        folder_note.setWordWrap(True)
        backup_form.addRow("", folder_note)

        btn_backup_now = QPushButton("Backup Now to Folder")
        btn_backup_now.setFixedHeight(30)
        btn_backup_now.clicked.connect(self._backup_to_folder_now)
        backup_form.addRow("", btn_backup_now)

        # Offsite destination — a folder that OneDrive uploads by itself
        offsite_row = QHBoxLayout()
        offsite_edit = QLineEdit()
        offsite_edit.setPlaceholderText(
            "e.g. C:\\Users\\You\\OneDrive\\BackOfficePro Backups — leave blank to disable")
        offsite_edit.setMinimumWidth(360)
        offsite_row.addWidget(offsite_edit, stretch=1)
        btn_browse_offsite = QPushButton("Browse…")
        btn_browse_offsite.setFixedWidth(80)
        btn_browse_offsite.clicked.connect(lambda: self._browse_folder("backup_offsite_path"))
        offsite_row.addWidget(btn_browse_offsite)
        backup_form.addRow("Offsite folder", offsite_row)
        self._fields["backup_offsite_path"] = offsite_edit

        offsite_note = QLabel(
            "💡 Choose a folder inside OneDrive. The database and product images are copied\n"
            "    there on every app close, and OneDrive uploads them by itself.\n"
            "    Don't share this folder with anyone: it holds all your business data."
        )
        offsite_note.setStyleSheet("color: grey; font-size: 8pt;")
        offsite_note.setWordWrap(True)
        backup_form.addRow("", offsite_note)

        btn_offsite_now = QPushButton("Backup Now to Offsite Folder")
        btn_offsite_now.setFixedHeight(30)
        btn_offsite_now.clicked.connect(self._backup_to_offsite_now)
        backup_form.addRow("", btn_offsite_now)
        scroll_layout.addWidget(backup_group)

        scroll_layout.addStretch()

        # ── Buttons ────────────────────────────────────────────────────
        btn_row = QHBoxLayout()
        btn_row.addStretch()

        btn_cancel = QPushButton("Cancel  [Esc]")
        btn_cancel.setFixedHeight(34)
        btn_cancel.clicked.connect(self.close)

        btn_save = QPushButton("Save  [Ctrl+S]")
        btn_save.setFixedHeight(34)
        btn_save.setStyleSheet(
            f"QPushButton {{ background: {styles.CLR_ACCENT}; color: white; border: none; "
            f"border-radius: 4px; padding: 0 18px; font-weight: bold; }}"
            f"QPushButton:hover {{ background: {styles.CLR_ACCENT_HOVER}; }}"
        )
        btn_save.clicked.connect(self._save)

        btn_row.addWidget(btn_cancel)
        btn_row.addSpacing(8)
        btn_row.addWidget(btn_save)
        outer.addLayout(btn_row)

        QShortcut(QKeySequence("Ctrl+S"), self, self._save)
        QShortcut(QKeySequence("Escape"), self, self.close)

    def _load(self):
        settings = settings_ctrl.get_all_settings()
        for key, edit in self._fields.items():
            edit.setText(settings.get(key, ""))

    def _save(self):
        for key, edit in self._fields.items():
            settings_ctrl.set_setting(key, edit.text().strip())

        QMessageBox.information(self, "Saved", "Backup settings saved successfully.")
        self.close()

    def _browse_folder(self, key):
        from PyQt6.QtWidgets import QFileDialog
        start = self._fields[key].text().strip() or os.path.expanduser("~")
        folder = QFileDialog.getExistingDirectory(self, "Choose Backup Folder", start)
        if folder:
            self._fields[key].setText(folder)

    def _backup_to_folder_now(self):
        self._backup_now("backup_local_path", "backup_to_local_path",
                         "Choose a backup folder first (e.g. your USB drive).")

    def _backup_to_offsite_now(self):
        self._backup_now("backup_offsite_path", "backup_to_offsite_path",
                         "Choose a folder inside OneDrive first.")

    def _backup_now(self, key, action, empty_message):
        path = self._fields[key].text().strip()
        settings_ctrl.set_setting(key, path)
        if not path:
            QMessageBox.warning(self, "No Folder Selected", empty_message)
            return
        try:
            import controllers.backup_controller as backup_ctrl
            ok, msg = getattr(backup_ctrl, action)()
            if ok:
                QMessageBox.information(self, "Backup Complete", msg)
            else:
                QMessageBox.critical(self, "Backup Failed", msg)
        except Exception as e:
            show_error(self, "Could not back up to folder.", e)
