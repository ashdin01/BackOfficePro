"""Quantities that may be whole units or decimal weights (e.g. a 12.5 kg carton)."""


def as_qty(value, default=0):
    """Return value as an int when whole, else a float rounded to 3 dp.

    Use instead of int() on pack sizes and received units: int() silently
    turns a 12.5 kg carton into 12.
    """
    if value is None or value == '':
        return default
    number = round(float(value), 3)
    return int(number) if number.is_integer() else number


def pack_size(value):
    """Carton size: as_qty, falling back to 1 when missing or not positive."""
    size = as_qty(value, 1)
    return size if size > 0 else 1


def line_pack_size(line_pack, fallback, buy_unit='Carton'):
    """Carton size for an order line. The size recorded on the line wins; 1 is
    also what older lines hold when none was recorded, so then use fallback
    (the product / supplier-link size)."""
    size = pack_size(line_pack)
    if size != 1 or (buy_unit or 'Carton') not in ('Carton', '-'):
        return size
    return pack_size(fallback)


def fmt_qty(value, signed=False, commas=False) -> str:
    """A quantity for display: 12, 7.5, 0.25. Never rounds a fraction away."""
    number = as_qty(value)
    text = f"{number:,}" if commas else str(number)
    return f"+{text}" if signed and number > 0 else text
