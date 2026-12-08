from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QTableWidget, QTableWidgetItem, QLabel, QHeaderView,
    QComboBox, QMenu, QMessageBox, QTabWidget, QFrame
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction, QKeySequence, QShortcut, QColor
from config.constants import PO_STATUSES
import config.styles as styles
import controllers.purchase_order_controller as po_ctrl
from views.base_view import BaseView
from views.widgets.search_bar import SearchBar


class POList(BaseView):
    def __init__(self):
        super().__init__()
        self._receive_windows = {}   # po_id -> open POReceive window
        self._build_ui()
        self._startup_cleanup()
        self.load()

    def _startup_cleanup(self):
        """Delete old cancelled POs silently on startup."""
        try:
            deleted = po_ctrl.cleanup_old_pos()
            if deleted:
                print(f"[PO Cleanup] Removed {deleted} old cancelled PO(s)")
        except Exception:
            import logging
            logging.warning("PO startup cleanup failed — continuing", exc_info=True)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # ── Tabs: Active | Archive ────────────────────────────────────
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet(f"""
            QTabWidget::pane {{ border: none; }}
            QTabBar::tab {{
                padding: 8px 24px;
                font-size: 12px;
                font-weight: bold;
            }}
            QTabBar::tab:selected {{ color: {styles.CLR_SUCCESS_ALT}; border-bottom: 2px solid {styles.CLR_SUCCESS_ALT}; }}
        """)

        # ── Active tab ────────────────────────────────────────────────
        active_widget = QWidget()
        active_layout = QVBoxLayout(active_widget)
        active_layout.setContentsMargins(12, 12, 12, 8)

        self.active_table = self._make_table()
        self.active_table.doubleClicked.connect(self._open)
        self.active_table.selectionModel().selectionChanged.connect(
            self._on_selection_changed)
        self.active_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.active_table.customContextMenuRequested.connect(self._show_context_menu)
        active_layout.addWidget(self.active_table)

        self.active_status = QLabel("")
        self.active_status.setStyleSheet(f"color:{styles.CLR_MUTED}; font-size:11px; padding:4px 0;")
        active_layout.addWidget(self.active_status)

        # ── Active bottom buttons ─────────────────────────────────────
        active_btns = QHBoxLayout()
        self.btn_new     = self._btn("＋ New PO  [Ctrl+N]",     styles.CLR_ACCENT, self._create)
        self.btn_open    = self._btn("📋 Open PO  [Ctrl+O]",    "#37474f", self._open)
        self.btn_receive = self._btn("📦 Receive PO  [Ctrl+R]", styles.CLR_SUCCESS_DARK, self._open_receive)
        self.btn_close_po = self._btn("✓ Close PO",             "#5d4037", self._close_po)
        self.btn_close_po.setToolTip(
            "Archive a RECEIVED market order, or close a PARTIAL PO as not fully supplied")
        self.btn_cancel  = self._btn("✕ Cancel PO",             "#7f1d1d", self._cancel_po)
        self.btn_update_po = self._btn("✔ Update PO  [Ctrl+U]", "#5d4037", self._update_po)
        self.btn_update_po.setToolTip(
            "Mark a PARTIAL PO as fully RECEIVED — only available when at least one item has been received")
        self.btn_update_po.setEnabled(False)
        for b in [self.btn_new, self.btn_open, self.btn_receive,
                  self.btn_close_po, self.btn_cancel, self.btn_update_po]:
            active_btns.addWidget(b)
        active_btns.addStretch()
        active_layout.addLayout(active_btns)

        self.tabs.addTab(active_widget, "📋  Active Orders")

        # ── Archive tab ───────────────────────────────────────────────
        archive_widget = QWidget()
        archive_layout = QVBoxLayout(archive_widget)
        archive_layout.setContentsMargins(12, 12, 12, 8)

        # Archive filter
        arch_filter_row = QHBoxLayout()
        arch_filter_row.addWidget(QLabel("Filter:"))
        self.archive_filter = QComboBox()
        self.archive_filter.addItem("All Archived", None)
        self.archive_filter.addItem("Received",     "RECEIVED")
        self.archive_filter.addItem("Closed (RO)",  "CLOSED")
        self.archive_filter.addItem("Cancelled",    "CANCELLED")
        self.archive_filter.currentIndexChanged.connect(self._load_archive)
        arch_filter_row.addWidget(self.archive_filter)

        self.archive_search = SearchBar("Search by supplier…", interval=300)
        self.archive_search.search_changed.connect(self._load_archive)
        arch_filter_row.addWidget(self.archive_search, 1)

        archive_layout.addLayout(arch_filter_row)

        self.archive_table = self._make_table()
        self.archive_table.doubleClicked.connect(self._open_archive)
        archive_layout.addWidget(self.archive_table)

        self.archive_status = QLabel("")
        self.archive_status.setStyleSheet(f"color:{styles.CLR_MUTED}; font-size:11px; padding:4px 0;")
        archive_layout.addWidget(self.archive_status)

        # Archive bottom buttons
        archive_btns = QHBoxLayout()
        btn_view_arch = self._btn("📋 View PO", "#37474f", self._open_archive)
        archive_btns.addWidget(btn_view_arch)
        archive_btns.addStretch()
        archive_layout.addLayout(archive_btns)

        self.tabs.addTab(archive_widget, "🗄  Archive")
        self.tabs.currentChanged.connect(self._on_tab_changed)

        layout.addWidget(self.tabs)

        # ── Hotkeys ───────────────────────────────────────────────────
        QShortcut(QKeySequence("Ctrl+N"), self, self._create)
        QShortcut(QKeySequence("Ctrl+O"), self, self._open)
        QShortcut(QKeySequence("Ctrl+R"), self, self._open_receive)
        QShortcut(QKeySequence("Ctrl+U"), self, self._update_po)
        QShortcut(QKeySequence("Return"),  self, self._open)
        QShortcut(QKeySequence("Enter"),   self, self._open)

    def _make_table(self):
        t = QTableWidget()
        t.setColumnCount(7)
        t.setHorizontalHeaderLabels([
            "PO Number", "Type", "Supplier", "Status", "Delivery Date", "Created", "Notes"
        ])
        t.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        t.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        t.setAlternatingRowColors(True)
        t.verticalHeader().setVisible(False)
        t.setColumnWidth(0, 110)
        t.setColumnWidth(1, 55)
        t.setColumnWidth(3, 90)
        t.setColumnWidth(4, 110)
        t.setColumnWidth(5, 100)
        return t

    def _btn(self, label, color, slot):
        b = QPushButton(label)
        b.setFixedHeight(34)
        b.setStyleSheet(f"""
            QPushButton {{
                background: {color}; color: white; border: none;
                border-radius: 4px; padding: 0 14px;
                font-weight: bold; font-size: 11px;
            }}
            QPushButton:hover {{ opacity: 0.85; }}
        """)
        b.clicked.connect(slot)
        return b

    def _on_selection_changed(self):
        """Enable/disable Update PO button based on current selection."""
        po_id, status = self._get_selected()
        if po_id is None or status != "PARTIAL":
            self.btn_update_po.setEnabled(False)
            return
        received_count = po_ctrl.get_received_line_count(po_id)
        self.btn_update_po.setEnabled(received_count > 0)

    def _on_tab_changed(self, idx):
        if idx == 1:
            self._load_archive()

    # ── Data loading ──────────────────────────────────────────────────

    def _load(self):
        # Remember the currently selected PO so we can restore it after refresh
        prev_id = None
        cur = self.active_table.currentRow()
        if cur >= 0:
            item = self.active_table.item(cur, 0)
            if item:
                prev_id = item.data(Qt.ItemDataRole.UserRole)

        rows = po_ctrl.get_all_pos(archived=False)
        self._populate_table(self.active_table, rows)

        # Colour-code status and type columns
        status_colours = {
            'DRAFT':   '#888888',
            'SENT':    styles.CLR_BLUE,
            'PARTIAL': styles.CLR_ORANGE,
            'RECEIVED': styles.CLR_SUCCESS_ALT,
        }
        type_colours = {
            'PO': styles.CLR_SUCCESS_ALT,
            'RO': styles.CLR_DANGER,
            'IO': styles.CLR_ORANGE,
        }
        for r in range(self.active_table.rowCount()):
            status  = self.active_table.item(r, 3).text()
            po_type = self.active_table.item(r, 1).text()
            self.active_table.item(r, 3).setForeground(QColor(status_colours.get(status, '#888888')))
            self.active_table.item(r, 1).setForeground(QColor(type_colours.get(po_type, styles.CLR_MUTED)))

        self.active_status.setText(
            f"{self.active_table.rowCount()} active purchase orders  "
            f"·  Enter to open  ·  Right-click for options"
        )

        if self.active_table.rowCount() > 0:
            self.active_table.setFocus()
            # Restore the previously selected PO; fall back to row 0 if it
            # is no longer in the active list (e.g. was just archived/cancelled).
            if prev_id is not None:
                for r in range(self.active_table.rowCount()):
                    id_item = self.active_table.item(r, 0)
                    if id_item and id_item.data(Qt.ItemDataRole.UserRole) == prev_id:
                        self.active_table.selectRow(r)
                        self.active_table.scrollToItem(id_item)
                        break
                else:
                    self.active_table.selectRow(0)
            else:
                self.active_table.selectRow(0)

    def _load_archive(self):
        status = self.archive_filter.currentData()
        supplier_search = self.archive_search.text().strip()
        if status:
            rows = po_ctrl.get_all_pos(status=status, archived=True,
                                       supplier_search=supplier_search)
        else:
            rows = po_ctrl.get_all_pos(archived=True, supplier_search=supplier_search)
        self._populate_table(self.archive_table, rows)

        status_colours = {
            'RECEIVED':  styles.CLR_SUCCESS_ALT,
            'CANCELLED': styles.CLR_DANGER_ALT,
            'REVERSED':  styles.CLR_PURPLE,
            'CLOSED':    '#26A69A',
        }
        type_colours = {'PO': styles.CLR_SUCCESS_ALT, 'RO': styles.CLR_DANGER, 'IO': styles.CLR_ORANGE}
        for r in range(self.archive_table.rowCount()):
            status  = self.archive_table.item(r, 3).text()
            po_type = self.archive_table.item(r, 1).text()
            self.archive_table.item(r, 3).setForeground(QColor(status_colours.get(status, '#888888')))
            self.archive_table.item(r, 1).setForeground(QColor(type_colours.get(po_type, styles.CLR_MUTED)))

        self.archive_status.setText(
            f"{self.archive_table.rowCount()} archived purchase orders"
        )

    def _populate_table(self, table, rows):
        from config.constants import PO_TYPES
        table.setRowCount(0)
        for row in rows:
            r = table.rowCount()
            table.insertRow(r)
            po_type = row['po_type'] if 'po_type' in row.keys() else 'PO'

            table.setItem(r, 0, QTableWidgetItem(row['po_number']))

            type_item = QTableWidgetItem(po_type or 'PO')
            type_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            type_item.setData(Qt.ItemDataRole.UserRole, po_type or 'PO')
            type_item.setToolTip(PO_TYPES.get(po_type or 'PO', ''))
            table.setItem(r, 1, type_item)

            table.setItem(r, 2, QTableWidgetItem(row['supplier_name']))
            table.setItem(r, 3, QTableWidgetItem(row['status']))
            table.setItem(r, 4, QTableWidgetItem(row['delivery_date'] or ''))
            table.setItem(r, 5, QTableWidgetItem((row['created_at'] or '')[:10]))
            table.setItem(r, 6, QTableWidgetItem(row['notes'] or ''))
            table.item(r, 0).setData(Qt.ItemDataRole.UserRole, row['id'])

    # ── Selection helpers ─────────────────────────────────────────────

    def _get_selected(self, table=None):
        if table is None:
            table = self.active_table
        row = table.currentRow()
        if row < 0:
            return None, None
        po_id  = table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        status = table.item(row, 3).text()
        return po_id, status

    def _get_selected_type(self, table=None):
        if table is None:
            table = self.active_table
        row = table.currentRow()
        if row < 0:
            return None
        item = table.item(row, 1)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    # ── Actions ───────────────────────────────────────────────────────

    def _create(self):
        from views.purchase_orders.po_create import POCreate
        self.create_win = POCreate(on_save=self._load)
        self.create_win.show()

    def _open(self):
        po_id, status = self._get_selected()
        if po_id is None:
            return
        if status == 'RECEIVED':      # already received: read-only view
            from views.purchase_orders.po_history import POHistory
            self.detail_win = POHistory(po_id=po_id, on_close=self.load)
            self.detail_win.show()
            return
        from views.purchase_orders.po_detail import PODetail
        self.detail_win = PODetail(po_id=po_id, on_save=self._load)
        self.detail_win.show()

    def _open_archive(self):
        po_id, status = self._get_selected(self.archive_table)
        if po_id is None:
            return
        from views.purchase_orders.po_history import POHistory
        self.detail_win = POHistory(po_id=po_id)
        self.detail_win.show()

    def _open_receive(self):
        po_id, status = self._get_selected()
        po_type = self._get_selected_type()
        if po_id is None:
            QMessageBox.information(self, "No Selection", "Select an order first.")
            return

        if po_type == 'RO':
            # Credit/Return orders are closed, not received
            if status != 'SENT':
                QMessageBox.information(
                    self, "Cannot Close",
                    "Only SENT credit returns can be closed."
                )
                return
            from views.purchase_orders.credit_close import CreditClose
            self.receive_win = CreditClose(po_id=po_id, on_save=self._load)
            self.receive_win.show()
        else:
            if status not in ('SENT', 'PARTIAL'):
                QMessageBox.information(
                    self, "Cannot Receive",
                    "Only SENT or PARTIAL orders can be received."
                )
                return
            existing = self._receive_windows.get(po_id)
            if existing is not None and existing.isVisible():
                existing.raise_()
                existing.activateWindow()
                return

            from views.purchase_orders.po_receive import POReceive
            self.receive_win = POReceive(po_id=po_id, on_save=self._load)
            self._receive_windows[po_id] = self.receive_win
            self.receive_win.show()

    def _update_po(self):
        """Force a PARTIAL PO to RECEIVED status after confirming with user."""
        po_id, status = self._get_selected()
        if po_id is None:
            QMessageBox.information(self, "No Selection", "Select a PO first.")
            return
        if status != "PARTIAL":
            QMessageBox.information(
                self, "Cannot Update",
                "Only PARTIAL orders can be updated to Received."
            )
            return
        po = po_ctrl.get_po_with_supplier(po_id)
        received_count = po_ctrl.get_received_line_count(po_id)
        if received_count == 0:
            QMessageBox.warning(
                self, "Cannot Update",
                "No items have been received on this PO yet.\n\n"
                "Receive at least one item before updating the PO status."
            )
            return
        reply = QMessageBox.question(
            self, "Confirm Update",
            f"Are you sure you want to update {po['po_number']} "
            f"from {po['supplier_name']} to Received?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        from config.constants import PO_STATUS_RECEIVED
        po_ctrl.update_po_status(po_id, PO_STATUS_RECEIVED)
        self.load()
        QMessageBox.information(
            self, "Updated",
            f"{po['po_number']} has been marked as Received."
        )

    def _cancel_po(self):
        po_id, status = self._get_selected()
        if po_id is None:
            QMessageBox.information(self, "No Selection", "Select a PO first.")
            return
        if status in ('RECEIVED', 'CANCELLED'):
            QMessageBox.information(self, "Cannot Cancel",
                f"A {status} order cannot be cancelled.")
            return
        po = po_ctrl.get_po_by_id(po_id)
        reply = QMessageBox.warning(
            self, "Cancel Purchase Order",
            f"Cancel {po['po_number']} — {po['supplier_name']}?\n\n"
            f"Status: {status}\n\nThis cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            po_ctrl.cancel_po(po_id)
            self.load()

    def showEvent(self, event):
        """Auto-focus table when screen becomes visible."""
        super().showEvent(event)
        self.load()
        if self.active_table.rowCount() > 0:
            self.active_table.setFocus()
            if self.active_table.currentRow() < 0:
                self.active_table.selectRow(0)


    def _close_po(self):
        po_id, status = self._get_selected()
        if not po_id:
            QMessageBox.information(self, "Close PO", "Select a PO first.")
            return
        if status == 'RECEIVED':
            self._close_received(po_id)
            return
        if status != 'PARTIAL':
            QMessageBox.warning(self, "Close PO",
                "Only PARTIAL orders can be closed this way.\n"
                "SENT orders must be received first.")
            return

        from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QLabel, QLineEdit,
                                      QHBoxLayout, QFrame, QPushButton)
        from PyQt6.QtGui import QKeySequence, QShortcut

        po = po_ctrl.get_po_with_supplier(po_id)
        unreceived = po_ctrl.get_unreceived_lines(po_id)

        if not unreceived:
            po_ctrl.update_po_status(po_id, 'RECEIVED')
            self.load()
            return

        lines_text = "\n".join(
            f"  • {r['description']} "
            f"(ordered {int(r['ordered_qty'])}, received {int(r['received_qty'])})"
            for r in unreceived
        )

        dlg = QDialog(self)
        dlg.setWindowTitle("Close PO — Unreceived Lines")
        dlg.setModal(True)
        dlg.setMinimumWidth(480)
        dlg.setStyleSheet(
            f"QDialog{{background:{styles.CLR_BG};color:{styles.CLR_TEXT};}}"
            f"QLabel{{color:{styles.CLR_TEXT};background:transparent;}}"
            f"QLineEdit{{background:{styles.CLR_BG_PANEL};color:{styles.CLR_TEXT};"
            f"border:1px solid {styles.CLR_BORDER};border-radius:4px;padding:6px;}}"
            "QPushButton{border-radius:4px;padding:8px 18px;font-weight:bold;}"
        )
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(12)
        lay.addWidget(QLabel(f"<b>{po['po_number']}</b> — {po['supplier_name']}"))
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(styles.STYLE_SEPARATOR); lay.addWidget(sep)
        lay.addWidget(QLabel(f"<b>{len(unreceived)}</b> unreceived line(s) will be closed:"))
        detail = QLabel(lines_text)
        detail.setStyleSheet(styles.STYLE_LABEL_MUTED)
        lay.addWidget(detail)
        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(styles.STYLE_SEPARATOR); lay.addWidget(sep2)
        lay.addWidget(QLabel("Reason (applied to all unreceived lines):"))
        reason_input = QLineEdit()
        reason_input.setPlaceholderText("e.g. Out of stock, Discontinued, Short supply…")
        reason_input.setFixedHeight(36)
        lay.addWidget(reason_input)
        btn_row = QHBoxLayout(); btn_row.setSpacing(10)
        btn_ok = QPushButton("✓  Close PO")
        btn_ok.setStyleSheet(
            "QPushButton{background:#5d4037;color:white;border:1px solid #795548;}"
            "QPushButton:hover{background:#795548;}")
        btn_no = QPushButton("Cancel  [Esc]")
        btn_no.setStyleSheet(
            f"QPushButton{{background:transparent;color:{styles.CLR_MUTED};border:1px solid {styles.CLR_BORDER};}}"
            f"QPushButton:hover{{background:{styles.CLR_BG_PANEL};color:{styles.CLR_TEXT};}}")
        btn_ok.clicked.connect(dlg.accept)
        btn_no.clicked.connect(dlg.reject)
        btn_row.addWidget(btn_ok); btn_row.addStretch(); btn_row.addWidget(btn_no)
        lay.addLayout(btn_row)
        reason_input.setFocus()
        reason_input.returnPressed.connect(dlg.accept)
        QShortcut(QKeySequence("Escape"), dlg, dlg.reject)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        reason = reason_input.text().strip() or "Not supplied — PO closed"

        po_ctrl.close_po_force(po_id, [r['id'] for r in unreceived], reason)

        QMessageBox.information(self, "PO Closed",
            f"PO closed.\n{len(unreceived)} unreceived line(s) marked:\n\"{reason}\"")
        self.load()

    def _close_received(self, po_id):
        po = po_ctrl.get_po_by_id(po_id)
        reply = QMessageBox.question(
            self, "Close PO",
            f"Close {po['po_number']} — {po['supplier_name']} and move it to the Archive?")
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            po_ctrl.close_held_po(po_id)
        except ValueError as e:
            QMessageBox.warning(self, "Close PO", str(e))
        self.load()

    def _show_context_menu(self, pos):
        row = self.active_table.rowAt(pos.y())
        if row < 0:
            return
        self.active_table.selectRow(row)
        po_id, status = self._get_selected()

        menu = QMenu(self)
        menu.setStyleSheet(f"""
            QMenu {{ background:{styles.CLR_BG_PANEL}; border:1px solid {styles.CLR_BORDER};
                    color:{styles.CLR_TEXT}; font-size:12px; padding:4px; }}
            QMenu::item {{ padding:7px 20px; border-radius:4px; }}
            QMenu::item:selected {{ background:{styles.CLR_ACCENT}; }}
            QMenu::separator {{ height:1px; background:{styles.CLR_BORDER}; margin:4px 8px; }}
        """)

        act_open = QAction("📋  View" if status == 'RECEIVED' else "📋  Open / Edit", self)
        act_open.triggered.connect(self._open)
        menu.addAction(act_open)

        po_type = self._get_selected_type()
        if po_type == 'RO' and status == 'SENT':
            act_recv = QAction("✓  Close Credit Return", self)
            act_recv.triggered.connect(self._open_receive)
            menu.addAction(act_recv)
        elif status in ('SENT', 'PARTIAL'):
            act_recv = QAction("📦  Receive Stock", self)
            act_recv.triggered.connect(self._open_receive)
            menu.addAction(act_recv)

        if status == 'PARTIAL':
            act_close = QAction("✓  Close PO (not fully received)", self)
            act_close.triggered.connect(self._close_po)
            menu.addAction(act_close)

        if status == 'RECEIVED':
            act_done = QAction("✓  Close PO (move to Archive)", self)
            act_done.triggered.connect(self._close_po)
            menu.addAction(act_done)

        menu.addSeparator()

        if status not in ('RECEIVED', 'CANCELLED'):
            act_cancel = QAction("✕  Cancel PO", self)
            act_cancel.triggered.connect(self._cancel_po)
            menu.addAction(act_cancel)

        menu.exec(self.active_table.viewport().mapToGlobal(pos))
