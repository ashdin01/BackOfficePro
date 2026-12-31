from config.constants import UNITS
from views.widgets.margin_text import margin_html
from utils.quantity import pack_size, as_qty
from PyQt6.QtWidgets import (
    QWidget, QFrame,
    QPushButton, QHBoxLayout, QVBoxLayout, QMessageBox,
    QLabel, QDialog,
    QTableWidget, QTableWidgetItem, QHeaderView, QGroupBox,
    QCheckBox, QFileDialog, QScrollArea, QSizePolicy,
    QPlainTextEdit
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from utils.keyboard_mixin import KeyboardMixin
from utils.error_dialog import show_error
from views.widgets.text_popup import (
    text_popup, text_popup_optional, price_popup, number_popup, choice_popup,
)
import config.styles as styles
import os, shutil
import controllers.season_controller as season_ctrl
import controllers.product_controller as product_controller
import controllers.department_controller as dept_ctrl
import controllers.supplier_controller as supplier_ctrl
from views.products.product_alias_dialog import AddAliasDialog
from utils.dates import local_timestamp


class ProductEdit(KeyboardMixin, QWidget):
    def __init__(self, barcode, on_save=None, read_only=False):
        super().__init__()
        self._read_only = read_only
        self.setWindowTitle("Product Detail  [Read Only]" if read_only else "Product Detail")
        self.setMinimumWidth(1500)
        self.setMinimumHeight(700)
        self.resize(1800, 900)
        self.barcode = barcode
        self.on_save = on_save
        self._depts = dept_ctrl.get_all()
        self._suppliers = supplier_ctrl.get_all()
        self._groups = dept_ctrl.get_all_groups(active_only=False)
        self.product = product_controller.get_product_by_barcode(barcode)
        self._init_values()
        self._build_ui()
        self.setup_keyboard()

    def _check_selling_unit(self):
        import controllers.product_controller as _pc
        master = _pc.get_selling_unit_master(self.barcode)
        self._is_selling_unit = master is not None
        self._su_master = master

    def _selling_unit_guard(self) -> bool:
        """Returns True (and shows warning) if this product is a selling unit — caller should abort edit."""
        if self._is_selling_unit:
            m = self._su_master
            QMessageBox.information(
                self, "Selling Unit — Read Only",
                f"This product is a selling unit of:\n\n"
                f"  {m['master_desc']}  ({m['master_barcode']})\n\n"
                "Pricing, PLU, description and barcode are managed on the master product.\n"
                "Open the master product to make changes."
            )
            return True
        return False

    def _init_values(self):
        self._check_selling_unit()
        p = self.product
        self._description   = p['description']
        self._carton_sku    = p['carton_sku'] or '' if 'carton_sku' in p.keys() else ''
        # Tare weight in GRAMS (container/packaging). Stored only; future scale/label use.
        self._tare_g        = int(p['tare_g'] or 0) if 'tare_g' in p.keys() else 0
        keys = p.keys()
        self._shelf_life_days = int(p['shelf_life_days'] or 0) if 'shelf_life_days' in keys else 0
        self._date_type       = (p['date_type'] or 'best_before') if 'date_type' in keys else 'best_before'
        self._label_format_id = p['label_format_id'] if 'label_format_id' in keys else None
        self._ingredients     = (p['ingredients'] or '') if 'ingredients' in keys else ''
        self._allergens       = (p['allergens'] or '') if 'allergens' in keys else ''
        self._country         = (p['country_of_origin'] or '') if 'country_of_origin' in keys else ''
        self._label_formats   = product_controller.get_label_formats()
        self._brand         = p['brand'] or ''
        self._plu           = p['plu'] or '' if 'plu' in p.keys() else ''
        self._supplier_sku  = p['supplier_sku'] or ''
        self._pack_qty      = pack_size(p['pack_qty'] if 'pack_qty' in p.keys() else 1)
        self._pack_unit     = p['pack_unit'] if 'pack_unit' in p.keys() and p['pack_unit'] else 'ea'
        self._group_id      = p['group_id'] if 'group_id' in p.keys() else None
        self._dept_id       = p['department_id']
        self._supplier_id   = p['supplier_id']
        self._product_suppliers = self._load_product_suppliers()
        self._unit          = p['unit'] or 'ea'
        self._sell_price    = p['sell_price']
        self._cost_price    = p['cost_price']
        self._tax_rate      = p['tax_rate']
        self._reorder_point = p['reorder_point']
        self._reorder_max   = p['reorder_max'] if 'reorder_max' in p.keys() and p['reorder_max'] else 0
        self._variable_wt   = bool(p['variable_weight'])
        self._in_stocktake  = bool(p['expected'])
        self._active            = bool(p['active'])
        self._auto_reorder      = bool(p['auto_reorder']) if 'auto_reorder' in p.keys() else False
        self._online_available  = bool(p['online_available'] if 'online_available' in p.keys() else 0)
        self._online_notes      = (p['online_notes'] if 'online_notes' in p.keys() and p['online_notes'] else '')
        self._order_prep_include = bool(p['order_prep_include'] if 'order_prep_include' in p.keys() else 0)
        self._warehouse_order_include = bool(p['warehouse_order_include'] if 'warehouse_order_include' in p.keys() else 0)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        if self._is_selling_unit:
            self._build_selling_unit_banner(layout)

        self._build_field_columns(layout)
        self._build_image_and_aliases_row(layout)

        # ── Selling Units ─────────────────────────────────────────────
        layout.addWidget(self._build_selling_units_section())

        self._build_online_notes_group(layout)
        self._build_bottom_action_buttons(layout)

    def _build_selling_unit_banner(self, layout):
        m = self._su_master
        banner = QLabel(
            f"⚠  Selling unit of:  {m['master_desc']}  —  barcode {m['master_barcode']}  "
            f"(one sale uses {as_qty(m['unit_qty'])} of it).  "
            "Sell price can be changed here or on the master product; "
            "cost, PLU and description are managed on the master."
        )
        banner.setWordWrap(True)
        banner.setStyleSheet(
            "background: #3a2a00; color: #ffcc44; border: 1px solid #7a5a00;"
            "border-radius: 6px; padding: 8px 12px; font-size: 12px;"
        )
        layout.addWidget(banner)

    def _ro_row(self, field_label, value, on_edit, force_enabled=False):
        # force_enabled lets a specific row stay clickable for STAFF even
        # though the rest of Product Detail is locked — used for Manage
        # Suppliers, which STAFF may open to view (not edit). The icon
        # switches to an eye so it reads as "view", not "edit".
        row = QHBoxLayout()
        view_only = self._read_only and force_enabled
        btn = QPushButton("👁" if view_only else "✎")
        btn.setFixedSize(28, 28)
        if self._read_only and not force_enabled:
            btn.setEnabled(False)
            btn.setStyleSheet("background: transparent; border: none;")
        else:
            btn.clicked.connect(on_edit)
        key = QLabel(field_label)
        key.setMinimumWidth(130)
        key.setStyleSheet(f'color: {styles.CLR_MUTED};')
        lbl = QLabel(str(value))
        lbl.setMinimumWidth(180)
        row.addWidget(btn)
        row.addWidget(key)
        row.addWidget(lbl)
        row.addStretch()
        return row, lbl

    def _check_row(self, field_label, chk_name, attr):
        chk = QCheckBox()
        chk.setChecked(bool(getattr(self, attr)))
        chk.setEnabled(not self._read_only)
        chk.toggled.connect(lambda checked, a=attr: setattr(self, a, bool(checked)))
        setattr(self, chk_name, chk)
        return self._info_row(field_label, chk)

    def _style_active_chk(self):
        if self._active:
            self.chk_active.setText("Active")
            clr = styles.CLR_SUCCESS
        else:
            self.chk_active.setText("Inactive")
            clr = styles.CLR_DANGER
        self.chk_active.setStyleSheet(f"QCheckBox {{ color: {clr}; font-weight: bold; }}")

    def _on_active_toggled(self, checked):
        self._active = bool(checked)
        self._style_active_chk()

    def _info_row(self, field_label, widget):
        row = QHBoxLayout()
        stub = QPushButton()
        stub.setFixedSize(28, 28)
        stub.setEnabled(False)
        stub.setStyleSheet("background: transparent; border: none;")
        key = QLabel(field_label)
        key.setMinimumWidth(130)
        key.setStyleSheet(f"color: {styles.CLR_MUTED};")
        row.addWidget(stub)
        row.addWidget(key)
        row.addWidget(widget)
        row.addStretch()
        return row

    def _make_vsep(self):
        s = QFrame()
        s.setFrameShape(QFrame.Shape.VLine)
        s.setFrameShadow(QFrame.Shadow.Sunken)
        s.setStyleSheet(styles.STYLE_SEPARATOR)
        return s

    def _build_field_columns(self, layout):
        two_col = QHBoxLayout()
        two_col.setSpacing(12)

        left_col = self._build_identification_column()
        right_col = self._build_pricing_column()
        third_col = self._build_status_column()
        fourth_col = self._build_label_column()

        two_col.addLayout(left_col, 1)
        two_col.addWidget(self._make_vsep())
        two_col.addLayout(right_col, 1)
        two_col.addWidget(self._make_vsep())
        two_col.addLayout(third_col, 1)
        two_col.addWidget(self._make_vsep())
        two_col.addLayout(fourth_col, 1)
        layout.addLayout(two_col)

    def _build_identification_column(self):
        left_col = QVBoxLayout()
        left_col.setSpacing(5)

        r, self.lbl_barcode = self._ro_row("Barcode", self.product['barcode'], self._edit_barcode)
        left_col.addLayout(r)

        r, self.lbl_carton_sku = self._ro_row("Carton SKU", self._carton_sku or "—", self._edit_carton_sku)
        left_col.addLayout(r)

        r, self.lbl_desc = self._ro_row("Description", self._description, self._edit_description)
        left_col.addLayout(r)

        r, self.lbl_brand = self._ro_row("Brand", self._brand or "—", self._edit_brand)
        left_col.addLayout(r)

        r, self.lbl_plu = self._ro_row("PLU", self._plu or "—", self._edit_plu)
        left_col.addLayout(r)

        r, self.lbl_supplier = self._ro_row("Supplier Details", self._supplier_name(),
                                             self._edit_supplier, force_enabled=True)
        left_col.addLayout(r)

        r, self.lbl_dept = self._ro_row("Department", self._dept_name(), self._edit_dept)
        left_col.addLayout(r)

        r, self.lbl_group = self._ro_row("Group", self._group_name(), self._edit_group)
        left_col.addLayout(r)

        r, self.lbl_unit = self._ro_row("Unit", self._unit, self._edit_unit)
        left_col.addLayout(r)

        left_col.addStretch()
        return left_col

    def _build_pricing_column(self):
        right_col = QVBoxLayout()
        right_col.setSpacing(5)

        shown_cost, tax = self._cost_price, self._tax_rate or 0.0
        if self._is_selling_unit:     # worked out from the master, not typed in
            unit = product_controller.get_selling_unit_costing(self.product['barcode'])
            if unit:
                shown_cost, tax = unit['cost_price'], unit['tax_rate'] or 0.0
        r, self.lbl_cost = self._ro_row("Cost Price (ex GST)", f"${shown_cost:.4f}", self._edit_cost)
        right_col.addLayout(r)

        inc = shown_cost * (1 + tax / 100)
        color = styles.CLR_SUCCESS_ALT if tax > 0 else "grey"
        self.lbl_cost_inc = QLabel(f"<b style='color:{color}'>${inc:.2f}</b>")
        self.lbl_cost_inc.setTextFormat(Qt.TextFormat.RichText)
        right_col.addLayout(self._info_row("Cost Price (inc GST)", self.lbl_cost_inc))

        r, self.lbl_sell = self._ro_row("Sell Price (inc GST)", f"${self._sell_price:.2f}", self._edit_sell)
        self.lbl_sell.setStyleSheet("font-weight: bold;")
        right_col.addLayout(r)

        self.lbl_gp = QLabel()
        self.lbl_gp.setTextFormat(Qt.TextFormat.RichText)
        self._refresh_gp()
        right_col.addLayout(self._info_row("Gross Profit", self.lbl_gp))

        r, self.lbl_tax = self._ro_row("Tax Rate", self._tax_label(), self._edit_tax)
        right_col.addLayout(r)

        r, self.lbl_reorder_pt = self._ro_row("Reorder Point (Min)", int(self._reorder_point), self._edit_reorder_point)
        right_col.addLayout(r)

        r, self.lbl_reorder_max = self._ro_row("Reorder Max", int(self._reorder_max), self._edit_reorder_max)
        right_col.addLayout(r)

        season = season_ctrl.get_current([self.barcode]).get(self.barcode)
        if season:
            label = QLabel(f"Min {as_qty(season['min_qty'])} / Max {as_qty(season['max_qty'])}"
                           f"  ({season['season_name']})")
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setStyleSheet("font-weight: bold;")
            right_col.addLayout(self._info_row("In season now", label))

        soh = product_controller.get_soh_by_barcode(self.barcode)
        soh_qty = as_qty(soh["quantity"]) if soh else 0
        soh_color = styles.CLR_SUCCESS_ALT if soh_qty > 0 else styles.CLR_ORANGE if soh_qty == 0 else styles.CLR_DANGER_ALT
        self.lbl_soh = QLabel(f'<span style="color:{soh_color};font-weight:bold;">{soh_qty}</span>')
        self.lbl_soh.setTextFormat(Qt.TextFormat.RichText)
        right_col.addLayout(self._info_row("Stock on Hand", self.lbl_soh))

        on_order = product_controller.get_stock_on_order(self.barcode)
        on_order_color = styles.CLR_BLUE if on_order > 0 else styles.CLR_MUTED
        self.lbl_on_order = QLabel(f'<span style="color:{on_order_color};font-weight:bold;">{on_order}</span>')
        self.lbl_on_order.setTextFormat(Qt.TextFormat.RichText)
        oo_row = QHBoxLayout()
        btn_oo = QPushButton("📋")
        btn_oo.setFixedSize(28, 28)
        btn_oo.setToolTip("Show on-order breakdown by PO")
        btn_oo.clicked.connect(self._show_on_order_detail)
        oo_key = QLabel("Stock on Order")
        oo_key.setMinimumWidth(130)
        oo_key.setStyleSheet(f"color: {styles.CLR_MUTED};")
        oo_row.addWidget(btn_oo)
        oo_row.addWidget(oo_key)
        oo_row.addWidget(self.lbl_on_order)
        oo_row.addStretch()
        right_col.addLayout(oo_row)

        if self._variable_wt:
            vol = product_controller.get_volume_sold(self.barcode)
            vol_month = vol['this_month'] if vol else 0.0
            self.lbl_vol_sold = QLabel(f'<span style="font-weight:bold;">{vol_month:.2f} kg</span>')
            self.lbl_vol_sold.setTextFormat(Qt.TextFormat.RichText)
            if vol:
                self.lbl_vol_sold.setToolTip(
                    f"Last week: {vol['last_week']:.2f} kg\n"
                    f"Two weeks ago: {vol['two_weeks']:.2f} kg\n"
                    f"Year to date: {vol['ytd']:.2f} kg"
                )
            else:
                self.lbl_vol_sold.setToolTip("No PLU mapping — weight sold cannot be calculated")
            right_col.addLayout(self._info_row("Volume Sold (This Month)", self.lbl_vol_sold))

        right_col.addStretch()
        return right_col

    def _build_label_column(self):
        """Fourth column: label settings, stored for the future scale/label printer."""
        fourth_col = QVBoxLayout()
        fourth_col.setSpacing(5)
        hdr = QLabel("<b>Labelling</b>")
        fourth_col.addWidget(hdr)
        r, self.lbl_shelf = self._ro_row("Shelf Life (days)", self._shelf_text(), self._edit_shelf_life)
        self.lbl_shelf.setToolTip("Days from packing. 0 = no date on the label.")
        fourth_col.addLayout(r)
        r, self.lbl_date_type = self._ro_row("Date Type", self._DATE_TYPES[self._date_type], self._edit_date_type)
        fourth_col.addLayout(r)
        r, self.lbl_label_fmt = self._ro_row("Label Size", self._label_format_name(), self._edit_label_format)
        fourth_col.addLayout(r)
        r, self.lbl_country = self._ro_row("Country of Origin", self._country or "—", self._edit_country)
        fourth_col.addLayout(r)
        r, self.lbl_allergens = self._ro_row("Allergens", self._elide(self._allergens), self._edit_allergens)
        self.lbl_allergens.setToolTip(self._allergens)
        fourth_col.addLayout(r)
        r, self.lbl_ingredients = self._ro_row("Ingredients", self._elide(self._ingredients), self._edit_ingredients)
        self.lbl_ingredients.setToolTip(self._ingredients)
        fourth_col.addLayout(r)

        fourth_col.addStretch()
        return fourth_col

    def _build_status_column(self):
        third_col = QVBoxLayout()
        third_col.setSpacing(5)

        self.chk_active = QCheckBox()
        self.chk_active.setChecked(self._active)
        self.chk_active.setEnabled(not self._read_only)
        self.chk_active.toggled.connect(self._on_active_toggled)
        self._style_active_chk()
        third_col.addLayout(self._info_row("Status", self.chk_active))

        third_col.addLayout(self._check_row("Variable Weight", "chk_vw", "_variable_wt"))

        # Tare (grams) sits under Variable Weight and is only editable when
        # Variable Weight is ticked. The stored value is kept if it is unticked.
        r, self.lbl_tare = self._ro_row("Tare (g)", self._tare_text(), self._edit_tare)
        self._btn_tare = r.itemAt(0).widget()
        third_col.addLayout(r)
        self.chk_vw.toggled.connect(lambda _checked: self._sync_tare_enabled())
        self._sync_tare_enabled()

        third_col.addLayout(self._check_row("In Stocktake", "chk_stocktake", "_in_stocktake"))

        third_col.addLayout(self._check_row("On Reorder", "chk_auto_reorder", "_auto_reorder"))

        third_col.addLayout(self._check_row("Online Shop", "chk_online", "_online_available"))

        third_col.addLayout(self._check_row("Order Prep App", "chk_order_prep", "_order_prep_include"))

        third_col.addLayout(self._check_row("Warehouse Order", "chk_warehouse_order", "_warehouse_order_include"))

        third_col.addStretch()
        return third_col

    def _build_image_and_aliases_row(self, layout):
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(12)

        img_group = QGroupBox("Product Image")
        img_lay = QHBoxLayout(img_group)
        img_lay.setSpacing(12)

        self._img_label = QLabel()
        self._img_label.setFixedSize(80, 80)
        self._img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img_label.setStyleSheet(
            f"background:{styles.CLR_BG}; border:1px solid {styles.CLR_BORDER}; border-radius:6px; color:{styles.CLR_MUTED};"
        )
        img_lay.addWidget(self._img_label)

        img_btn_col = QVBoxLayout()
        img_btn_col.setSpacing(4)
        self._img_path_lbl = QLabel("No image")
        self._img_path_lbl.setStyleSheet(styles.STYLE_LABEL_MUTED)
        self._img_path_lbl.setWordWrap(True)
        img_btn_col.addWidget(self._img_path_lbl)
        btn_upload = QPushButton("📷  Upload Image")
        btn_upload.setFixedHeight(26)
        btn_upload.clicked.connect(self._upload_image)
        img_btn_col.addWidget(btn_upload)
        btn_remove = QPushButton("✕  Remove Image")
        btn_remove.setFixedHeight(26)
        btn_remove.clicked.connect(self._remove_image)
        img_btn_col.addWidget(btn_remove)
        img_btn_col.addStretch()
        img_lay.addLayout(img_btn_col)

        bottom_row.addWidget(img_group)
        self._load_image_preview()

        alias_group = QGroupBox("Alternate Barcodes")
        alias_layout = QVBoxLayout(alias_group)
        self.alias_table = QTableWidget()
        self.alias_table.setColumnCount(3)
        self.alias_table.setHorizontalHeaderLabels(["Barcode", "Note", "Added"])
        self.alias_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.alias_table.setMinimumHeight(60)
        self.alias_table.setMaximumHeight(100)
        self.alias_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.alias_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        alias_layout.addWidget(self.alias_table)
        alias_btns = QHBoxLayout()
        if not self._read_only:
            btn_add_alias = QPushButton("+ Add Barcode")
            btn_add_alias.clicked.connect(self._add_alias)
            btn_del_alias = QPushButton("Remove")
            btn_del_alias.clicked.connect(self._remove_alias)
            alias_btns.addWidget(btn_add_alias)
            alias_btns.addWidget(btn_del_alias)
        alias_btns.addStretch()
        alias_layout.addLayout(alias_btns)

        bottom_row.addWidget(alias_group, 1)
        self._load_aliases()

        layout.addLayout(bottom_row)

    def _build_online_notes_group(self, layout):
        notes_group = QGroupBox("Online Shop Description")
        notes_lay = QVBoxLayout(notes_group)
        notes_lay.setContentsMargins(8, 6, 8, 6)
        self._txt_notes = QPlainTextEdit()
        self._txt_notes.setPlaceholderText(
            "Write a short product description for the online shop page (optional)…"
        )
        self._txt_notes.setPlainText(self._online_notes)
        self._txt_notes.setFixedHeight(80)
        self._txt_notes.setReadOnly(self._read_only)
        notes_lay.addWidget(self._txt_notes)
        layout.addWidget(notes_group)

    def _build_bottom_action_buttons(self, layout):
        act_row = QHBoxLayout()
        btn_history = QPushButton("📋 View Movement History")
        btn_history.setFixedHeight(30)
        btn_history.clicked.connect(self._view_history)
        act_row.addWidget(btn_history)

        btn_print_label = QPushButton("🖨 Print Label")
        btn_print_label.setFixedHeight(30)
        btn_print_label.clicked.connect(lambda: self._print_label(large=False))
        act_row.addWidget(btn_print_label)

        btn_print_large_label = QPushButton("🖨 Print Large Label")
        btn_print_large_label.setFixedHeight(30)
        btn_print_large_label.clicked.connect(lambda: self._print_label(large=True))
        act_row.addWidget(btn_print_large_label)

        btn_print_edikio = QPushButton("🖨 Print Edikio Card")
        btn_print_edikio.setFixedHeight(30)
        btn_print_edikio.clicked.connect(self._print_edikio_label)
        act_row.addWidget(btn_print_edikio)

        from utils.role_access import current_user_is_admin
        if not self._read_only and current_user_is_admin():   # merging cannot be undone
            btn_merge = QPushButton("Merge into…")
            btn_merge.setFixedHeight(30)
            btn_merge.clicked.connect(self._merge_product)
            act_row.addWidget(btn_merge)

        act_row.addStretch()
        if not self._read_only:
            save_btn = QPushButton("Save  [Ctrl+S]")
            save_btn.setFixedHeight(35)
            save_btn.clicked.connect(self._save)
            act_row.addWidget(save_btn)
        close_label = "Close  [Esc]" if self._read_only else "Cancel  [Esc]"
        cancel_btn = QPushButton(close_label)
        cancel_btn.setFixedHeight(35)
        cancel_btn.clicked.connect(self.close)
        act_row.addWidget(cancel_btn)
        layout.addLayout(act_row)

    # ── Edit popup helpers ────────────────────────────────────────────

    def _edit_barcode(self):
        if self._selling_unit_guard(): return
        new_bc = text_popup("Edit Barcode", "Barcode", self.product['barcode'], self)
        if new_bc is None or new_bc == self.product['barcode']:
            return
        try:
            product_controller.rename_barcode(self.barcode, new_bc)
            self.barcode = new_bc
            self.lbl_barcode.setText(new_bc)
            QMessageBox.information(self, "Updated", "Barcode updated to " + repr(new_bc))
        except ValueError as e:
            QMessageBox.warning(self, "Barcode Exists", str(e))
        except Exception as e:
            show_error(self, "Could not update barcode.", e)

    def _merge_product(self):
        from views.products.product_merge_dialog import MergeProductDialog
        dlg = MergeProductDialog(self.barcode, self.product['description'], self)
        if dlg.exec():
            QMessageBox.information(
                self, "Merged",
                f"Merged into {dlg.merged_into}. This product no longer exists.")
            if self.on_save:
                self.on_save()
            self.close()

    def _edit_description(self):
        if self._selling_unit_guard(): return
        val = text_popup("Edit Description", "Description", self._description, self)
        if val is not None:
            self._description = val
            self.lbl_desc.setText(val)

    def _edit_brand(self):
        val = text_popup_optional("Edit Brand", "Brand", self._brand, self)
        if val is not None:
            self._brand = val
            self.lbl_brand.setText(val or "—")

    def _edit_plu(self):
        if self._selling_unit_guard(): return
        val = text_popup_optional("Edit PLU", "PLU", self._plu, self)
        if val is not None:
            self._plu = val
            self.lbl_plu.setText(val or "—")

    def _sync_tare_enabled(self):
        """Tare (g) is active only while Variable Weight is ticked."""
        on = bool(self._variable_wt) and not self._read_only
        self._btn_tare.setEnabled(on)
        self.lbl_tare.setEnabled(bool(self._variable_wt))
        self.lbl_tare.setToolTip(
            "Tare weight in grams (g): the weight of the container/packaging.\n"
            "Stored for the future weigh-and-label scale and POS scale; "
            "not used by anything yet."
            + ("" if self._variable_wt else "\nTick Variable Weight to edit."))

    def _tare_text(self):
        return f"{self._tare_g} g" if self._tare_g else "— (none)"

    def _edit_tare(self):
        val = number_popup("Edit Tare", "Tare weight (grams, g)", self._tare_g, self)
        if val is not None:
            self._tare_g = int(val)
            self.lbl_tare.setText(self._tare_text())

    _DATE_TYPES = {'best_before': 'Best Before', 'use_by': 'Use By',
                   'packed_on': 'Packed On', 'baked_on': 'Baked On'}

    @staticmethod
    def _elide(text, n=28):
        return (text[:n] + "…") if len(text) > n else (text or "—")

    def _shelf_text(self):
        return f"{self._shelf_life_days} days" if self._shelf_life_days else "— (no date)"

    def _edit_shelf_life(self):
        val = number_popup("Edit Shelf Life", "Shelf life (days from packing)", self._shelf_life_days, self)
        if val is not None:
            self._shelf_life_days = int(val)
            self.lbl_shelf.setText(self._shelf_text())

    def _edit_date_type(self):
        names = list(self._DATE_TYPES.values())
        val = choice_popup("Edit Date Type", "Date type", names, self._DATE_TYPES[self._date_type], self)
        if val is not None:
            self._date_type = next(k for k, v in self._DATE_TYPES.items() if v == val)
            self.lbl_date_type.setText(val)

    def _label_format_name(self):
        for f in self._label_formats:
            if f['id'] == self._label_format_id:
                return f['name']
        return self._label_formats[0]['name'] + " (default)" if self._label_formats else "—"

    def _edit_label_format(self):
        if not self._label_formats:
            return
        names = [f['name'] for f in self._label_formats]
        cur = next((f['name'] for f in self._label_formats if f['id'] == self._label_format_id), names[0])
        val = choice_popup("Edit Label Size", "Label size", names, cur, self)
        if val is not None:
            self._label_format_id = self._label_formats[names.index(val)]['id']
            self.lbl_label_fmt.setText(self._label_format_name())

    def _edit_ingredients(self):
        val = text_popup_optional("Edit Ingredients", "Ingredients", self._ingredients, self)
        if val is not None:
            self._ingredients = val
            self.lbl_ingredients.setText(self._elide(val))
            self.lbl_ingredients.setToolTip(val)

    def _edit_allergens(self):
        val = text_popup_optional("Edit Allergens", "Allergens", self._allergens, self)
        if val is not None:
            self._allergens = val
            self.lbl_allergens.setText(self._elide(val))
            self.lbl_allergens.setToolTip(val)

    def _edit_country(self):
        val = text_popup_optional("Edit Country of Origin", "Country of origin", self._country, self)
        if val is not None:
            self._country = val
            self.lbl_country.setText(val or "—")

    def _edit_carton_sku(self):
        val = text_popup_optional("Edit Carton SKU", "Carton SKU", self._carton_sku, self)
        if val is not None:
            self._carton_sku = val
            self.lbl_carton_sku.setText(val or "—")

    def _group_name(self):
        if not self._group_id:
            return "— No Group —"
        for g in self._groups:
            if g['id'] == self._group_id:
                return g['name']
        return "— No Group —"

    def _edit_group(self):
        dept_groups = [g for g in self._groups if g['department_id'] == self._dept_id]
        names = ["— No Group —"] + [g['name'] for g in dept_groups]
        ids   = [None]           + [g['id']   for g in dept_groups]
        current_name = self._group_name()
        val = choice_popup("Edit Group", "Group", names, current_name, self)
        if val is not None:
            self._group_id = ids[names.index(val)]
            self.lbl_group.setText(val)

    def _edit_dept(self):
        names = [d['name'] for d in self._depts]
        ids   = [d['id']   for d in self._depts]
        current = names[ids.index(self._dept_id)] if self._dept_id in ids else names[0]
        val = choice_popup("Edit Department", "Department", names, current, self)
        if val is not None:
            self._dept_id = ids[names.index(val)]
            self.lbl_dept.setText(val)

    def _load_product_suppliers(self):
        return product_controller.get_product_suppliers(
            self.barcode,
            fallback_supplier_id=self._supplier_id,
            fallback_sku=self._supplier_sku,
            fallback_pack_qty=self._pack_qty,
            fallback_pack_unit=self._pack_unit,
        )

    def _edit_supplier(self):
        from views.products.supplier_links_dialog import SupplierLinksDialog
        dlg = SupplierLinksDialog(self._product_suppliers, self._suppliers, self._read_only, parent=self)
        dlg.exec()
        self.lbl_supplier.setText(self._supplier_name())

    def _edit_unit(self):
        # Match case-insensitively: existing products may still have an
        # upper-case value stored from before the choice list was
        # lower-cased, and the popup should still pre-select it correctly.
        current = next((u for u in UNITS if u.lower() == self._unit.lower()), self._unit)
        val = choice_popup("Edit Unit", "Unit", UNITS, current, self)
        if val is not None:
            self._unit = val
            self.lbl_unit.setText(val)

    def _edit_sell(self):
        val = price_popup(
            "Edit Sell Price", "Sell Price", self._sell_price, self,
            preview=lambda v: margin_html(v, self._cost_price, self._tax_rate))
        if val is not None:
            self._sell_price = val
            self.lbl_sell.setText(f"${val:.2f}")
            self._refresh_gp()

    def _edit_cost(self):
        if self._is_selling_unit:
            QMessageBox.information(
                self, "Cost Price",
                "The cost of a selling unit is worked out from the main product's cost "
                "and the packaging set on it, so it is changed there.")
            return
        val = price_popup(
            "Edit Cost Price", "Cost Price", self._cost_price, self,
            preview=lambda v: margin_html(self._sell_price, v, self._tax_rate))
        if val is not None:
            self._cost_price = val
            self.lbl_cost.setText(f"${val:.4f}")
            self._refresh_gp()

    def _edit_tax(self):
        options = ["GST Free (0%)", "GST (10%)"]
        val = choice_popup("Edit Tax Rate", "Tax Rate", options, self._tax_label(), self)
        if val is not None:
            self._tax_rate = 10.0 if "10%" in val else 0.0
            self.lbl_tax.setText(val)

    def _edit_reorder_point(self):
        val = number_popup(
            "Edit Reorder Point",
            "Reorder Point (Min) — reorders once stock falls below this",
            self._reorder_point, self,
        )
        if val is not None:
            self._reorder_point = val
            self.lbl_reorder_pt.setText(str(int(val)))


    def _edit_reorder_max(self):
        val = number_popup(
            "Edit Reorder Max",
            "Reorder Max (0 = order 1 unit when triggered)",
            self._reorder_max, self,
        )
        if val is not None:
            self._reorder_max = val
            self.lbl_reorder_max.setText(str(int(val)))

    # ── Helpers ───────────────────────────────────────────────────────

    def _dept_name(self):
        for d in self._depts:
            if d['id'] == self._dept_id:
                return d['name']
        return "Unknown"

    def _supplier_name(self):
        for entry in self._product_suppliers:
            if entry['is_default']:
                return entry['supplier_name']
        return "-- None --"

    def _tax_label(self):
        return "GST (10%)" if self._tax_rate == 10.0 else "GST Free (0%)"

    def _refresh_gp(self):
        import controllers.product_controller as product_ctrl
        import config.styles as styles
        from config.constants import GP_WARN_THRESHOLD, GP_BAD_THRESHOLD
        sell, cost, tax = self._sell_price, self._cost_price, self._tax_rate
        # A selling unit is costed from its master product, plus any packaging.
        su = (product_ctrl.get_selling_unit_costing(self.product['barcode'])
              if self._is_selling_unit else None)
        if su:
            cost, tax = su['cost_price'], su['tax_rate']
            sell = su['sell_price'] or sell
        gp = product_ctrl.calculate_gross_profit(sell, cost, tax)
        if gp is None:
            text = f"<b style='color:{styles.CLR_GP_NONE}'>--</b>"
        else:
            color = (styles.CLR_GP_OK   if gp >= GP_WARN_THRESHOLD else
                     styles.CLR_GP_WARN if gp >= GP_BAD_THRESHOLD  else
                     styles.CLR_GP_BAD)
            text = f"<b style='color:{color}'>{gp:.1f}%</b>"
        self.lbl_gp.setText(text)

    # ── Image helpers ─────────────────────────────────────────────────

    def _image_path(self):
        import controllers.product_controller as product_ctrl
        return product_ctrl.find_product_image(self.barcode)

    def _load_image_preview(self):
        path = self._image_path()
        if path:
            pix = QPixmap(path).scaled(
                80, 80,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation
            )
            self._img_label.setPixmap(pix)
            self._img_path_lbl.setText(os.path.basename(path))
        else:
            self._img_label.setText("No image")
            self._img_label.setPixmap(QPixmap())
            self._img_path_lbl.setText("No image")

    def _upload_image(self):
        import controllers.product_controller as product_ctrl
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Product Image",
            os.path.expanduser("~"),
            "Images (*.jpg *.jpeg *.png *.webp *.bmp);;All Files (*)"
        )
        if not path:
            return
        pix = QPixmap(path)
        if pix.isNull():
            QMessageBox.warning(self, "Invalid Image", "Could not load the selected file.")
            return
        pix = pix.scaled(
            600, 600,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation
        )
        dest = product_ctrl.prepare_image_destination(self.barcode)
        pix.save(dest, "JPEG", 88)
        self._load_image_preview()

    def _remove_image(self):
        import controllers.product_controller as product_ctrl
        if not product_ctrl.find_product_image(self.barcode):
            return
        if QMessageBox.question(
            self, "Remove Image",
            "Remove the product image?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        ) == QMessageBox.StandardButton.Yes:
            product_ctrl.delete_product_image(self.barcode)
            self._load_image_preview()

    def _load_aliases(self):
        aliases = product_controller.get_aliases(self.barcode)
        self.alias_table.setRowCount(0)
        for a in aliases:
            r = self.alias_table.rowCount()
            self.alias_table.insertRow(r)
            self.alias_table.setItem(r, 0, QTableWidgetItem(a['alias_barcode']))
            self.alias_table.setItem(r, 1, QTableWidgetItem(a['description'] or ''))
            self.alias_table.setItem(r, 2, QTableWidgetItem(local_timestamp(a['created_at'])[:10]))
            self.alias_table.item(r, 0).setData(Qt.ItemDataRole.UserRole, a['id'])

    def _add_alias(self):
        dlg = AddAliasDialog(master_barcode=self.barcode, parent=self)
        if dlg.exec():
            self._load_aliases()

    def _remove_alias(self):
        row = self.alias_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Remove", "Select a barcode first.")
            return
        alias_id = self.alias_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if QMessageBox.question(self, "Confirm", "Remove this alternate barcode?") == QMessageBox.StandardButton.Yes:
            product_controller.delete_alias(alias_id)
            self._load_aliases()

    # ── Selling Units ─────────────────────────────────────────────────

    def _build_selling_units_section(self) -> 'SellingUnitsPanel':
        from views.products.selling_units_panel import SellingUnitsPanel
        self._selling_units_panel = SellingUnitsPanel(
            self.barcode, lambda: self._sell_price, parent=self,
            get_master_costing=lambda: (self._cost_price, self._tax_rate)
        )
        return self._selling_units_panel

    def _show_on_order_detail(self):
        from PyQt6.QtGui import QShortcut, QKeySequence
        rows = product_controller.get_stock_on_order_detail(self.barcode)
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Stock on Order — {self.product['description']}")
        dlg.setMinimumSize(560, 300)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)
        if not rows:
            lay.addWidget(QLabel("No open purchase orders for this product."))
        else:
            tbl = QTableWidget()
            tbl.setColumnCount(4)
            tbl.setHorizontalHeaderLabels(["PO Number", "Supplier", "Qty (units)", "Status"])
            hdr = tbl.horizontalHeader()
            hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
            hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
            hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
            tbl.setColumnWidth(0, 130)
            tbl.setColumnWidth(2, 100)
            tbl.setColumnWidth(3, 90)
            tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
            tbl.verticalHeader().setVisible(False)
            for row in rows:
                r = tbl.rowCount()
                tbl.insertRow(r)
                tbl.setItem(r, 0, QTableWidgetItem(row['po_number']))
                tbl.setItem(r, 1, QTableWidgetItem(row['supplier_name']))
                qty_item = QTableWidgetItem(str(as_qty(row['qty_units'])))
                qty_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                tbl.setItem(r, 2, qty_item)
                status_item = QTableWidgetItem(row['status'])
                status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                tbl.setItem(r, 3, status_item)
            lay.addWidget(tbl)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        close_btn = QPushButton("Close  [Esc]")
        close_btn.setFixedHeight(32)
        close_btn.clicked.connect(dlg.accept)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)
        QShortcut(QKeySequence("Escape"), dlg, dlg.accept)
        dlg.exec()

    def _print_label(self, large=False):
        from views.products.label_print_actions import print_shelf_label
        print_shelf_label(
            self, barcode=self.barcode, description=self._description,
            sell_price=self._sell_price, plu=self._plu or None, large=large,
        )

    def _print_label_via_pdf(self, large=False):
        from views.products.label_print_actions import print_shelf_label_via_pdf
        print_shelf_label_via_pdf(
            self, barcode=self.barcode, description=self._description,
            sell_price=self._sell_price, plu=self._plu or None, large=large,
        )

    def _print_edikio_label(self):
        from views.products.label_print_actions import print_edikio_label
        print_edikio_label(
            self, barcode=self.barcode, description=self._description,
            sell_price=self._sell_price, unit=self._unit,
        )

    def _print_edikio_label_via_pdf(self):
        from views.products.label_print_actions import print_edikio_label_via_pdf
        print_edikio_label_via_pdf(
            self, barcode=self.barcode, description=self._description,
            sell_price=self._sell_price, unit=self._unit,
        )

    def _view_history(self):
        from views.products.transaction_history_dialog import show_movement_history_dialog
        show_movement_history_dialog(self, self.barcode, self._view_transaction_popup)

    def _view_transaction_popup(self, parent, reference: str):
        """Show the full POS receipt (all line items across all products,
        plus receipt number and totals) for a SALE row's reference."""
        from views.products.transaction_history_dialog import show_receipt_dialog
        show_receipt_dialog(parent, reference)

    def _save(self):
        if self._read_only:
            return
        default_sup = next((s for s in self._product_suppliers if s['is_default']), None)
        self._supplier_id = default_sup['supplier_id'] if default_sup else None
        # Sync products table from default supplier's per-supplier values
        supplier_sku = default_sup.get('supplier_sku', '') if default_sup else ''
        pack_qty     = default_sup.get('pack_qty', 1)     if default_sup else 1
        pack_unit    = default_sup.get('pack_unit', 'ea') if default_sup else 'ea'
        try:
            product_controller.save_product(
                barcode=self.barcode,
                description=self._description,
                brand=self._brand,
                plu=self._plu,
                supplier_sku=supplier_sku,
                pack_qty=pack_qty,
                pack_unit=pack_unit,
                group_id=self._group_id,
                department_id=self._dept_id,
                supplier_id=self._supplier_id,
                unit=self._unit,
                sell_price=self._sell_price,
                cost_price=self._cost_price,
                tax_rate=self._tax_rate,
                reorder_point=self._reorder_point,
                reorder_max=self._reorder_max,
                variable_weight=int(self._variable_wt),
                expected=int(self._in_stocktake),
                active=int(self._active),
                auto_reorder=int(self._auto_reorder),
                online_available=int(self._online_available),
                online_notes=self._txt_notes.toPlainText().strip(),
                order_prep_include=int(self._order_prep_include),
                warehouse_order_include=int(self._warehouse_order_include),
                product_suppliers=self._product_suppliers,
                carton_sku=self._carton_sku,
                tare_g=self._tare_g,
                shelf_life_days=self._shelf_life_days,
                date_type=self._date_type,
                label_format_id=self._label_format_id,
                ingredients=self._ingredients,
                allergens=self._allergens,
                country_of_origin=self._country,
            )
            if self.on_save:
                self.on_save()
            self.close()
        except ValueError as e:
            QMessageBox.warning(self, "Validation", str(e))
        except Exception as e:
            show_error(self, "Could not save product.", e)


# AddAliasDialog lives in views/products/product_alias_dialog.py — imported above.
