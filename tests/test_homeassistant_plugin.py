import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from plugins import homeassistant_control as ha

TOKEN = "secret-token-123"
STATES = [
    {"entity_id": "light.salotto", "state": "off", "attributes": {"friendly_name": "Luce Salòtto"}},
    {"entity_id": "light.cucina", "state": "on", "attributes": {"friendly_name": "Luce Cucina", "brightness": 128}},
    {"entity_id": "light.camera_1", "state": "off", "attributes": {"friendly_name": "Luce Camera Marco"}},
    {"entity_id": "light.camera_2", "state": "off", "attributes": {"friendly_name": "Luce Camera Anna"}},
    {"entity_id": "lock.porta", "state": "locked", "attributes": {"friendly_name": "Porta d'ingresso"}},
    {"entity_id": "cover.garage", "state": "closed", "attributes": {"friendly_name": "Garage", "device_class": "garage"}},
    {"entity_id": "cover.tapparella", "state": "open", "attributes": {"friendly_name": "Tapparella", "device_class": "shutter"}},
    {"entity_id": "climate.soggiorno", "state": "heat", "attributes": {"friendly_name": "Termostato", "temperature": 20}},
    {"entity_id": "sensor.temp", "state": "21.5", "attributes": {"friendly_name": "Temperatura soggiorno", "unit_of_measurement": "°C"}},
    {"entity_id": "scene.cinema", "state": "scening", "attributes": {"friendly_name": "Cinema"}},
]


