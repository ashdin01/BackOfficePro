from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
    QPushButton, QFileDialog, QMessageBox, QScrollArea,
    QDialog, QFormLayout, QComboBox, QDoubleSpinBox, QDialogButtonBox
)
from PyQt6.QtCore import Qt, QTimer, QDateTime
from PyQt6.QtGui import QFont
import config.styles as styles
import controllers.dashboard_controller as dash_ctrl
import controllers.tasks_controller as tasks_ctrl
import controllers.special_controller as special_ctrl
import controllers.note_controller as note_ctrl
import scripts.import_sales as import_sales
from controllers.backup_controller import backup_after_import
from utils.open_file import open_with_default_app
import os
import sys
import logging
from datetime import date, timedelta


def _stat(label, value, color=None, sub=None):
    """Create a stat card widget."""
    if color is None:
        color = styles.CLR_BLUE
    frame = QFrame()
    frame.setStyleSheet(f"""
        QFrame {{
            background: {styles.CLR_BG_PANEL};
            border-radius: 10px;
            border-left: 4px solid {color};
        }}
    """)
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(20, 16, 20, 16)
    lay.setSpacing(4)
    val_lbl = QLabel(value)
    val_lbl.setStyleSheet(f"font-size: 28px; font-weight: bold; color: {color}; background: transparent;")
    lay.addWidget(val_lbl)
    lbl_lbl = QLabel(label)
    lbl_lbl.setStyleSheet(f"font-size: 12px; color: {styles.CLR_MUTED}; background: transparent;")
    lay.addWidget(lbl_lbl)
    if sub:
        sub_lbl = QLabel(sub)
        sub_lbl.setStyleSheet(f"font-size: 10px; color: {styles.CLR_EXTRA_DIM}; background: transparent;")
        lay.addWidget(sub_lbl)
    return frame, val_lbl, lbl_lbl


def _panel(name, colour):
    """A half-width box styled like the System health and Weather panels."""
    frame = QFrame()
    frame.setObjectName(name)
    frame.setStyleSheet(
        f"QFrame#{name} {{ background: {styles.CLR_BG_PANEL}; border-radius: 8px; "
        f"border-left: 4px solid {colour}; }}")
    column = QVBoxLayout(frame)
    column.setContentsMargins(14, 10, 14, 10)
    column.setSpacing(8)
    return frame, column


def _run_import(parent, paths):
    """
    Shared import logic — used by both HomeScreen and SalesReportView.
    Returns (success: bool, message: str).

    Uses the same ``scripts.import_sales`` module as the automatic ATRIA sync
    (scripts/fetch_atria_sales.py). Don't load import_sales.py from disk here:
    in a frozen build a plain import is served from the compiled archive, so a
    disk load can run different (newer or older) logic than the overnight sync,
    and the two then disagree about what has already been deducted.
    """
    try:
        module = import_sales
        module.ensure_tables()
        errors = []
        total_unmatched = 0
        for path in paths:
            try:
                _upserted, _movements, unmatched = module.import_csv(path)
                total_unmatched += unmatched
            except Exception as e:
                errors.append(f"{os.path.basename(path)}: {e}")
        backup_after_import(background=True)
        if errors:
            return False, "Some files had errors:\n" + "\n".join(errors)
        message = f"Imported {len(paths)} file(s) successfully."
        if total_unmatched:
            message += (
                f"\n\n⚠ {total_unmatched} PLU(s) could not be matched to a product — "
                "stock on hand was NOT adjusted for those sales.\n"
                "Open Sales Report > By Product (rows with a red barcode) to match them."
            )
        return True, message
    except Exception as e:
        return False, str(e)



