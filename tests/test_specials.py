from datetime import date, timedelta

import pytest

import controllers.bundle_controller as bundle_ctrl
import controllers.product_controller as product_ctrl
import controllers.special_controller as special_ctrl
import controllers.tasks_controller as tasks_ctrl

TODAY = date.today()
DAY = timedelta(days=1)


def _make(barcode, start=TODAY, end=TODAY + DAY, price=3.0, special_id=None, active=True):
    return special_ctrl.save(special_id, "Cider week", start, end, active, {barcode: price})


def _phases():
    return [phase for phase, _ in special_ctrl.get_reminders(TODAY)]


class TestSaving:
    def test_saves_without_changing_the_normal_price(self, db_conn, product_barcode):
        special_id = _make(product_barcode)
        item, = special_ctrl.get_items(special_id)
        assert (item["special_price"], item["sell_price"]) == (3.0, 3.50)

    @pytest.mark.parametrize("kwargs", [
        {"end": TODAY - DAY}, {"price": 0}])
    def test_rejects_bad_input(self, product_barcode, kwargs):
        with pytest.raises(ValueError):
            _make(product_barcode, **kwargs)

    def test_overlapping_dates_are_refused(self, product_barcode):
        _make(product_barcode)
        with pytest.raises(ValueError, match="overlap"):
            _make(product_barcode, start=TODAY + DAY, end=TODAY + 5 * DAY)
        _make(product_barcode, start=TODAY + 2 * DAY, end=TODAY + 3 * DAY)

    def test_cancelled_special_does_not_clash(self, product_barcode):
        _make(product_barcode, active=False)
        _make(product_barcode)

    def test_status(self, product_barcode):
        special = special_ctrl.get_by_id(_make(product_barcode))
        assert special_ctrl.status_of(special, TODAY - DAY) == "Scheduled"
        assert special_ctrl.status_of(special, TODAY + DAY) == "Running"
        assert special_ctrl.status_of(special, TODAY + 2 * DAY) == "Ended"

    def test_percent_and_margin(self):
        assert special_ctrl.percent_off(3.50, 20) == 2.80
        assert special_ctrl.margin_pct(4.40, 2.00, 10) == pytest.approx(50)
        assert special_ctrl.margin_pct(4.40, 0, 10) is None


class TestReminders:
    def test_start_until_ticked_off(self, product_barcode):
        special_id = _make(product_barcode, start=TODAY + DAY, end=TODAY + 3 * DAY)
        assert _phases() == ["start"]
        special_ctrl.mark_done(special_id, "start")
        assert _phases() == []

    def test_price_change_asks_again(self, product_barcode):
        special_id = _make(product_barcode)
        special_ctrl.mark_done(special_id, "start")
        _make(product_barcode, price=2.5, special_id=special_id)
        assert _phases() == ["start"]

    def test_end_after_last_day(self, product_barcode):
        _make(product_barcode, start=TODAY - 3 * DAY, end=TODAY - DAY)
        assert _phases() == ["end"]

    def test_cancelling_a_started_special_asks_to_change_back(self, product_barcode):
        special_id = _make(product_barcode)
        special_ctrl.mark_done(special_id, "start")
        _make(product_barcode, special_id=special_id, active=False)
        assert _phases() == ["end"]

    def test_appears_in_home_tasks(self, product_barcode):
        _make(product_barcode)
        assert "special_start" in [t["kind"] for t in tasks_ctrl.get_upcoming_tasks()]


class TestPdfs:
    def test_sheets_and_tickets(self, tmp_path, product_barcode):
        special_id = _make(product_barcode)
        for path in (special_ctrl.write_sheet_pdf(special_id, "start", out_dir=str(tmp_path)),
                     special_ctrl.write_sheet_pdf(special_id, "end", out_dir=str(tmp_path)),
                     special_ctrl.write_tickets_pdf(special_id, out_dir=str(tmp_path))):
            with open(path, "rb") as f:
                assert f.read(4) == b"%PDF"


class TestDatedBundles:
    def test_only_current_bundles_are_on_offer(self, test_db):
        iso = lambda d: d.isoformat()
        bundle_ctrl.create("Always", "", 3, 10)
        bundle_ctrl.create("Now", "", 3, 10, start_date=iso(TODAY), end_date=iso(TODAY))
        bundle_ctrl.create("Over", "", 3, 10, start_date=iso(TODAY - 2 * DAY), end_date=iso(TODAY - DAY))
        bundle_ctrl.create("Later", "", 3, 10, start_date=iso(TODAY + DAY), end_date=iso(TODAY + DAY))
        assert [b["name"] for b in bundle_ctrl.get_all(active_only=True)] == ["Always", "Now"]
        assert len(bundle_ctrl.get_all()) == 4


class TestRename:
    def test_specials_and_bundles_follow_a_barcode_change(self, product_barcode):
        special_id = _make(product_barcode)
        bundle_id = bundle_ctrl.create("Any 3", "", 3, 10)
        bundle_ctrl.add_eligible(bundle_id, product_barcode, "Test Product")
        product_ctrl.rename_barcode(product_barcode, "9300000000999")
        assert special_ctrl.get_items(special_id)[0]["barcode"] == "9300000000999"
        assert bundle_ctrl.get_eligible(bundle_id)[0]["barcode"] == "9300000000999"


class TestScreens:
    def test_add_a_special_through_the_editor(self, qtbot, product_barcode):
        from views.specials.special_edit import SpecialEdit
        from views.specials.special_list import SpecialList
        edit = SpecialEdit()
        qtbot.addWidget(edit)
        edit.name.setText("Week one")
        edit.percent.setValue(20)
        edit.add_products([product_barcode, product_barcode])
        assert edit.table.rowCount() == 1
        assert edit._save()
        listing = SpecialList()
        qtbot.addWidget(listing)
        assert listing.table.item(0, 0).text() == "Week one"

    def test_picker_returns_ticked_products(self, qtbot, product_barcode):
        from views.widgets.product_picker import ProductMultiPicker
        picker = ProductMultiPicker()
        qtbot.addWidget(picker)
        picker._tick_shown()
        picker._done()
        assert picker.barcodes == [product_barcode]


class TestForTills:
    def test_running_and_upcoming_only(self, product_barcode, gst_free_barcode):
        _make(product_barcode, start=TODAY - 3 * DAY, end=TODAY - DAY)
        _make(product_barcode, start=TODAY + 5 * DAY, end=TODAY + 6 * DAY)
        _make(gst_free_barcode, active=False)
        sent, = special_ctrl.get_for_pos()
        assert sent["start_date"] == (TODAY + 5 * DAY).isoformat()
        assert sent["items"] == [{"barcode": product_barcode, "price": 3.0}]

    def test_upcoming_bundles_only_when_asked(self, test_db):
        later = (TODAY + DAY).isoformat()
        bundle_ctrl.create("Later", "", 3, 10, start_date=later, end_date=later)
        assert bundle_ctrl.get_all(active_only=True) == []
        assert len(bundle_ctrl.get_all(active_only=True, include_upcoming=True)) == 1
