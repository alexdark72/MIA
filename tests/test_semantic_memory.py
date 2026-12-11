import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from memory import semantic

CONCEPTS = [
    ("assicurazione", "polizza", "insurance", "rc auto"),
    ("gatto", "cane", "animale", "pet"),
    ("pizza", "cibo", "mangiare", "ristorante"),
]


def fake_vector(text: str) -> list[float]:
    t = text.lower()
    v = [float(sum(t.count(w) for w in group)) for group in CONCEPTS]
    return [x + 0.001 for x in v] + [0.05]


class _Handler(BaseHTTPRequestHandler):
    calls = 0
    models = ["llama-3-8b", "text-embedding-nomic-embed-text-v1.5"]

    def log_message(self, *a):
        pass

    def _send(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.endswith("/models"):
            self._send({"data": [{"id": m} for m in type(self).models]})
        else:
            self.send_error(404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(n))
        type(self).calls += 1
        inputs = req["input"]
        self._send({"data": [{"index": i, "embedding": fake_vector(t)} for i, t in enumerate(inputs)]})


class SemanticMemoryTests(unittest.TestCase):
    def setUp(self):
        _Handler.calls = 0
        _Handler.models = ["llama-3-8b", "text-embedding-nomic-embed-text-v1.5"]
        self.srv = HTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        cfg = {"embeddings_base_url": f"http://127.0.0.1:{self.srv.server_port}/v1"}
        self.patches = [
            mock.patch.object(semantic, "_cfg", lambda k, d: cfg.get(k, d)),
            mock.patch.object(semantic, "db_path", lambda: Path(self.tmp.name) / "s.db"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.srv.shutdown()
        self.tmp.cleanup()

    def test_detects_embedding_model_and_reports_ready(self):
        st = semantic.status()
        self.assertTrue(st["ready"])
        self.assertIn("embed", st["model"])

    def test_meaning_match_without_shared_words(self):
        n = semantic.upsert_many([
            ("notes", "polizza_auto", "420 euro l'anno"),
            ("notes", "gatto_nome", "si chiama Micio"),
            ("preferences", "cibo", "pizza margherita"),
        ])
        self.assertEqual(n, 3)
        hits = semantic.search("quanto costa l'assicurazione?")
        self.assertIsNotNone(hits)
        self.assertEqual(hits[0]["key"], "polizza_auto")

    def test_unchanged_fact_is_not_reembedded(self):
        semantic.upsert_many([("notes", "polizza_auto", "420 euro")])
        calls = _Handler.calls
        self.assertEqual(semantic.upsert_many([("notes", "polizza_auto", "420 euro")]), 0)
        self.assertEqual(_Handler.calls, calls)
        self.assertEqual(semantic.upsert_many([("notes", "polizza_auto", "450 euro")]), 1)

    def test_delete_removes_fact(self):
        semantic.upsert_many([("notes", "polizza_auto", "420 euro")])
        semantic.delete("notes", "polizza_auto")
        self.assertEqual(semantic.count(), 0)

    def test_no_embedding_model_means_none_not_error(self):
        _Handler.models = ["llama-3-8b"]
        self.assertIsNone(semantic.search("assicurazione"))
        self.assertEqual(semantic.upsert_many([("notes", "k", "v")]), 0)
        self.assertFalse(semantic.status()["ready"])

    def test_server_down_means_none_not_error(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.assertIsNone(semantic.search("assicurazione"))

    def test_low_similarity_is_filtered(self):
        semantic.upsert_many([("notes", "gatto_nome", "si chiama Micio")])
        self.assertEqual(semantic.search("assicurazione", min_score=0.5), [])

    def test_disabled_returns_none(self):
        with mock.patch.object(semantic, "enabled", lambda: False):
            self.assertIsNone(semantic.search("x"))
            self.assertEqual(semantic.upsert_many([("notes", "k", "v")]), 0)


class MemoryManagerFallbackTests(unittest.TestCase):
    def test_semantic_hits_none_when_unavailable(self):
        from memory import memory_manager as mm

        with mock.patch("memory.semantic.search", return_value=None), \
                mock.patch("memory.semantic.sync", return_value=0):
            self.assertIsNone(mm._semantic_hits({"notes": {}}, "ciao", 5))

    def test_semantic_hits_maps_results(self):
        from memory import memory_manager as mm

        hit = [{"cat": "notes", "key": "polizza_auto", "text": "polizza auto: 420", "score": 0.9}]
        with mock.patch("memory.semantic.search", return_value=hit), \
                mock.patch("memory.semantic.sync", return_value=0):
            self.assertEqual(mm._semantic_hits({}, "assicurazione", 5),
                             [("notes", "polizza_auto", "polizza auto: 420")])


if __name__ == "__main__":
    unittest.main()