class HomeScreen(QWidget):
    def __init__(self, on_navigate=None):
        super().__init__()
        self._on_navigate = on_navigate
        self._flash_state = False
        self._build_ui()
        self._refresh()
        # Auto-refresh every 60 seconds
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._timer.start(60_000)
        # Flash timer for import alert — every 800ms
        self._flash_timer = QTimer(self)
        self._flash_timer.timeout.connect(self._flash_tick)
        self._flash_timer.start(800)

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh()

    def _build_ui(self):
        self.setStyleSheet(f"QWidget {{ background: {styles.CLR_BG}; color: {styles.CLR_TEXT}; }}")
        root = QVBoxLayout(self)
        root.setContentsMargins(40, 40, 40, 40)
        root.setSpacing(28)

        # ── Store name + clock ────────────────────────────────────────
        top = QHBoxLayout()
        store_col = QVBoxLayout()
        self._store_lbl = QLabel("Loading…")
        self._store_lbl.setStyleSheet(
            f"font-size: 32px; font-weight: bold; color: {styles.CLR_TEXT}; background: transparent;")
        store_col.addWidget(self._store_lbl)
        self._date_lbl = QLabel()
        self._date_lbl.setStyleSheet(
            f"font-size: 14px; color: {styles.CLR_MUTED}; background: transparent;")
        store_col.addWidget(self._date_lbl)
        top.addLayout(store_col)
        top.addStretch()
        self._clock_lbl = QLabel()
        self._clock_lbl.setStyleSheet(
            f"font-size: 42px; font-weight: bold; color: {styles.CLR_SUCCESS}; background: transparent;")
        self._clock_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        top.addWidget(self._clock_lbl)
        root.addLayout(top)

        # Divider
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(styles.STYLE_SEPARATOR)
        root.addWidget(sep)

        # ── Stat cards row ────────────────────────────────────────────
        cards = QHBoxLayout(); cards.setSpacing(16)
        self._card_sales, self._val_sales, _ = _stat(
            "Today's Sales", "$0.00", styles.CLR_SUCCESS_ALT)
        self._card_pos, self._val_pos, _ = _stat(
            "Open Purchase Orders", "0", styles.CLR_BLUE)
        self._card_low, self._val_low, _ = _stat(
            "Low Stock Items", "0", styles.CLR_ORANGE)
        self._card_products, self._val_products, _ = _stat(
            "Active Products", "0", styles.CLR_PURPLE)
        for card in [self._card_sales, self._card_pos,
                     self._card_low, self._card_products]:
            cards.addWidget(card)
        root.addLayout(cards)

        from views.widgets.health_panel import HealthPanel
        from views.widgets.weather_panel import WeatherPanel
        status_row = QHBoxLayout()
        status_row.setSpacing(16)
        self._health = HealthPanel()
        status_row.addWidget(self._health, 1)
        self._weather = WeatherPanel()
        status_row.addWidget(self._weather, 1)
        root.addLayout(status_row)

        # ── Upcoming Tasks section ──────────────────────────────────────
        sep_ord = QFrame(); sep_ord.setFrameShape(QFrame.Shape.HLine)
        sep_ord.setStyleSheet(f"color: {styles.CLR_BORDER};")
        root.addWidget(sep_ord)

        self._upcoming_hdr = QLabel("Upcoming Tasks")
        self._upcoming_hdr.setStyleSheet(
            f"font-size: 12px; color: {styles.CLR_EXTRA_DIM}; letter-spacing: 1px; background: transparent;")
        upcoming_head = QHBoxLayout()
        upcoming_head.addWidget(self._upcoming_hdr)
        upcoming_head.addStretch()
        self._use_by_tasks: list = []
        self._print_use_by_btn = QPushButton("🖨  Print use-by list")
        self._print_use_by_btn.setFixedHeight(30)
        self._print_use_by_btn.setEnabled(False)
        self._print_use_by_btn.setStyleSheet(
            f"QPushButton{{background:{styles.CLR_ACCENT};color:white;border:none;"
            "border-radius:4px;padding:0 14px;font-weight:bold;font-size:12px;}"
            f"QPushButton:hover{{background:{styles.CLR_ACCENT_HOVER};}}"
            f"QPushButton:disabled{{background:{styles.CLR_BG_PANEL};color:{styles.CLR_EXTRA_DIM};}}")
        self._print_use_by_btn.clicked.connect(self._print_use_by)
        upcoming_head.addWidget(self._print_use_by_btn)
        root.addLayout(upcoming_head)

        # Cards go inside a scroll area so many items don't squash the layout
        self._upcoming_inner = QWidget()
        self._upcoming_inner.setStyleSheet(f"background: {styles.CLR_BG};")
        self._upcoming_container = QVBoxLayout(self._upcoming_inner)
        self._upcoming_container.setSpacing(6)
        self._upcoming_container.setContentsMargins(0, 2, 0, 2)

        self._upcoming_scroll = QScrollArea()
        self._upcoming_scroll.setWidget(self._upcoming_inner)
        self._upcoming_scroll.setWidgetResizable(True)
        self._upcoming_scroll.setMaximumHeight(210)
        self._upcoming_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._upcoming_scroll.setStyleSheet(
            f"QScrollArea{{border:none;background:{styles.CLR_BG};}}"
            f"QScrollBar:vertical{{background:{styles.CLR_BG_PANEL};width:8px;border-radius:4px;margin:0;}}"
            f"QScrollBar::handle:vertical{{background:{styles.CLR_BORDER};border-radius:4px;min-height:20px;}}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}")
        root.addWidget(self._upcoming_scroll)

        root.addStretch()           # keeps the two sections below at the bottom

        # ── Quick navigation and Import Sales, side by side ────────────
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(16)

        nav_panel, nav_col = _panel("navPanel", styles.CLR_ACCENT)
        nav_lbl = QLabel("Quick Navigation")
        nav_lbl.setStyleSheet(
            f"font-size: 12px; color: {styles.CLR_EXTRA_DIM}; letter-spacing: 1px; background: transparent;")
        nav_col.addWidget(nav_lbl)

        nav_row = QHBoxLayout(); nav_row.setSpacing(8)
        nav_items = [
            ("Products  [P]",        1, styles.CLR_ACCENT),
            ("Suppliers  [S]",       2, "#37474f"),
            ("Purchase Orders  [O]", 4, styles.CLR_SUCCESS_DARK),
            ("Reports  [R]",         5, styles.CLR_PURPLE_DARK),
        ]
        for label, idx, color in nav_items:
            btn = QPushButton(label)
            btn.setFixedHeight(40)
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: {color};
                    color: white;
                    border: none;
                    border-radius: 6px;
                    font-size: 13px;
                    font-weight: bold;
                    padding: 0 10px;
                }}
                QPushButton:hover {{ opacity: 0.85; background: {color}dd; }}
            """)
            if self._on_navigate:
                btn.clicked.connect(lambda _, i=idx: self._on_navigate(i))
            nav_row.addWidget(btn)
        nav_row.addStretch()
        nav_col.addLayout(nav_row)
        bottom_row.addWidget(nav_panel, 1)

        import_panel, import_box = _panel("importPanel", styles.CLR_SUCCESS_DARK)
        import_row = QHBoxLayout()
        import_row.setSpacing(12)

        # Section label + flash asterisk
        import_label_row = QHBoxLayout()
        import_label_row.setSpacing(6)
        imp_lbl = QLabel("Import Sales")
        imp_lbl.setStyleSheet(
            f"font-size: 12px; color: {styles.CLR_EXTRA_DIM}; letter-spacing: 1px; background: transparent;")
        import_label_row.addWidget(imp_lbl)
        self._flash_lbl = QLabel("✱")
        self._flash_lbl.setStyleSheet(
            "font-size: 14px; font-weight: bold; color: #EF9F27; background: transparent;")
        self._flash_lbl.setVisible(False)
        import_label_row.addWidget(self._flash_lbl)
        import_label_row.addStretch()

        import_col = QVBoxLayout()
        import_col.setSpacing(6)
        import_col.addLayout(import_label_row)

        # Last import status label
        self._import_status_lbl = QLabel("Last import: checking…")
        self._import_status_lbl.setStyleSheet(
            f"font-size: 12px; color: {styles.CLR_MUTED}; background: transparent;")
        import_col.addWidget(self._import_status_lbl)
        import_row.addLayout(import_col)

        # Import button
        self._import_btn = QPushButton("⬆  Import Sales")
        self._import_btn.setFixedHeight(40)
        self._import_btn.setStyleSheet(f"""
            QPushButton {{
                background: {styles.CLR_SUCCESS_DARK};
                color: white;
                border: none;
                border-radius: 6px;
                font-size: 13px;
                font-weight: bold;
                padding: 0 16px;
            }}
            QPushButton:hover {{ background: {styles.CLR_SUCCESS_HOVER}; }}
        """)
        self._import_btn.clicked.connect(self._import_sales)
        import_row.addWidget(self._import_btn)
        import_row.addStretch()
        import_box.addLayout(import_row)
        bottom_row.addWidget(import_panel, 1)
        root.addLayout(bottom_row)

        # Clock update every second
        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._tick)
        self._clock_timer.start(1000)
        self._tick()

    def _tick(self):
        now = QDateTime.currentDateTime()
        self._clock_lbl.setText(now.toString("hh:mm:ss"))
        self._date_lbl.setText(now.toString("dddd, d MMMM yyyy"))

    def _flash_tick(self):
        """Toggle the flash asterisk visibility."""
        if self._flash_lbl.isVisible():
            self._flash_state = not self._flash_state
            self._flash_lbl.setStyleSheet(
                f"font-size: 14px; font-weight: bold; background: transparent; "
                f"color: {'#EF9F27' if self._flash_state else styles.CLR_BG};"
            )

    def _update_import_status(self):
        """Check last import date and update status label and flash indicator."""
        last = dash_ctrl.get_last_import_date()
        yesterday = date.today() - timedelta(days=1)
        today = date.today()

        if last is None:
            self._import_status_lbl.setText("No sales data imported yet")
            self._import_status_lbl.setStyleSheet(
                f"font-size: 12px; color: {styles.CLR_DANGER}; background: transparent;")
            self._flash_lbl.setVisible(True)
        elif last < yesterday:
            days_ago = (today - last).days
            self._import_status_lbl.setText(
                f"Last import: {last.strftime('%A, %d %B %Y')}  —  "
                f"{days_ago} day{'s' if days_ago != 1 else ''} ago  ⚠"
            )
            self._import_status_lbl.setStyleSheet(
                "font-size: 12px; color: #EF9F27; background: transparent;")
            self._flash_lbl.setVisible(True)
        else:
            self._import_status_lbl.setText(
                f"Last import: {last.strftime('%A, %d %B %Y')}  ✓")
            self._import_status_lbl.setStyleSheet(
                f"font-size: 12px; color: {styles.CLR_SUCCESS}; background: transparent;")
            self._flash_lbl.setVisible(False)

    def _import_sales(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Select Daily PLU Sales File(s)",
            os.path.expanduser("~/Downloads"),
            "CSV Files (*.csv)")
        if not paths:
            return
        success, message = _run_import(self, paths)
        if success:
            QMessageBox.information(self, "Import Complete", message)
            self._refresh()
        else:
            QMessageBox.warning(self, "Import Issue", message)
            self._refresh()

    _TASK_BUTTON = {
        # kind -> (button label, handler method name)
        "order_due":   ("New PO →",  "_new_po_for"),
        "po_delivery": ("View PO →", "_view_po"),
        "rsa_expiry":  ("Renew →",   "_renew_rsa"),
        "batch_expiry": ("Handled ✓", "_mark_batch_handled"),
        "note":          ("Done ✓", "_mark_note_done"),
        "special_start": ("Print && tick off", "_special_start"),
        "special_end":   ("Print && tick off", "_special_end"),
    }

    def _refresh_upcoming_tasks(self):
        # Clear previous widgets from the layout
        while self._upcoming_container.count():
            item = self._upcoming_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        try:
            tasks = tasks_ctrl.get_upcoming_tasks()
        except Exception:
            logging.exception("HomeScreen: failed to load upcoming tasks")
            return

        # The printout is exactly what is listed here.
        self._use_by_tasks = [t for t in tasks if t["kind"] == "batch_expiry"]
        self._print_use_by_btn.setEnabled(bool(self._use_by_tasks))

        if not tasks:
            none_lbl = QLabel("Nothing upcoming")
            none_lbl.setStyleSheet(f"font-size: 12px; color: {styles.CLR_MUTED}; background: transparent;")
            self._upcoming_container.addWidget(none_lbl)
            self._upcoming_container.addStretch()
            return

        severity_color = {
            "overdue": styles.CLR_DANGER,
            "today":   styles.CLR_ACCENT,
            "soon":    styles.CLR_WARNING,
        }

        for task in tasks:
            border_color = severity_color.get(task["severity"], styles.CLR_ACCENT)

            text_col = QVBoxLayout()
            text_col.setSpacing(2)
            title_lbl = QLabel(f"{task['icon']}  {task['title']}")
            title_lbl.setStyleSheet(
                f"font-size: 13px; font-weight: bold; color: {styles.CLR_TEXT}; background: transparent;")
            # Titles can be typed by the user: never read them as markup.
            title_lbl.setTextFormat(Qt.TextFormat.PlainText)
            title_lbl.setWordWrap(True)
            text_col.addWidget(title_lbl)
            subtitle_lbl = QLabel(task["subtitle"])
            subtitle_lbl.setStyleSheet(
                f"font-size: 11px; color: {styles.CLR_MUTED}; background: transparent;")
            text_col.addWidget(subtitle_lbl)

            row = QHBoxLayout()
            row.setSpacing(12)
            row.addLayout(text_col, 1)

            btn_label, handler_name = self._TASK_BUTTON[task["kind"]]
            btn = QPushButton(btn_label)
            btn.setFixedHeight(30)
            btn.setStyleSheet(
                f"QPushButton{{background:{styles.CLR_ACCENT};color:white;border:none;"
                "border-radius:4px;padding:0 14px;font-weight:bold;font-size:12px;}"
                f"QPushButton:hover{{background:{styles.CLR_ACCENT_HOVER};}}")
            ref_id = task["ref_id"]
            handler = getattr(self, handler_name)
            btn.clicked.connect(lambda _, h=handler, r=ref_id: h(r))
            row.addWidget(btn)

            frame = QFrame()
            frame.setStyleSheet(
                f"QFrame{{background:{styles.CLR_BG_PANEL};border-radius:6px;"
                f"border-left:4px solid {border_color};}}")
            frame_layout = QHBoxLayout(frame)
            frame_layout.setContentsMargins(12, 6, 12, 6)
            frame_layout.addLayout(row)
            self._upcoming_container.addWidget(frame)

        self._upcoming_container.addStretch()

    def _print_use_by(self):
        try:
            path = tasks_ctrl.write_use_by_pdf(self._use_by_tasks)
            open_with_default_app(path)
        except Exception as e:
            logging.exception("HomeScreen: could not print the use-by list")
            QMessageBox.warning(self, "Print use-by list", str(e))

    def _mark_note_done(self, note_id):
        note_ctrl.set_done(note_id)
        self._refresh_upcoming_tasks()

    def _special_start(self, special_id):
        self._special_sheet(special_id, "start")

    def _special_end(self, special_id):
        self._special_sheet(special_id, "end")

    def _special_sheet(self, special_id, phase):
        try:
            open_with_default_app(special_ctrl.write_sheet_pdf(special_id, phase))
        except Exception as e:
            logging.exception("HomeScreen: could not print the special sheet")
            QMessageBox.warning(self, "Special", str(e))
            return
        answer = QMessageBox.question(
            self, "Special",
            "Have the prices been changed in ATRIA and on the tickets?\n\n"
            "Choose No to keep the reminder.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            special_ctrl.mark_done(special_id, phase)
            self._refresh_upcoming_tasks()

    def _new_po_for(self, supplier_id):
        from views.purchase_orders.po_create import POCreate
        self._po_create_win = POCreate(on_save=self._refresh, supplier_id=supplier_id)
        self._po_create_win.show()

    def _view_po(self, po_id):
        from views.purchase_orders.po_detail import PODetail
        self._po_detail_win = PODetail(po_id=po_id, on_save=self._refresh)
        self._po_detail_win.show()

    def _renew_rsa(self, user_id):
        from views.settings.settings_users import UsersScreen
        self._users_win = UsersScreen()
        self._users_win.show()

    def _mark_batch_handled(self, batch_id):
        import models.product_batches as batches_model
        from config.constants import BATCH_OUTCOMES
        dlg = QDialog(self)
        dlg.setWindowTitle("Batch handled")
        form = QFormLayout(dlg)
        outcome = QComboBox()
        for code, label in BATCH_OUTCOMES:
            outcome.addItem(label, code)
        remaining = QDoubleSpinBox()
        remaining.setRange(0, 999999)
        remaining.setDecimals(2)
        remaining.setToolTip("Units still on hand when this batch was dealt with "
                             "(0 if it all sold). Used to see how much was wasted.")
        form.addRow("What happened?", outcome)
        form.addRow("Units left over", remaining)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        batches_model.mark_resolved(batch_id, outcome.currentData(), remaining.value())
        self._refresh_upcoming_tasks()

    def _refresh(self):
        try:
            stats = dash_ctrl.get_dashboard_stats()
            self._store_lbl.setText(stats['store_name'])
            self._val_sales.setText(f"${stats['today_sales']:,.2f}")
            self._val_pos.setText(str(stats['open_po_count']))
            self._val_low.setText(str(stats['low_stock_count']))
            self._val_products.setText(f"{stats['active_product_count']:,}")
            low_color = styles.CLR_DANGER if stats['low_stock_count'] > 0 else styles.CLR_ORANGE
            self._card_low.setStyleSheet(f"""
                QFrame {{
                    background: {styles.CLR_BG_PANEL};
                    border-radius: 10px;
                    border-left: 4px solid {low_color};
                }}
            """)
        except Exception as e:
            logging.warning("HomeScreen refresh error: %s", e, exc_info=True)

        self._health.refresh()
        self._weather.refresh()
        self._update_import_status()
        self._refresh_upcoming_tasks()
