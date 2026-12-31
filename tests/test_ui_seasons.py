"""The season editor: add a supplier's products, set levels, save, reopen."""
from views.seasons.season_edit import SeasonEdit
from views.seasons.season_list import SeasonList
import controllers.season_controller as season_ctrl
from tests.test_seasons import shop  # noqa: F401  (fixture)


def test_build_and_reopen_a_season(shop, qtbot):  # noqa: F811
    editor = SeasonEdit()
    qtbot.addWidget(editor)
    editor.name.setText("Puddings")
    editor.supplier.setCurrentIndex(editor.supplier.findData(shop))
    editor._add_supplier()
    editor._add_supplier()                      # no duplicates
    assert editor.table.rowCount() == 2
    editor._apply_extra()
    editor._save()
    [season] = season_ctrl.get_all()
    assert (season["item_count"], season["start_md"], season["end_md"]) == (2, "11-01", "12-24")
    assert [(i["min_qty"], i["max_qty"]) for i in season_ctrl.get_items(season["id"])] == [(4, 4)] * 2

    again = SeasonEdit(season["id"])
    qtbot.addWidget(again)
    again.table.selectRow(0)
    again._remove()
    again._save()
    listing = SeasonList()
    qtbot.addWidget(listing)
    assert listing.table.item(0, 3).text() == "1"


def test_order_screen_shows_the_seasonal_minimum(shop, qtbot):  # noqa: F811
    import controllers.purchase_order_controller as po_ctrl
    from views.purchase_orders.po_detail import PODetail
    season_ctrl.save(None, "All year", start_md="01-01", end_md="12-31", active=True,
                     levels=[("111", 10, 12)])
    po_id = po_ctrl.create_po(shop)
    po_ctrl.add_po_line(po_id, "111", "Pudding 111", 1, unit_cost=1, pack_qty=1)
    view = PODetail(po_id=po_id)
    qtbot.addWidget(view)
    assert view.table.item(0, 5).text() == "10"
