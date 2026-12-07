from PyQt6.QtWidgets import QDoubleSpinBox

from utils.quantity import as_qty


class QtySpinBox(QDoubleSpinBox):
    """Quantity input that takes decimal weights but shows whole numbers plainly
    (12, 12.5). value() returns an int when whole."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDecimals(3)
        self.setMaximum(999999)

    def textFromValue(self, value):
        return str(as_qty(value))

    def value(self):
        return as_qty(super().value())
