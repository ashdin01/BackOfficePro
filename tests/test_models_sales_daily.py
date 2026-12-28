"""Tests for models/sales_daily.py."""
import pytest
import models.sales_daily as sd_model


@pytest.fixture()
def seeded_sales(db_conn):
    """Insert a handful of sales_daily rows for test assertions."""
    rows = [
        ('2026-05-01', '100', 'Apples', 'FRUIT', 5.0, 10.00),
        ('2026-05-02', '100', 'Apples', 'FRUIT', 3.0,  6.00),
        ('2026-05-01', '200', 'Milk 2L', 'DAIRY', 8.0, 24.00),
    ]
    db_conn.executemany("""
        INSERT OR IGNORE INTO sales_daily
            (sale_date, plu, plu_name, sub_group, quantity, sales_dollars)
        VALUES (?,?,?,?,?,?)
    """, rows)
    db_conn.commit()


class TestTableExists:
    def test_table_exists_returns_true(self, test_db):
        assert sd_model.table_exists() is True


class TestGetGroups:
    def test_empty_when_no_data(self, test_db):
        assert sd_model.get_groups() == []

    def test_returns_distinct_groups(self, test_db, seeded_sales):
        groups = sd_model.get_groups()
        assert 'FRUIT' in groups
        assert 'DAIRY' in groups
        assert len(groups) == len(set(groups))


class TestGetStats:
    def test_zeros_on_empty_range(self, test_db):
        stats = sd_model.get_stats('2026-01-01', '2026-01-31')
        assert stats['total_rev'] == 0
        assert stats['total_qty'] == 0

    def test_totals_correct(self, test_db, seeded_sales):
        stats = sd_model.get_stats('2026-05-01', '2026-05-02')
        assert stats['total_qty'] == pytest.approx(16.0)   # 5+3+8
        assert stats['total_days'] == 2

    def test_group_filter(self, test_db, seeded_sales):
        stats = sd_model.get_stats('2026-05-01', '2026-05-02', group='DAIRY')
        assert stats['total_qty'] == pytest.approx(8.0)

    def test_top_name_populated(self, test_db, seeded_sales):
        stats = sd_model.get_stats('2026-05-01', '2026-05-02')
        assert stats['top_name'] is not None


class TestGetByProduct:
    def test_empty_when_no_data(self, test_db):
        assert sd_model.get_by_product('2026-01-01', '2026-01-31') == []

    def test_groups_by_plu(self, test_db, seeded_sales):
        rows = sd_model.get_by_product('2026-05-01', '2026-05-02')
        plus = {r['plu'] for r in rows}
        assert '100' in plus
        assert '200' in plus

    def test_aggregates_across_dates(self, test_db, seeded_sales):
        rows = sd_model.get_by_product('2026-05-01', '2026-05-02')
        apples = next(r for r in rows if r['plu'] == '100')
        assert apples['qty'] == pytest.approx(8.0)   # 5+3


class TestGetByDay:
    def test_empty_when_no_data(self, test_db):
        assert sd_model.get_by_day('2026-01-01', '2026-01-31') == []

    def test_one_row_per_date(self, test_db, seeded_sales):
        rows = sd_model.get_by_day('2026-05-01', '2026-05-02')
        dates = {r['sale_date'] for r in rows}
        assert dates == {'2026-05-01', '2026-05-02'}


class TestGetLastImportDate:
    def test_returns_none_when_empty(self, test_db):
        assert sd_model.get_last_import_date() is None

    def test_returns_most_recent_date(self, test_db, seeded_sales):
        from datetime import date
        result = sd_model.get_last_import_date()
        assert result == date(2026, 5, 2)


class TestGetSalesForBarcode:
    def test_returns_none_when_no_plu_mapping(self, test_db, product_barcode):
        assert sd_model.get_sales_for_barcode(product_barcode) is None

    def test_returns_dict_when_mapped(self, test_db, db_conn, product_barcode, seeded_sales):
        db_conn.execute(
            "INSERT OR IGNORE INTO plu_barcode_map (plu, barcode) VALUES (100, ?)",
            (product_barcode,)
        )
        db_conn.commit()
        result = sd_model.get_sales_for_barcode(product_barcode)
        assert result is not None
        for key in ('last_week', 'two_weeks', 'this_month', 'ytd'):
            assert key in result


