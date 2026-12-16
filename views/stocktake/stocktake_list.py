import logging

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QTableWidget, QTableWidgetItem, QLabel, QHeaderView,
    QMessageBox, QDialog, QFormLayout, QLineEdit, QComboBox, QTextEdit
)
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QKeySequence, QShortcut
from utils.error_dialog import show_error
from views.base_view import BaseView
import controllers.stocktake_controller as stocktake_ctrl
import controllers.department_controller as dept_ctrl
import controllers.supplier_controller as supplier_ctrl
from utils.dates import local_timestamp


class StocktakeList(BaseView):
    def __init__(self):
        super().__init__()
        self._build_ui()
        self.load()

    def _build_ui(self):
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        lbl = QLabel("<b>Stocktake Sessions</b>")
        top.addWidget(lbl)
        top.addStretch()
        btn_new = QPushButton("&New Session")
        btn_new.setFixedHeight(32)
        btn_new.clicked.connect(self._new_session)
        top.addWidget(btn_new)
        layout.addLayout(top)

        self.table = QTableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels([
            "ID", "Label", "Scope", "Status", "Lines", "Started"
        ])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.doubleClicked.connect(self._open_session)
        self.table.setColumnWidth(0, 50)
        layout.addWidget(self.table)

        self.status = QLabel("")
        layout.addWidget(self.status)

        QShortcut(QKeySequence("N"), self, self._new_session)
        QShortcut(QKeySequence("Return"), self, self._open_session)

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(10000)
        self._refresh_timer.timeout.connect(self._auto_refresh)

    def showEvent(self, event):
        super().showEvent(event)
        self.load()
        self._refresh_timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._refresh_timer.stop()

    def _auto_refresh(self):
        # Nobody asked for this refresh, so a failure is logged, not shown.
        try:
            self._load()
        except Exception:
            logging.warning("Stocktake list auto-refresh failed", exc_info=True)

    def _load(self):
        rows = stocktake_ctrl.get_all_sessions()
        self.table.setRowCount(0)
        for row in rows:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem(str(row['id'])))
            self.table.setItem(r, 1, QTableWidgetItem(row['label']))
            if row['supplier_name']:
                scope = f"Supplier: {row['supplier_name']}"
            elif row['dept_name'] and row['group_name']:
                scope = f"{row['dept_name']} > {row['group_name']}"
            else:
                scope = row['dept_name'] or 'All Departments'
            self.table.setItem(r, 2, QTableWidgetItem(scope))
            status_item = QTableWidgetItem(row['status'])
            status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if row['status'] == 'OPEN':
                status_item.setForeground(Qt.GlobalColor.green)
            self.table.setItem(r, 3, status_item)
            lines_item = QTableWidgetItem(str(row['line_count']))
            lines_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(r, 4, lines_item)
            self.table.setItem(r, 5, QTableWidgetItem(local_timestamp(row['started_at'])[:16]))
            self.table.item(r, 0).setData(Qt.ItemDataRole.UserRole, row['id'])
        self.status.setText(f"{self.table.rowCount()} sessions")

    def _new_session(self):
        dlg = NewSessionDialog(parent=self)
        if dlg.exec():
            self.load()
            # Auto-open the new session
            session_id = dlg.created_id
            if session_id:
                self._open_by_id(session_id)

    def _open_session(self):
        row = self.table.currentRow()
        if row < 0:
            return
        session_id = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        self._open_by_id(session_id)

    def _open_by_id(self, session_id):
        from views.stocktake.stocktake_session import StocktakeSession
        self.session_win = StocktakeSession(session_id=session_id, on_close=self.load)
        self.session_win.show()


class NewSessionDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New Stocktake Session")
        self.setMinimumWidth(420)
        self.created_id = None
        self._depts = dept_ctrl.get_all()
        self._suppliers = supplier_ctrl.get_all()
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)

        self.label = QLineEdit()
        self.label.setPlaceholderText("e.g. Full Stocktake March 2026")

        self.scope_type = QComboBox()
        self.scope_type.addItems(["Department", "Supplier"])
        self.scope_type.currentIndexChanged.connect(self._on_scope_type_changed)

        self.dept = QComboBox()
        self.dept.addItem("All Departments", None)
        for d in self._depts:
            self.dept.addItem(d['name'], d['id'])

        self.group = QComboBox()
        self.group.addItem("All Groups", None)
        self.group.setEnabled(False)

        self.dept.currentIndexChanged.connect(self._on_dept_changed)

        self.supplier = QComboBox()
        for s in self._suppliers:
            self.supplier.addItem(s['name'], s['id'])

        self.notes = QTextEdit()
        self.notes.setMaximumHeight(60)
        self.notes.setPlaceholderText("Optional notes...")

        form.addRow("Label *",      self.label)
        form.addRow("Stocktake By", self.scope_type)
        form.addRow("Department",   self.dept)
        form.addRow("Group",        self.group)
        form.addRow("Supplier",     self.supplier)
        form.addRow("Notes",        self.notes)
        layout.addLayout(form)
        self._form = form
        self._on_scope_type_changed()

        layout.addSpacing(8)
        btns = QHBoxLayout()
        ok_btn = QPushButton("Create Session")
        ok_btn.setFixedHeight(33)
        ok_btn.clicked.connect(self._create)
        cancel_btn = QPushButton("Cancel  [Esc]")
        cancel_btn.setFixedHeight(33)
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(ok_btn)
        btns.addWidget(cancel_btn)
        layout.addLayout(btns)

        from PyQt6.QtGui import QShortcut, QKeySequence
        QShortcut(QKeySequence("Escape"), self, self.reject)
        self.label.setFocus()

    def _on_scope_type_changed(self):
        by_supplier = self.scope_type.currentText() == "Supplier"
        self._form.setRowVisible(self.dept, not by_supplier)
        self._form.setRowVisible(self.group, not by_supplier)
        self._form.setRowVisible(self.supplier, by_supplier)

    def _on_dept_changed(self):
        dept_id = self.dept.currentData()
        self.group.clear()
        if dept_id is None:
            self.group.addItem("All Groups", None)
            self.group.setEnabled(False)
        else:
            groups = dept_ctrl.get_groups_by_department(dept_id)
            self.group.addItem("All Groups", None)
            for g in groups:
                self.group.addItem(g['name'], g['id'])
            self.group.setEnabled(bool(groups))

    def _create(self):
        label = self.label.text().strip()
        if not label:
            QMessageBox.warning(self, "Validation", "Please enter a label for this session.")
            return

        by_supplier = self.scope_type.currentText() == "Supplier"
        if by_supplier and self.supplier.currentData() is None:
            QMessageBox.warning(self, "Validation", "Please select a supplier.")
            return

        try:
            self.created_id = stocktake_ctrl.create_session(
                label=label,
                department_id=None if by_supplier else self.dept.currentData(),
                group_id=None if by_supplier else self.group.currentData(),
                supplier_id=self.supplier.currentData() if by_supplier else None,
                notes=self.notes.toPlainText(),
            )
            self.accept()
        except Exception as e:
            show_error(self, "Could not create stocktake session.", e)
