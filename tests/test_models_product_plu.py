"""Tests for models/product_plu.py (split from models/product.py in v7 refactor)."""
import sqlite3

import pytest
import models.product as product_model
import models.product_plu as plu_model
from database.migrations import migrate_v95


class TestGetAllPlu:
    def test_empty_when_no_plu_assigned(self, test_db, product_barcode):
        assert plu_model.get_all_plu() == []

    def test_returns_product_after_plu_set(self, test_db, product_barcode):
        plu_model.set_plu(product_barcode, '42')
        rows = plu_model.get_all_plu()
        assert any(r['barcode'] == product_barcode for r in rows)

    def test_ordered_numerically(self, test_db, db_conn, dept_id, supplier_id):
        for bc, plu in [('BC001', '10'), ('BC002', '2'), ('BC003', '1')]:
            db_conn.execute("""
                INSERT INTO products (barcode, description, department_id, supplier_id,
                    sell_price, cost_price, tax_rate, pack_qty, pack_unit, active, unit)
                VALUES (?, 'P', ?, ?, 1, 0.5, 10, 1, 'EA', 1, 'EA')
            """, (bc, dept_id, supplier_id))
        db_conn.commit()
        for bc, plu in [('BC001', '10'), ('BC002', '2'), ('BC003', '1')]:
            plu_model.set_plu(bc, plu)
        rows = plu_model.get_all_plu()
        plus = [r['plu'] for r in rows]
        assert plus == sorted(plus, key=lambda p: int(p))


class TestSetPlu:
    def test_set_plu_assigns_value(self, test_db, product_barcode):
        plu_model.set_plu(product_barcode, '99')
        rows = plu_model.get_all_plu()
        match = next((r for r in rows if r['barcode'] == product_barcode), None)
        assert match is not None
        assert match['plu'] == '99'

    def test_clear_plu_with_empty_string(self, test_db, product_barcode):
        plu_model.set_plu(product_barcode, '50')
        plu_model.set_plu(product_barcode, '')
        assert plu_model.get_all_plu() == []

    def test_duplicate_plu_raises_value_error(self, test_db, db_conn, dept_id, supplier_id, product_barcode):
        db_conn.execute("""
            INSERT INTO products (barcode, description, department_id, supplier_id,
                sell_price, cost_price, tax_rate, pack_qty, pack_unit, active, unit)
            VALUES ('BC_OTHER', 'Other', ?, ?, 1, 0.5, 10, 1, 'EA', 1, 'EA')
        """, (dept_id, supplier_id))
        db_conn.commit()
        plu_model.set_plu(product_barcode, '7')
        with pytest.raises(ValueError, match="7"):
            plu_model.set_plu('BC_OTHER', '7')

    def test_reassign_own_plu_does_not_raise(self, test_db, product_barcode):
        plu_model.set_plu(product_barcode, '11')
        plu_model.set_plu(product_barcode, '11')  # same barcode, same PLU — OK


class TestFindBarcodeByPlu:
    def test_returns_none_when_not_found(self, test_db):
        assert plu_model.find_barcode_by_plu('999') is None

    def test_returns_barcode_after_assignment(self, test_db, product_barcode):
        plu_model.set_plu(product_barcode, '55')
        assert plu_model.find_barcode_by_plu('55') == product_barcode

    def test_inactive_product_not_returned(self, test_db, db_conn, product_barcode):
        plu_model.set_plu(product_barcode, '60')
        db_conn.execute("UPDATE products SET active=0 WHERE barcode=?", (product_barcode,))
        db_conn.commit()
        assert plu_model.find_barcode_by_plu('60') is None


class TestDuplicatePluGroups:
    def test_no_duplicates_initially(self, test_db, product_barcode):
        plu_model.set_plu(product_barcode, '1')
        assert plu_model.get_duplicate_plu_groups() == []

    def test_detects_shared_plu(self, test_db, db_conn, dept_id, supplier_id, product_barcode):
        db_conn.execute("""
            INSERT INTO products (barcode, description, department_id, supplier_id,
                sell_price, cost_price, tax_rate, pack_qty, pack_unit, active, unit)
            VALUES ('DUP_BC', 'Dup', ?, ?, 1, 0.5, 10, 1, 'EA', 1, 'EA')
        """, (dept_id, supplier_id))
        db_conn.commit()
        db_conn.execute("UPDATE products SET plu='77' WHERE barcode=?", (product_barcode,))
        db_conn.execute("UPDATE products SET plu='77' WHERE barcode='DUP_BC'")
        db_conn.commit()
        groups = plu_model.get_duplicate_plu_groups()
        assert len(groups) == 2
        assert all(r['plu'] == '77' for r in groups)