class _H(BaseHTTPRequestHandler):
    calls = []

    def log_message(self, *a):
        pass

    def _auth(self):
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            self.send_response(401)
            self.end_headers()
            return False
        return True

    def _json(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if not self._auth():
            return
        if self.path == "/api/config":
            self._json({"location_name": "Casa", "version": "2026.11.0"})
        elif self.path == "/api/states":
            self._json(STATES)
        else:
            self.send_error(404)

    def do_POST(self):
        if not self._auth():
            return
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        type(self).calls.append((self.path, body))
        self._json([])


class HATests(unittest.TestCase):
    def setUp(self):
        _H.calls = []
        self.srv = HTTPServer(("127.0.0.1", 0), _H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.cfg = {"base_url": f"127.0.0.1:{self.srv.server_port}", "token": TOKEN,
                    "verify_tls": True, "confirm_sensitive": True}
        self.saved = {}
        self.patches = [
            mock.patch.object(ha, "get_plugin_config", lambda ns: dict(self.cfg)),
            mock.patch.object(ha, "save_plugin_config", lambda ns, v: self.saved.update(v)),
            mock.patch.object(ha, "_protect", lambda t: t),
            mock.patch.object(ha, "_reveal", lambda t: t),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.srv.shutdown()

    def run_(self, **params):
        return ha.run(params)

    # -- connection
    def test_connect_ok(self):
        ok, msg = ha._test_connection(dict(self.cfg))
        self.assertTrue(ok)
        self.assertIn("Casa", msg)
        self.assertIn("10 entities", msg)

    def test_connect_bad_token(self):
        ok, msg = ha._test_connection({**self.cfg, "token": "wrong"})
        self.assertFalse(ok)
        self.assertIn("rejected the access token", msg)

    def test_connect_unreachable(self):
        ok, msg = ha._test_connection({**self.cfg, "base_url": "127.0.0.1:9"})
        self.assertFalse(ok)
        self.assertIn("can't reach", msg)

    def test_not_configured(self):
        self.cfg.update(base_url="", token="")
        self.assertIn("isn't set up yet", self.run_(action="turn_on", target="x"))

    def test_url_normalisation(self):
        self.assertEqual(ha.normalize_url("homeassistant.local:8123/"), "http://homeassistant.local:8123")
        self.assertEqual(ha.normalize_url("https://ha.example.com/api"), "https://ha.example.com")
        self.assertEqual(ha.normalize_url("  "), "")

    # -- control
    def test_turn_on_by_spoken_name_without_accent(self):
        r = self.run_(action="turn_on", target="luce salotto")
        self.assertIn("is on", r)
        self.assertEqual(_H.calls, [("/api/services/light/turn_on", {"entity_id": "light.salotto"})])

    def test_ambiguous_name_asks_which(self):
        r = self.run_(action="turn_on", target="luce camera")
        self.assertIn("More than one", r)
        self.assertIn("Marco", r)
        self.assertEqual(_H.calls, [])

    def test_unknown_device(self):
        self.assertIn("couldn't find", self.run_(action="turn_on", target="forno"))

    def test_brightness(self):
        self.run_(action="brightness", target="luce cucina", value="40")
        self.assertEqual(_H.calls[0][1]["brightness_pct"], 40)

    def test_brightness_only_considers_lights(self):
        # a sensor is never offered as a brightness target
        r = self.run_(action="brightness", target="Temperatura soggiorno", value="5")
        self.assertIn("couldn't find", r)
        self.assertEqual(_H.calls, [])

    def test_cover_close_and_open_normal(self):
        self.run_(action="open", target="tapparella")
        self.assertEqual(_H.calls[0][0], "/api/services/cover/open_cover")

    def test_set_temperature_accepts_comma(self):
        self.run_(action="set_temperature", target="termostato", value="21,5")
        self.assertEqual(_H.calls[0][1]["temperature"], 21.5)

    def test_scene(self):
        self.run_(action="scene", target="cinema")
        self.assertEqual(_H.calls[0][0], "/api/services/scene/turn_on")

    def test_state_and_sensor(self):
        self.assertIn("21.5 °C", self.run_(action="state", target="temperatura soggiorno"))
        self.assertIn("50% brightness", self.run_(action="state", target="luce cucina"))

    def test_list_by_domain(self):
        r = self.run_(action="list", target="light")
        self.assertIn("Luce Cucina", r)
        self.assertNotIn("Garage", r)

    # -- sensitive actions
    def test_unlock_waits_for_confirmation(self):
        captured = {}

        def fake_request(key, title, detail, run, on_cancel=None):
            captured["run"] = run
            return "ask the user to confirm"

        with mock.patch("core.confirm.request", fake_request):
            r = self.run_(action="unlock", target="porta")
        self.assertEqual(r, "ask the user to confirm")
        self.assertEqual(_H.calls, [], "nothing may happen before the user confirms")
        self.assertIn("unlocked", captured["run"]())
        self.assertEqual(_H.calls[0][0], "/api/services/lock/unlock")

    def test_garage_open_is_sensitive_but_close_is_not(self):
        with mock.patch("core.confirm.request", lambda **k: "confirm?"):
            self.assertEqual(self.run_(action="open", target="garage"), "confirm?")
        self.assertEqual(_H.calls, [])
        self.run_(action="close", target="garage")
        self.assertEqual(_H.calls[0][0], "/api/services/cover/close_cover")

    def test_no_interface_refuses_sensitive_action(self):
        r = self.run_(action="unlock", target="porta")
        self.assertIn("have not done it", r)
        self.assertEqual(_H.calls, [])

    def test_confirmation_can_be_switched_off(self):
        self.cfg["confirm_sensitive"] = False
        self.run_(action="unlock", target="porta")
        self.assertEqual(_H.calls[0][0], "/api/services/lock/unlock")

    # -- token handling
    def test_token_is_protected_on_first_use(self):
        with mock.patch.object(ha, "_protect", lambda t: "aead1:" + t[::-1]):
            self.run_(action="state", target="luce cucina")
        self.assertEqual(self.saved["token"], "aead1:" + TOKEN[::-1])

    def test_token_never_appears_in_results(self):
        for params in ({"action": "list"}, {"action": "turn_on", "target": "forno"}):
            self.assertNotIn(TOKEN, ha.run(params))

    def test_unreadable_saved_token_asks_to_reenter(self):
        self.cfg["token"] = "aead1:garbage"
        with mock.patch.object(ha, "_reveal", lambda t: ""):
            self.assertIn("enter it again", self.run_(action="list"))


if __name__ == "__main__":
    unittest.main()
