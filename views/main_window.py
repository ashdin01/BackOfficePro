from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QStackedWidget, QFrame,
    QFileDialog, QMessageBox, QApplication, QSystemTrayIcon
)
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QKeySequence, QIcon, QPixmap, QColor
from config.settings import APP_NAME, APP_VERSION
import config.settings as _cfg_settings
import controllers.backup_controller as backup_ctrl
import config.styles as styles
from utils.role_access import user_can_access_screen, staff_allowed_screens
from utils.stock_events import stock_events
import logging
import os
import threading
from datetime import datetime

class MainWindow(QMainWindow):
    def __init__(self, current_user=None, api_thread=None):
        super().__init__()
        self.current_user = current_user or {"username": "admin", "role": "ADMIN", "full_name": "Administrator"}
        self._api_thread = api_thread
        _store = _cfg_settings.ACTIVE_STORE_NAME
        self.setWindowTitle(f"{APP_NAME} — {_store} v{APP_VERSION}" if _store else f"{APP_NAME} v{APP_VERSION}")
        self.setMinimumSize(1650, 850)
        self.resize(1700, 900)
        self._build_ui()
        if api_thread is not None:
            self._start_api_watchdog()
        self._run_auto_plu_map()
        self._start_backup_scheduler()
        self._start_idle_lock()

    def _start_idle_lock(self):
        """Lock automatically after IDLE_LOCK_MINUTES with no mouse or keyboard use."""
        from config.constants import IDLE_LOCK_MINUTES
        from utils.idle_lock import IdleLock
        self._idle_lock = IdleLock(IDLE_LOCK_MINUTES * 60, parent=self)
        self._idle_lock.idle.connect(lambda: self._lock(reason="inactivity"))
        self._idle_lock.start()

    def _start_api_watchdog(self):
        """Poll the API server thread every 15 s and update the sidebar badge."""
        self._api_watchdog = QTimer(self)
        self._api_watchdog.timeout.connect(self._update_api_status)
        self._api_watchdog.start(15_000)

    def _update_api_status(self):
        if not hasattr(self, '_api_status_label') or self._api_thread is None:
            return
        if self._api_thread.is_alive():
            self._api_status_label.setText("POS API: online")
            self._api_status_label.setStyleSheet(
                f"color: {styles.CLR_SUCCESS}; font-size: 9px;"
            )
        else:
            self._api_status_label.setText("POS API: offline")
            self._api_status_label.setStyleSheet(
                f"color: {styles.CLR_DANGER}; font-size: 9px;"
            )

    def _run_auto_plu_map(self):
        """Silently auto-map any PLUs that exist in products but are missing from plu_barcode_map."""
        import logging
        try:
            from utils.auto_plu_map import auto_map_plu_barcodes
            result = auto_map_plu_barcodes()
            mapped = result.get("mapped", [])
            if mapped:
                logging.info(f"[startup] Auto-mapped {len(mapped)} PLU(s) to barcodes.")
                try:
                    self.screens[0]._refresh()
                except Exception:
                    logging.exception("[startup] screen refresh after PLU auto-map failed")
        except Exception as e:
            logging.warning(f"[startup] auto_plu_map failed: {e}")

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ── Sidebar ───────────────────────────────────────────────────
        sidebar = QFrame()
        sidebar.setFixedWidth(180)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(10, 20, 10, 20)
        sidebar_layout.setSpacing(8)

        app_label = QLabel(APP_NAME)
        app_label.setWordWrap(True)
        app_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sidebar_layout.addWidget(app_label)
        sidebar_layout.addSpacing(20)

        self.nav_buttons = []
        self._nav_indices = []
        nav_items = [
            ("&Home",              0),
            ("&Products",          1),
            ("&Suppliers",         2),
            ("&Departments",       3),
            ("Purchase &Orders",   4),
            ("A/Recei&vable",     10),
            ("&Total Sales",      11),
            ("&Reports",           5),
            ("Stockta&ke",         6),
            ("Stock &Adjust",      7),
            ("&Sales",             8),
            ("Spe&cials",         12),
            ("Bun&dles",           9),
            ("K&its",             13),
            ("&Notes",            14),
            ("S&easons",          15),
        ]
        _role = self.current_user.get("role", "STAFF")

        from PyQt6.QtWidgets import QScrollArea
        nav_widget = QWidget()
        nav_widget.setStyleSheet("background: transparent;")
        nav_inner = QVBoxLayout(nav_widget)
        nav_inner.setContentsMargins(0, 0, 0, 0)
        nav_inner.setSpacing(8)

        for label, index in nav_items:
            btn = QPushButton(label)
            btn.setCheckable(True)
            if not user_can_access_screen(_role, index):
                btn.setEnabled(False)
                btn.setToolTip("Admin access required")
                btn.setStyleSheet(f"color: #444; border-color: {styles.CLR_BORDER};")
            else:
                btn.clicked.connect(lambda _, i=index: self._switch(i))
            nav_inner.addWidget(btn)
            self.nav_buttons.append(btn)
            self._nav_indices.append(index)

        nav_inner.addStretch()

        nav_scroll = QScrollArea()
        nav_scroll.setWidget(nav_widget)
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.Shape.NoFrame)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        nav_scroll.setStyleSheet("QScrollArea { background: transparent; } QScrollBar:vertical { width: 4px; }")
        sidebar_layout.addWidget(nav_scroll, 1)

        # ── Shop music (hidden unless enabled in Settings → Music) ────
        from views.widgets.music_player import MusicPanel
        self.music_panel = MusicPanel()
        sidebar_layout.addWidget(self.music_panel)
        sidebar_layout.addSpacing(4)

        # ── Settings button (admin only) ──────────────────────────────
        if _role == "ADMIN":
            from views.update_banner import UpdateBanner
            self.update_banner = UpdateBanner()
            self.update_banner.clicked.connect(self._open_updates)
            sidebar_layout.addWidget(self.update_banner)
            self.update_banner.start()
            settings_btn = QPushButton("⚙  Settings")
            settings_btn.setFixedHeight(34)
            settings_btn.setStyleSheet(
                f"QPushButton{{background:{styles.CLR_BG};border:1px solid {styles.CLR_BORDER};"
                f"border-radius:4px;color:{styles.CLR_MUTED};font-size:11px;}}"
                f"QPushButton:hover{{color:{styles.CLR_TEXT};border-color:{styles.CLR_MUTED};}}"
            )
            settings_btn.clicked.connect(self._open_settings)
            sidebar_layout.addWidget(settings_btn)
            sidebar_layout.addSpacing(4)

        # ── Backup button ─────────────────────────────────────────────
        backup_btn = QPushButton("💾  Backup Data")
        backup_btn.setFixedHeight(34)
        backup_btn.setStyleSheet(
            f"QPushButton{{background:#1a3a2a;border:1px solid {styles.CLR_SUCCESS_DARK};"
            f"border-radius:4px;color:{styles.CLR_SUCCESS_ALT};font-weight:bold;font-size:11px;}}"
            f"QPushButton:hover{{background:{styles.CLR_SUCCESS_DARK};color:white;}}"
        )
        backup_btn.clicked.connect(self._manual_backup)
        sidebar_layout.addWidget(backup_btn)

        restore_btn = QPushButton("⟳  Restore Backup")
        restore_btn.setFixedHeight(34)
        restore_btn.setStyleSheet(
            f"QPushButton{{background:#1a1a2e;border:1px solid {styles.CLR_ACCENT};"
            f"border-radius:4px;color:{styles.CLR_BLUE_LIGHT};font-weight:bold;font-size:11px;}}"
            f"QPushButton:hover{{background:{styles.CLR_ACCENT};color:white;}}"
        )
        restore_btn.clicked.connect(self._restore_backup)
        sidebar_layout.addWidget(restore_btn)

        self.last_backup_label = QLabel("")
        self.last_backup_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.last_backup_label.setStyleSheet("color: grey; font-size: 9px;")
        self.last_backup_label.setWordWrap(True)
        sidebar_layout.addWidget(self.last_backup_label)
        self._refresh_last_backup_label()

        self._api_status_label = QLabel("")
        self._api_status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._api_status_label.setStyleSheet("color: grey; font-size: 9px;")
        sidebar_layout.addWidget(self._api_status_label)
        if getattr(self, '_api_thread', None) is not None:
            self._update_api_status()

        sidebar_layout.addSpacing(8)
        hint = QLabel("Hotkeys (outside text fields):\nH·P·S·D·O·V·T·R·K·A·L·C·B·I·N")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("color: grey; font-size: 10px;")
        sidebar_layout.addWidget(hint)

        # Logged-in user display
        sidebar_layout.addSpacing(8)
        user_name = self.current_user.get("full_name") or self.current_user.get("username", "")
        user_role = self.current_user.get("role", "")
        user_lbl = QLabel(f"👤 {user_name}\n{user_role}")
        user_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        user_lbl.setStyleSheet(f"color: {styles.CLR_SUCCESS_ALT}; font-size: 10px;")
        sidebar_layout.addWidget(user_lbl)

        logout_btn = QPushButton("🔒 Lock")
        logout_btn.setFixedHeight(28)
        logout_btn.setStyleSheet(
            f"QPushButton{{background:{styles.CLR_BG};color:{styles.CLR_MUTED};"
            f"border:1px solid {styles.CLR_BORDER};border-radius:4px;font-size:10px;}}"
            f"QPushButton:hover{{color:{styles.CLR_TEXT};border-color:{styles.CLR_MUTED};}}")
        logout_btn.clicked.connect(lambda: self._lock())
        sidebar_layout.addWidget(logout_btn)

        main_layout.addWidget(sidebar)

        # ── Main stack ────────────────────────────────────────────────
        self.stack = QStackedWidget()
        main_layout.addWidget(self.stack)

        import logging
        from views.home_screen import HomeScreen
        from views.products.product_list import ProductList
        from views.suppliers.supplier_list import SupplierList
        from views.departments.department_list import DepartmentList
        from views.purchase_orders.po_list import POList
        from views.reports.reports_hub import ReportsHub
        from views.stocktake.stocktake_list import StocktakeList
        from views.stock_adjust.stock_adjust_view import StockAdjustView
        from views.reports.sales_report_view import SalesReportView
        from views.bundles.bundle_list import BundleList
        from views.ar.invoice_list import InvoiceList
        from views.reports.total_sales_report import TotalSalesReport
        from views.specials.special_list import SpecialList
        from views.kits.kit_window import KitWindow
        from views.notes.note_list import NoteList
        from views.seasons.season_list import SeasonList

        screen_classes = [
            ("HomeScreen",        lambda: HomeScreen(on_navigate=self._switch)),
            ("ProductList",       lambda: ProductList(on_escape=lambda: self._switch(0), current_user=self.current_user)),
            ("SupplierList",      lambda: SupplierList(current_user=self.current_user)),
            ("DepartmentList",    lambda: DepartmentList()),
            ("POList",            lambda: POList()),
            ("ReportsHub",        lambda: ReportsHub()),
            ("StocktakeList",     lambda: StocktakeList()),
            ("StockAdjustView",   lambda: StockAdjustView(current_user=self.current_user)),
            ("SalesReportView",   lambda: SalesReportView()),
            ("BundleList",        lambda: BundleList()),
            ("InvoiceList",       lambda: InvoiceList()),
            ("TotalSalesReport",  lambda: TotalSalesReport()),
            ("SpecialList",       lambda: SpecialList()),
            ("KitWindow",         lambda: KitWindow()),
            ("NoteList",          lambda: NoteList()),
            ("SeasonList",        lambda: SeasonList()),
        ]

        self.screens = []
        for name, factory in screen_classes:
            logging.info(f"Initialising screen: {name}")
            try:
                screen = factory()
                self.screens.append(screen)
                logging.info(f"  {name} OK")
            except Exception as e:
                logging.critical(f"  {name} FAILED: {e}", exc_info=True)
                raise

        for screen in self.screens:
            self.stack.addWidget(screen)

        # ── Refresh all affected screens whenever stock changes anywhere ──
        # (manual adjustment, PO receipt, credit return, stocktake apply,
        # ATRIA import) — see utils/stock_events.py.
        # stock_events is a persistent singleton but _build_ui() re-runs on
        # every lock/relogin cycle on this same instance, so disconnect any
        # prior binding first to avoid stacking duplicate connections.
        try:
            stock_events.changed.disconnect(self._on_stock_changed)
        except TypeError:
            pass
        stock_events.changed.connect(self._on_stock_changed)

        # Single-key nav is handled in keyPressEvent so it only fires when
        # focus is NOT on a text input field.

        self._switch(0)

    def _open_settings(self):
        if self.current_user.get("role") != "ADMIN":
            return
        from views.settings.settings_hub import SettingsHub
        self._settings_win = SettingsHub()
        self._settings_win.show()

    def _open_updates(self):
        if self.current_user.get("role") != "ADMIN":
            return
        from views.settings.settings_updates import UpdatesScreen
        self._updates_win = UpdatesScreen()
        self._updates_win.show()

    def _lock(self, reason="manual"):
        """Lock the app and return to the login screen.

        Everything the signed-in person had open goes out of sight, because the
        login screen must be the only thing on show: open dialogs are dismissed
        (a modal one would block the login window) and other windows are hidden.
        The same person signing back in gets their windows back; anyone else
        has them closed.
        """
        import logging
        from PyQt6.QtWidgets import QDialog
        from views.login_screen import LoginScreen
        logging.info("App locked (%s) for %s", reason, self.current_user.get('username'))
        self._idle_lock.stop()

        modal = QApplication.activeModalWidget()
        while modal is not None:
            modal.reject() if isinstance(modal, QDialog) else modal.close()
            nxt = QApplication.activeModalWidget()
            if nxt is modal:          # would not go away; do not loop forever
                modal.hide()
                break
            modal = nxt

        hidden = [w for w in QApplication.topLevelWidgets() if w is not self and w.isVisible()]
        for w in hidden:
            w.hide()
        self.hide()
        locked_user = self.current_user.get('username')

        def on_relogin(user):
            from database.audit_context import set_context
            set_context(user.get('username', ''), 'UI')
            login_win.hide()
            self.current_user = user
            for w in hidden:
                if user.get('username') == locked_user:
                    w.show()
                else:
                    w.close()
            # Stop timers on the HomeScreen before the widget is replaced,
            # so they don't fire after the old screen is orphaned.
            if hasattr(self, 'screens') and self.screens:
                home = self.screens[0]
                for attr in ('_timer', '_flash_timer', '_clock_timer'):
                    t = getattr(home, attr, None)
                    if t is not None:
                        t.stop()
            self._build_ui()
            self.show()
            self._idle_lock.start()

        login_win = LoginScreen(on_login=on_relogin)
        self._login_win = login_win
        login_win.show()

    def _on_stock_changed(self):
        """Refresh all screens that display stock on hand."""
        import logging
        logging.info("stock_changed signal received — refreshing screens")
        # HomeScreen
        try:
            self.screens[0]._refresh()
        except Exception as e:
            logging.warning(f"HomeScreen refresh failed: {e}")
        # ProductList
        try:
            self.screens[1]._load()
        except Exception as e:
            logging.warning(f"ProductList refresh failed: {e}")
        # ReportsHub (index 5) — reports open as separate windows, nothing to refresh here

    def _can_access(self, index: int) -> bool:
        role = self.current_user.get("role", "STAFF")
        return user_can_access_screen(role, index)

    def _switch(self, index):
        if not self._can_access(index):
            return
        self.stack.setCurrentIndex(index)
        for btn, screen_idx in zip(self.nav_buttons, self._nav_indices):
            btn.setChecked(screen_idx == index)

    def keyPressEvent(self, event):
        from PyQt6.QtWidgets import QLineEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox
        # Don't intercept keys while the user is typing in an input widget.
        if isinstance(self.focusWidget(), (QLineEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox)):
            super().keyPressEvent(event)
            return
        nav = {
            Qt.Key.Key_H:      0,
            Qt.Key.Key_P:      1,
            Qt.Key.Key_S:      2,
            Qt.Key.Key_D:      3,
            Qt.Key.Key_O:      4,
            Qt.Key.Key_R:      5,
            Qt.Key.Key_K:      6,
            Qt.Key.Key_A:      7,
            Qt.Key.Key_L:      8,
            Qt.Key.Key_B:      9,
            Qt.Key.Key_V:     10,
            Qt.Key.Key_T:     11,
            Qt.Key.Key_C:     12,
            Qt.Key.Key_I:     13,
            Qt.Key.Key_N:     14,
            Qt.Key.Key_E:     15,
            Qt.Key.Key_Escape: 0,
        }
        if event.key() in nav:
            self._switch(nav[event.key()])
        else:
            super().keyPressEvent(event)

    # ── Backup logic ──────────────────────────────────────────────────
    def _auto_backup_dir(self):
        return backup_ctrl.get_backup_dir()

    def _refresh_last_backup_label(self):
        dt = backup_ctrl.get_last_backup_time()
        if dt:
            text = f"Last backup:\n{dt.strftime('%d/%m %H:%M')}"
        else:
            text = "No backups yet"
        if backup_ctrl.is_backup_stale():
            text += "\nOVERDUE — over 24h"
            colour = styles.CLR_DANGER
        else:
            colour = "grey"
        self.last_backup_label.setText(text)
        self.last_backup_label.setStyleSheet(f"color: {colour}; font-size: 9px;")

    def _start_backup_scheduler(self):
        """While the app stays open, take a backup whenever the newest one is more
        than 24h old (first check a minute after startup, then hourly). Backups
        otherwise only happen on close, so a PC left running would go unprotected."""
        self._backup_worker = None
        self._backup_timer = QTimer(self)
        self._backup_timer.timeout.connect(self._scheduled_backup_check)
        self._backup_timer.start(3_600_000)
        QTimer.singleShot(60_000, self._scheduled_backup_check)

    def _scheduled_backup_check(self):
        self._refresh_last_backup_label()
        if not backup_ctrl.is_backup_stale():
            return
        if self._backup_worker is not None and self._backup_worker.is_alive():
            return

        def _work():
            try:
                self._silent_auto_backup()
            except Exception:
                logging.exception("Scheduled backup failed")

        self._backup_worker = threading.Thread(target=_work, daemon=True)
        self._backup_worker.start()
        self._backup_poll = QTimer(self)
        self._backup_poll.timeout.connect(self._on_backup_poll)
        self._backup_poll.start(500)

    def _on_backup_poll(self):
        if not self._backup_worker.is_alive():
            self._backup_poll.stop()
            self._refresh_last_backup_label()

    def _silent_auto_backup(self):
        backup_ctrl.silent_auto_backup()
        extras = (
            ("USB", backup_ctrl.get_backup_local_path, backup_ctrl.backup_to_local_path),
            ("Offsite", backup_ctrl.get_backup_offsite_path, backup_ctrl.backup_to_offsite_path),
        )
        for name, get_path, run in extras:
            # One destination failing must not stop the other, or block app close.
            try:
                if not get_path():
                    continue
                ok, msg = run()
            except Exception:
                logging.exception("%s backup failed", name)
                continue
            if ok:
                logging.info("%s backup written: %s", name, msg.replace("\n", " "))
            else:
                logging.warning("%s backup failed: %s", name, msg.replace("\n", " "))

    def _manual_backup(self):
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_dir = backup_ctrl.get_backup_dir()
        os.makedirs(default_dir, exist_ok=True)
        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Save Backup",
            os.path.join(default_dir, f"supermarket_{ts}.db"),
            "Database Files (*.db);;All Files (*)"
        )
        if not dest:
            return
        ok, msg = backup_ctrl.do_backup(dest)
        if ok:
            QMessageBox.information(self, "Backup Complete", msg)
            self._refresh_last_backup_label()
        else:
            QMessageBox.critical(self, "Backup Failed", f"Could not save backup:\n\n{msg}")

    def _restore_backup(self):
        src_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Backup to Restore",
            self._auto_backup_dir(),
            "Database Files (*.db);;All Files (*)"
        )
        if not src_path:
            return
        try:
            valid, missing = backup_ctrl.validate_backup_file(src_path)
        except RuntimeError as e:
            logging.warning("Backup file validation failed: %s", e)
            QMessageBox.critical(self, "Invalid File", str(e))
            return
        if not valid:
            QMessageBox.critical(
                self, "Invalid Backup",
                f"This file does not appear to be a valid BackOfficePro database.\n\n"
                f"Missing tables: {', '.join(missing)}"
            )
            return
        wrong = backup_ctrl.wrong_store_message(src_path)
        if wrong:
            QMessageBox.critical(self, "Different Store", wrong)
            return
        reply = QMessageBox.warning(
            self, "Restore Backup",
            f"This will REPLACE your current data with the selected backup:\n\n"
            f"{os.path.basename(src_path)}\n\n"
            f"Your current data will be automatically backed up first.\n\n"
            f"The app will need to restart after restoring.\n\n"
            f"Are you sure?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        safety_dest = os.path.join(
            self._auto_backup_dir(),
            f"supermarket_PRE_RESTORE_{ts}.db"
        )
        ok, msg = backup_ctrl.do_backup(safety_dest)
        if ok:
            backup_ctrl.prune_safety_backups()
        if not ok:
            reply2 = QMessageBox.warning(
                self, "Safety Backup Failed",
                f"Could not back up current data first:\n{msg}\n\n"
                f"Continue with restore anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if reply2 != QMessageBox.StandardButton.Yes:
                return
        try:
            backup_ctrl.restore_backup(src_path)
        except Exception as e:
            logging.exception("Database restore failed")
            QMessageBox.critical(self, "Restore Failed", f"Could not restore backup:\n{e}")
            return
        images_note = ""
        try:
            restored = backup_ctrl.restore_images(src_path)
            if restored:
                images_note = f"Product images put back: {restored}\n\n"
        except Exception as e:
            logging.exception("Product image restore failed")
            images_note = f"The product images could not be copied back:\n{e}\n\n"
        QMessageBox.information(
            self, "Restore Complete",
            f"Backup restored successfully.\n\n"
            f"{images_note}"
            f"Your previous data was saved to:\n{safety_dest}\n\n"
            f"Please restart the app now for changes to take effect."
        )

    def closeEvent(self, event):
        event.ignore()
        self.hide()

        def _backup_work():
            try:
                self._silent_auto_backup()
            except Exception as e:
                logging.error(f"Backup on close failed: {e}", exc_info=True)

        self._close_worker = threading.Thread(target=_backup_work, daemon=True)
        self._close_worker.start()
        self._close_poll = QTimer(self)
        self._close_poll.timeout.connect(self._on_close_poll)
        self._close_poll.start(200)

    def _on_close_poll(self):
        if not self._close_worker.is_alive():
            self._close_poll.stop()
            QApplication.instance().quit()
