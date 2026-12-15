"""What goods are bought as (a tray, a bin, a dec), as opposed to what is inside
(12 each, 300 kg). Only the wording and, for dec measures, the size differ:
stock and cost are always worked out from the contents."""
from config.constants import (BUY_UNITS, BUY_UNIT_FIXED_SIZE, BUY_UNIT_PLURALS, DEFAULT_BUY_UNIT,
                              NO_BUY_UNIT, SINGLE_ITEM_BUY_UNITS)
from utils.quantity import as_qty


def normalise(value) -> str:
    text = str(value or '').strip().lower()
    return next((u for u in BUY_UNITS if u.lower() == text), DEFAULT_BUY_UNIT)


def fixed_size(buy_unit):
    """10 for a Dec, 5 for a Half-Dec, None where the size varies."""
    return BUY_UNIT_FIXED_SIZE.get(normalise(buy_unit))


def option_label(buy_unit) -> str:
    size = fixed_size(buy_unit)
    return f"{buy_unit} ({size})" if size else buy_unit


def shown(buy_unit) -> str:
    """The Unit Type as printed on an order: blank when there is none."""
    name = normalise(buy_unit)
    return '' if name == NO_BUY_UNIT else name


def is_plain(buy_unit) -> bool:
    """Carton (the default), Each or none: a pack of 1 is then just a single item."""
    return normalise(buy_unit) in SINGLE_ITEM_BUY_UNITS


def plural(buy_unit, count) -> str:
    name = shown(buy_unit)
    if not name:
        return ''
    return name if abs(float(count)) == 1 else BUY_UNIT_PLURALS.get(name, name + "s")


def count_text(count, buy_unit) -> str:
    """'3 Trays', '1 Bin'."""
    return f"{as_qty(count)} {plural(buy_unit, count)}".rstrip()


def contents_unit(unit, product_unit=None) -> str:
    """What is inside a pack. A product stocked in kg or bunches is counted that
    way whatever an older supplier link says."""
    own = str(product_unit or '').strip().lower()
    if own == 'kg':
        return 'kg'
    if own == 'bunch':
        return 'Bunch'
    text = str(unit or '').strip()
    # 'ctn' was used as a contents unit before the two were separated.
    if text.lower() in ('', 'ctn'):
        return 'ea'
    return 'Bunch' if text.lower() == 'bunch' else text.lower()


def describe(buy_unit, size, unit) -> str:
    """'Tray (12 ea)', 'Bin (300 kg)'. A single item in a 'carton' is just 'ea'."""
    size = as_qty(size, 1)
    if size == 1 and is_plain(buy_unit):
        return contents_unit(unit)
    if not shown(buy_unit):
        return f"{size} {contents_unit(unit)}"
    return f"{normalise(buy_unit)} ({size} {contents_unit(unit)})"
