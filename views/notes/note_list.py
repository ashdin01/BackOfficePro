from datetime import date

from PyQt6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QFormLayout, QPushButton, QTableWidget,
    QTableWidgetItem, QLabel, QHeaderView, QDialog, QDialogButtonBox,
    QPlainTextEdit, QDateEdit, QCheckBox, QMessageBox,
)
from PyQt6.QtCore import Qt, QDate

import controllers.note_controller as note_ctrl
import config.styles as styles
from utils.keyboard_mixin import KeyboardMixin
from views.base_view import BaseView


class NoteDialog(QDialog):
    def __init__(self, note_id=None, parent=None):
        super().__init__(parent)
        self.note_id = note_id
        existing = note_ctrl.get_by_id(note_id) if note_id else None
        self.setWindowTitle("Edit Note" if note_id else "Add Note")
        self.setMinimumWidth(480)
        form = QFormLayout(self)
        self.text = QPlainTextEdit(existing["note"] if existing else "")
        self.text.setPlaceholderText("e.g. Add Easter trading hours to Google Maps")
        self.text.setTabChangesFocus(True)
        self.text.setFixedHeight(90)
        form.addRow("Description *", self.text)
        due = date.fromisoformat(existing["due_date"]) if existing else date.today()
        self.due = QDateEdit(QDate(due.year, due.month, due.day))
        self.due.setCalendarPopup(True)
        self.due.setDisplayFormat("ddd d MMM yyyy")
        form.addRow("Action date *", self.due)
        hint = QLabel(f"Shows in Upcoming Tasks on the Home screen "
                      f"{note_ctrl.REMINDER_DAYS} days before the action date.")
        hint.setStyleSheet(styles.STYLE_LABEL_MUTED)
        hint.setWordWrap(True)
        form.addRow(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.text.setFocus()

    def _save(self):
        try:
            self.note_id = note_ctrl.save(
                self.note_id, self.text.toPlainText(), self.due.date().toPyDate())
        except ValueError as e:
            QMessageBox.warning(self, "Note", str(e))
            return
        self.accept()


class NoteList(KeyboardMixin, BaseView):
    def __init__(self):
        super().__init__()
        self._build_ui()
        self.load()

    def showEvent(self, event):
        super().showEvent(event)
        self.load()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        title = QLabel("Notes")
        title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {styles.CLR_TEXT};")
        top.addWidget(title)
        top.addStretch()
        self.show_done = QCheckBox("Show done")
        self.show_done.toggled.connect(lambda _: self.load())
        top.addWidget(self.show_done)
        add = QPushButton("+ Add Note")
        add.setFixedHeight(32)
        add.clicked.connect(self._add)
        top.addWidget(add)
        layout.addLayout(top)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Action date", "Description", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 160)
        self.table.setColumnWidth(2, 110)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.doubleClicked.connect(self._edit)
        layout.addWidget(self.table)

        row = QHBoxLayout()
        for label, slot in (("Edit", self._edit), ("Done / not done", self._toggle_done),
                            ("Delete", self._delete)):
            button = QPushButton(label)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)
        self.setup_keyboard(table=self.table)

    def _load(self):
        today = date.today().isoformat()
        self.table.setRowCount(0)
        for note in note_ctrl.get_all(include_done=self.show_done.isChecked()):
            r = self.table.rowCount()
            self.table.insertRow(r)
            if note["done_at"]:
                status = "Done"
            elif note["due_date"] < today:
                status = "Overdue"
            else:
                status = "Due today" if note["due_date"] == today else "Open"
            due = QTableWidgetItem(f"{date.fromisoformat(note['due_date']):%a %d %b %Y}")
            due.setData(Qt.ItemDataRole.UserRole, note["id"])
            self.table.setItem(r, 0, due)
            text = QTableWidgetItem(" ".join(note["note"].split()))
            text.setToolTip(note["note"])
            self.table.setItem(r, 1, text)
            self.table.setItem(r, 2, QTableWidgetItem(status))

    def _selected_id(self):
        row = self.table.currentRow()
        return None if row < 0 else self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)

    def _add(self):
        if NoteDialog(parent=self).exec() == QDialog.DialogCode.Accepted:
            self.load()

    def _edit(self):
        note_id = self._selected_id()
        if note_id and NoteDialog(note_id, self).exec() == QDialog.DialogCode.Accepted:
            self.load()

    def _toggle_done(self):
        note_id = self._selected_id()
        if note_id:
            note_ctrl.set_done(note_id, not note_ctrl.get_by_id(note_id)["done_at"])
            self.load()

    def _delete(self):
        note_id = self._selected_id()
        if note_id and QMessageBox.question(
                self, "Delete note", "Delete this note?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            note_ctrl.delete(note_id)
            self.load()