class TestGetWeightForBarcode:
    def test_returns_none_when_no_plu_mapping(self, test_db, product_barcode):
        assert sd_model.get_weight_for_barcode(product_barcode) is None

    def test_returns_dict_when_mapped(self, test_db, db_conn, product_barcode, seeded_sales):
        db_conn.execute(
            "INSERT OR IGNORE INTO plu_barcode_map (plu, barcode) VALUES (100, ?)",
            (product_barcode,)
        )
        db_conn.commit()
        result = sd_model.get_weight_for_barcode(product_barcode)
        assert result is not None
        for key in ('last_week', 'two_weeks', 'this_month', 'ytd'):
            assert key in result

    def test_sums_weight_kg_within_this_month(self, test_db, db_conn, product_barcode):
        from datetime import date
        today = date.today()
        db_conn.execute(
            "INSERT OR IGNORE INTO plu_barcode_map (plu, barcode) VALUES (900, ?)",
            (product_barcode,)
        )
        db_conn.execute("""
            INSERT INTO sales_daily (sale_date, plu, plu_name, weight_kg, quantity, sales_dollars)
            VALUES (?, '900', 'Weighed Item', 2.5, 1, 0)
        """, (today.replace(day=1).isoformat(),))
        db_conn.commit()
        result = sd_model.get_weight_for_barcode(product_barcode)
        assert result['this_month'] == pytest.approx(2.5)


class TestGetWeightForBarcodeErrorHandling:
    def test_db_error_returns_none(self, test_db, monkeypatch):
        monkeypatch.setattr(sd_model, "db_conn", _boom_db_conn())
        assert sd_model.get_weight_for_barcode("0000000000000") is None


class TestGetSalesForBarcodeRange:
    def test_returns_none_when_no_plu_mapping(self, test_db, product_barcode):
        result = sd_model.get_sales_for_barcode_range(
            product_barcode, '2026-05-01', '2026-05-31'
        )
        assert result is None

    def test_returns_int_when_mapped(self, test_db, db_conn, product_barcode, seeded_sales):
        db_conn.execute(
            "INSERT OR IGNORE INTO plu_barcode_map (plu, barcode) VALUES (100, ?)",
            (product_barcode,)
        )
        db_conn.commit()
        result = sd_model.get_sales_for_barcode_range(
            product_barcode, '2026-05-01', '2026-05-02'
        )
        assert isinstance(result, int)
        assert result >= 0


class TestGetSalesForBarcodesRangeEmpty:
    def test_empty_barcodes_returns_empty_dict(self, test_db):
        assert sd_model.get_sales_for_barcodes_range([], '2026-05-01', '2026-05-31') == {}


def _boom_db_conn():
    """A db_conn() replacement whose connection raises on every execute()."""
    from contextlib import contextmanager
    from unittest.mock import MagicMock

    @contextmanager
    def _ctx():
        mock_conn = MagicMock()
        mock_conn.execute.side_effect = Exception("db exploded")
        yield mock_conn
    return _ctx


class TestGetSalesForBarcodeErrorHandling:
    def test_db_error_returns_none(self, test_db, monkeypatch):
        monkeypatch.setattr(sd_model, "db_conn", _boom_db_conn())
        assert sd_model.get_sales_for_barcode("0000000000000") is None


class TestGetSalesForBarcodeRangeErrorHandling:
    def test_db_error_returns_none(self, test_db, monkeypatch):
        monkeypatch.setattr(sd_model, "db_conn", _boom_db_conn())
        result = sd_model.get_sales_for_barcode_range(
            "0000000000000", "2026-01-01", "2026-01-31"
        )
        assert result is None


class TestBackfillMovementsErrorHandling:
    def test_db_error_is_logged_and_swallowed(self, test_db, monkeypatch, product_barcode):
        monkeypatch.setattr(sd_model, "db_conn", _boom_db_conn())
        sd_model.backfill_movements('999', product_barcode)  # must not raise


class TestGetGroupsException:
    def test_exception_returns_empty_list(self, test_db, monkeypatch):
        import models.sales_daily as sd_mod
        from contextlib import contextmanager

        @contextmanager
        def bad_conn():
            from unittest.mock import MagicMock
            mock = MagicMock()
            mock.execute.side_effect = Exception("DB boom")
            mock.__enter__ = lambda s: mock
            mock.__exit__ = MagicMock(return_value=False)
            yield mock

        monkeypatch.setattr(sd_mod, "db_conn", bad_conn)
        result = sd_mod.get_groups()
        assert result == []


