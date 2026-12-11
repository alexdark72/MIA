from plugins import mia_shortcuts as m


class _UI:
    def __init__(self):
        self.calls = []

    def request_desktop_shortcut(self):
        self.calls.append("shortcut")

    def request_remote_qr(self):
        self.calls.append("qr")


def test_actions_ask_the_window():
    ui = _UI()
    assert "shortcut" in m.run({"action": "desktop_shortcut"}, ui).lower()
    assert "qr" in m.run({"action": "remote_qr"}, ui).lower()
    assert ui.calls == ["shortcut", "qr"]


def test_unknown_action_and_no_window_never_raise():
    ui = _UI()
    m.run({"action": "x"}, ui)
    assert ui.calls == []
    assert "not available" in m.run({"action": "remote_qr"}, None)


def test_icon_is_bundled():
    from pathlib import Path

    assert (Path(__file__).resolve().parents[1] / "config" / "mia.ico").is_file()
