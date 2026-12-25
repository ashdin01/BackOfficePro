import csv

import pytest

from scripts import import_sales


def _write(path, total, *lines):
    """lines: (plu, weight, nominal, disc, pct, sales, qty)"""
    out = [["header"] * 36]
    for plu, weight, nominal, disc, pct, sales, qty in lines:
        row = [""] * 36
        row[12] = total
        row[19:30] = [plu, "TEST", weight, nominal, disc, pct, sales, qty,
                      "GROUP", "0.00", "23/12/2026"]
        out.append(row)
    with open(path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(out)
    return str(path)


def test_line_of_1000_or_more_is_kept(tmp_path, capsys):
    path = _write(tmp_path / "s.csv", "1,316.94",
                  ("70", "57.254", "1,313.92", "-1.90", "9.3%", "1,311.99", "84"),
                  ("10586", "0.000", "4.95", "0.00", "0.0%", "4.95", "1"))
    rows = import_sales.parse_csv(path)
    assert [r["plu"] for r in rows] == ["70", "10586"]
    assert rows[0]["sales_dollars"] == 1311.99
    assert rows[0]["nominal_price"] == 1313.92
    assert "WARNING" not in capsys.readouterr().out


def test_unreadable_line_is_reported(tmp_path, capsys):
    path = _write(tmp_path / "s.csv", "14.95",
                  ("70", "0", "10.00", "0", "0%", "n/a", "1"),
                  ("71", "0", "4.95", "0", "0%", "4.95", "1"))
    rows = import_sales.parse_csv(path)
    out = capsys.readouterr().out
    assert [r["plu"] for r in rows] == ["71"]
    assert "PLU 70" in out
    assert "do not match the report total" in out


@pytest.mark.parametrize("text, value", [
    ("1,311.99", 1311.99), ("-1,039.35", -1039.35), ("1,234,567.8", 1234567.8),
    ("9.3%", 9.3), ("", 0.0), ("0.00", 0.0),
])
def test_num(text, value):
    assert import_sales._num(text) == value
