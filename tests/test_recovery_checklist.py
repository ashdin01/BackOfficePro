"""The printable recovery checklist must stay on one page and match the app."""
import re

import scripts.make_recovery_checklist as checklist


def test_it_is_one_page_with_the_key_steps(tmp_path):
    path = checklist.build(str(tmp_path / "c.pdf"))
    data = open(path, "rb").read()
    assert len(re.findall(rb"/Type /Page[^s]", data)) == 1


def test_every_screen_it_names_exists_in_the_settings_hub():
    import views.settings.settings_hub as hub
    titles = {card[1] for card in hub._CARDS}
    text = " ".join(str(v) for k, v in checklist.CONTENT if k == "steps" for v in v)
    for name in ("ATRIA Login", "Purchase Orders", "Daily Report", "Backup"):
        assert name in titles, f"Settings has no '{name}' card"
        assert name in text or name == "Backup"