class TestGetPluMapConflicts:
    def test_returns_empty_when_no_conflicts(self, test_db):
        assert plu_model.get_plu_map_conflicts() == []

    def test_detects_conflict(self, test_db, product_barcode, db_conn):
        # Set product plu to '100', plu_barcode_map to plu=200
        db_conn.execute(
            "UPDATE products SET plu='100' WHERE barcode=?", (product_barcode,)
        )
        db_conn.execute(
            "INSERT OR REPLACE INTO plu_barcode_map (plu, barcode) VALUES (200, ?)",
            (product_barcode,)
        )
        db_conn.commit()
        conflicts = plu_model.get_plu_map_conflicts()
        assert any(r['barcode'] == product_barcode for r in conflicts)


def _add(db_conn, barcode, dept_id, plu=None, active=1):
    db_conn.execute(
        "INSERT INTO products (barcode, description, department_id, plu, active) "
        "VALUES (?, ?, ?, ?, ?)", (barcode, barcode, dept_id, plu, active))
    db_conn.commit()


class TestUniquePlu:
    @pytest.fixture(autouse=True)
    def _migrated(self, db_conn):
        # The index comes from the migration, not the base schema.
        migrate_v95(db_conn)

    def test_database_refuses_duplicate_and_zero_padded(self, test_db, db_conn, dept_id):
        _add(db_conn, 'A', dept_id, '759')
        for plu in ('759', '0759', ' 759 '):
            with pytest.raises(sqlite3.IntegrityError):
                _add(db_conn, 'B', dept_id, plu)

    def test_blank_and_zero_may_repeat(self, test_db, db_conn, dept_id):
        for i, plu in enumerate((None, None, '', '', '0', '0')):
            _add(db_conn, f'B{i}', dept_id, plu)

    def test_create_and_update_name_the_owner(self, test_db, db_conn, dept_id):
        _add(db_conn, 'Old loaf', dept_id, '12', active=0)
        with pytest.raises(ValueError, match=r"Old loaf \(inactive\)"):
            product_model.create('NEW', 'New', dept_id, plu='012')
        product_model.create('NEW', 'New', dept_id, plu='13')
        with pytest.raises(ValueError, match="Old loaf"):
            plu_model.set_plu('NEW', '12')

    def test_migration_keeps_mapped_product(self, test_db, db_conn, dept_id):
        db_conn.execute("DROP INDEX idx_products_plu_unique")
        _add(db_conn, 'MAPPED', dept_id, '5', active=0)
        _add(db_conn, 'OTHER', dept_id, '5')
        db_conn.execute("INSERT INTO plu_barcode_map (plu, barcode) VALUES (5, 'MAPPED')")
        db_conn.commit()
        migrate_v95(db_conn)
        got = dict(db_conn.execute("SELECT barcode, plu FROM products").fetchall())
        assert got == {'MAPPED': '5', 'OTHER': None}


class TestSavingAPluUpdatesTheSalesMap:
    def _map(self, db_conn):
        return dict(db_conn.execute("SELECT plu, barcode FROM plu_barcode_map").fetchall())

    def test_new_product_is_mapped(self, test_db, db_conn, dept_id):
        product_model.create('NEW', 'New', dept_id, plu='21')
        assert self._map(db_conn) == {21: 'NEW'}

    def test_change_moves_the_mapping_and_keeps_hand_matches(self, test_db, db_conn, dept_id):
        product_model.create('A', 'A', dept_id, plu='21')
        db_conn.execute("INSERT INTO plu_barcode_map (plu, barcode) VALUES (900, 'A')")
        db_conn.commit()
        plu_model.set_plu('A', '22')
        assert self._map(db_conn) == {22: 'A', 900: 'A'}
        plu_model.set_plu('A', '')
        assert self._map(db_conn) == {900: 'A'}

    def test_taking_over_a_stale_mapping(self, test_db, db_conn, dept_id):
        product_model.create('A', 'A', dept_id)
        db_conn.execute("INSERT INTO plu_barcode_map (plu, barcode) VALUES (30, 'GONE')")
        db_conn.commit()
        plu_model.set_plu('A', '30')
        assert self._map(db_conn) == {30: 'A'}

    def test_product_page_save_moves_the_mapping(self, test_db, db_conn, dept_id):
        product_model.create('A', 'A', dept_id, plu='21')
        product_model.update(
            barcode='A', description='A', brand='', plu='23', supplier_sku='', pack_qty=1,
            pack_unit='ea', group_id=None, department_id=dept_id, supplier_id=None,
            unit='ea', sell_price=0, cost_price=0, tax_rate=0, reorder_point=0)
        assert self._map(db_conn) == {23: 'A'}
