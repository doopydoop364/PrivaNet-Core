"""Offline checks of the public reporting contract, including hostile upstream data."""
import json
import runpy
import unittest
from pathlib import Path
from unittest.mock import patch

module = runpy.run_path(str(Path(__file__).parents[1] / "deploy/bin/privanet-roundup-api"))


class SummaryTests(unittest.TestCase):
    def test_bounded_allowlisted_summary(self):
        row = {"domain": "news.example.com", "pending": 12, "failures": 3,
               "state": "cooldown", "headers": {"Authorization": "secret-token"},
               "url": "http://private.internal/?token=secret-token", "recent_success_rate": float("nan")}
        dashboard = {"status": {"documents": {"documents": 20, "indexed": 18, "duplicates": 2},
                     "frontier": {"PENDING": 12000, "domains": [row] * 250,
                                  "top_failures": [row] * 250, "top_low_yield": [row] * 250,
                                  "concentration": {"pending": {"top1": float("inf"), "topDomain": "private.internal"}},
                                  "recent_errors": {"window_ms": 3600000, "errors": 12, "message": "secret-token"}}},
                     "meta": {"lastError": "Authorization secret-token http://private.internal"}}
        calls = []
        def get(path):
            calls.append(path)
            return dashboard
        with patch.dict(module["build_summary"].__globals__, {"get_json": get}):
            summary = module["build_summary"]()
        self.assertEqual(calls, ["/api/dashboard"])
        self.assertEqual(summary["pending"], 12000)
        self.assertEqual(summary["duplicate_ratio"], 0.1)
        for key in ("top_pending", "top_failures", "top_low_yield"):
            self.assertEqual(len(summary[key]), 20)
        encoded = json.dumps(summary, allow_nan=False)
        self.assertLess(len(encoded), 40000)
        for secret in ("secret-token", "private.internal", "Authorization", "headers", "recent_documents"):
            self.assertNotIn(secret, encoded)
        self.assertEqual(summary["health"]["dashboard"], "degraded")

    def test_old_dashboard_has_explicit_unavailable_metrics(self):
        with patch.dict(module["build_summary"].__globals__, {"get_json": lambda _: {"status": {"frontier": {"PENDING": 7}}}}):
            summary = module["build_summary"]()
        self.assertEqual(summary["pending"], 7)
        self.assertFalse(summary["domain_metrics_available"])
        self.assertEqual(summary["top_low_yield"], [])
        self.assertIsNone(summary["recent_errors"])

    def test_private_addresses_and_invalid_domains_rejected(self):
        for host in ("127.0.0.1", "10.0.0.1", "0x7f.1", "0x7f.0x0.0x0.0x1", "a..example.com", "::1", "localhost", "a.local", "a.internal", "a.lan", "user:password@example.com", "example.com/?token=secret", "a" * 254):
            self.assertIsNone(module["public_domain"](host), host)
        self.assertEqual(module["public_domain"]("WWW.EXAMPLE.COM"), "www.example.com")

    def test_summary_route_and_safe_failure_without_a_socket(self):
        handler = object.__new__(module["Handler"])
        responses = []
        handler.send_json = lambda payload, status=200: responses.append((status, payload))
        globals_ = module["Handler"].do_GET.__globals__
        for path in ("/crawling/api/summary", "/api/summary", "/summary"):
            handler.path = path
            with patch.dict(globals_, {"build_summary": lambda: {"schema_version": 1}}):
                handler.do_GET()
            self.assertEqual(responses[-1], (200, {"schema_version": 1}))
        def broken():
            raise RuntimeError("http://private.internal Authorization: secret-token")
        with patch.dict(globals_, {"build_summary": broken}):
            handler.do_GET()
        self.assertEqual(responses[-1][0], 503)
        self.assertNotIn("secret-token", json.dumps(responses[-1]))
        self.assertEqual(responses[-1][1]["error"], "UPSTREAM_UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