class TestBackfillMovements:
    def test_backfill_creates_movements_for_orphaned_sales(
        self, test_db, product_barcode, db_conn
    ):
        db_conn.execute("""
            INSERT INTO sales_daily (sale_date, plu, plu_name, quantity, sales_dollars)
            VALUES ('2026-04-01', '555', 'Orphan Product', 3, 9.00)
        """)
        db_conn.commit()
        sd_model.backfill_movements('555', product_barcode)
        rows = db_conn.execute(
            "SELECT * FROM stock_movements WHERE barcode=? AND movement_type='SALE'",
            (product_barcode,)
        ).fetchall()
        assert len(rows) == 1
        assert rows[0]['quantity'] == pytest.approx(-3.0)

    def test_backfill_skips_already_backfilled(self, test_db, product_barcode, db_conn):
        db_conn.execute("""
            INSERT INTO sales_daily (sale_date, plu, plu_name, quantity, sales_dollars)
            VALUES ('2026-04-02', '666', 'Already Done', 2, 6.00)
        """)
        db_conn.execute("""
            INSERT INTO stock_movements
                (barcode, movement_type, quantity, reference, notes, created_by)
            VALUES (?, 'SALE', -2, 'SALE-2026-04-02-PLU666', 'already done', 'system')
        """, (product_barcode,))
        db_conn.commit()
        sd_model.backfill_movements('666', product_barcode)
        rows = db_conn.execute(
            "SELECT * FROM stock_movements WHERE barcode=? AND reference LIKE 'SALE-2026-04-02%'",
            (product_barcode,)
        ).fetchall()
        assert len(rows) == 1  # not doubled

    def test_backfill_no_orphans_does_nothing(self, test_db, product_barcode):
        sd_model.backfill_movements('777', product_barcode)  # no sales_daily rows


class TestBackfillIgnoresVersionedReferences:
    """scripts/import_sales.py writes SALE-<date>-PLU<n>-Q<total> references.
    A day already deducted under that format must not look orphaned."""

    def test_backfill_skips_day_already_deducted_under_versioned_reference(
        self, test_db, product_barcode, db_conn
    ):
        db_conn.execute("""
            INSERT INTO sales_daily (sale_date, plu, plu_name, quantity, sales_dollars)
            VALUES ('2026-09-20', '1027', 'Cracker', 1, 6.49)
        """)
        db_conn.execute("""
            INSERT INTO stock_movements
                (barcode, movement_type, quantity, reference, notes, created_by)
            VALUES (?, 'SALE', -1, 'SALE-2026-09-20-PLU1027-Q1', 'delta import', 'CSV Import')
        """, (product_barcode,))
        db_conn.commit()

        sd_model.backfill_movements('1027', product_barcode)

        rows = db_conn.execute(
            "SELECT * FROM stock_movements WHERE barcode=? AND movement_type='SALE'",
            (product_barcode,)
        ).fetchall()
        assert len(rows) == 1  # not doubled


class TestBackfillSellingUnits:
    """A case sale comes off the single item; it must not be deducted again."""

    @pytest.fixture()
    def case(self, test_db, db_conn, product_barcode):
        dept = db_conn.execute("SELECT department_id FROM products WHERE barcode=?",
                               (product_barcode,)).fetchone()[0]
        db_conn.execute("INSERT INTO products (barcode, description, department_id) "
                        "VALUES ('CASE', 'Case', ?)", (dept,))
        db_conn.execute("INSERT INTO product_selling_units (master_barcode, barcode, label, unit_qty) "
                        "VALUES (?, 'CASE', 'Case', 24)", (product_barcode,))
        for day, qty in (('2026-05-01', 3), ('2026-05-02', 2)):
            db_conn.execute("INSERT INTO sales_daily (sale_date, plu, plu_name, quantity, sales_dollars) "
                            "VALUES (?, '455', 'Case', ?, 1)", (day, qty))
        db_conn.commit()
        return product_barcode

    def _moves(self, db_conn):
        return [tuple(r) for r in db_conn.execute(
            "SELECT barcode, quantity, reference FROM stock_movements ORDER BY reference")]

    def test_missing_days_come_off_the_master_in_singles(self, case, db_conn):
        sd_model.backfill_movements('455', 'CASE')
        assert [(b, q) for b, q, _ in self._moves(db_conn)] == [(case, -72), (case, -48)]

    def test_days_already_deducted_are_left_alone(self, case, db_conn):
        # one day taken off the master by the import, one off the case before it was linked
        for bc, qty, ref in ((case, -72, 'SALE-2026-05-01-PLU455-Q3'),
                             ('CASE', -2, 'SALE-2026-05-02-PLU455')):
            db_conn.execute("INSERT INTO stock_movements (barcode, movement_type, quantity, reference) "
                            "VALUES (?, 'SALE', ?, ?)", (bc, qty, ref))
        db_conn.commit()
        sd_model.backfill_movements('455', 'CASE')
        assert len(self._moves(db_conn)) == 2
