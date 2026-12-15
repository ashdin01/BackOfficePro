"""The background thread that emails a purchase order."""
import controllers.purchase_order_controller as po_ctrl
from views.purchase_orders.po_email_worker import _PoEmailWorker


def _run(worker):
    seen = {"ok": [], "bad": []}
    worker.success.connect(seen["ok"].append)
    worker.failure.connect(seen["bad"].append)
    worker.run()                       # run inline rather than on a thread
    return seen


def test_success_reports_the_pdf_path(test_db, monkeypatch):
    monkeypatch.setattr(po_ctrl, "send_po_email", lambda po_id, address: f"/tmp/{po_id}-{address}.pdf")
    assert _run(_PoEmailWorker(7, "a@b.example")) == {"ok": ["/tmp/7-a@b.example.pdf"], "bad": []}


def test_failure_reports_the_reason_and_changes_nothing(test_db, monkeypatch):
    def boom(po_id, address):
        raise RuntimeError("Graph refused the message")
    monkeypatch.setattr(po_ctrl, "send_po_email", boom)
    assert _run(_PoEmailWorker(7, "a@b.example")) == {"ok": [], "bad": ["Graph refused the message"]}
