"""The commands and their exit codes: settings errors (2), the lock (3), the vendor's failures (alert, the other
devices still sent), --dry-run and --check (nothing written or sent), --status, the journal priorities, and no
secret in any output."""

import json
import os
import unittest

from helpers import TOKEN, VENDOR_KEY, AdapterTest
from example_push import NAME, VERSION
from example_push.store import Store


class CliTest(AdapterTest):
    def test_version(self):
        self.assertEqual((0, "%s %s\n" % (NAME, VERSION), ""), self.run_cli("--version"))

    def test_usage(self):
        self.assertEqual(2, self.run_cli("--nope")[0])
        self.assertEqual(2, self.run_cli("--flush", "--check")[0])

    def test_settings_errors(self):
        cases = {
            "EXAMPLE_URL": ("ftp://192.0.2.1", "EXAMPLE_URL"),
            "EXAMPLE_API_KEY": (None, "EXAMPLE_API_KEY"),
            "EXAMPLE_DEVICES": ("mfp 1,bad/one", "EXAMPLE_DEVICES"),
            "EXAMPLE_BATCH": ("0", "EXAMPLE_BATCH"),
            "EXAMPLE_CA_FILE": ("/nonexistent/ca.pem", "EXAMPLE_CA_FILE"),
            "SOS_URL": ("https://192.0.2.1/api", "only the scheme, host and port"),
            "SOS_INSTANCE": ("Dev", "SOS_INSTANCE"),
            "SOS_TOKEN": (None, "SOS_TOKEN"),
            "EXAMPLE_STATE_DIR": (None, "no state directory"),
        }
        for key, (value, text) in cases.items():
            with self.subTest(key):
                saved = os.environ.get(key)
                self.env(**{key: value})
                code, _, err = self.run_cli()
                self.env(**{key: saved})
                self.assertEqual(2, code)
                self.assertIn(text, err)
                self.assertEqual([], self.sos.requests)

    def test_plain_http_is_refused_outside_the_tests(self):
        from example_push import config
        config.ALLOW_HTTP = False
        code, _, err = self.run_cli()
        self.assertEqual(2, code)
        self.assertIn("SOS_URL must be an https:// address", err)

    def test_the_state_directory_of_the_unit(self):
        self.env(EXAMPLE_STATE_DIR=None, STATE_DIRECTORY=self.state + ":/elsewhere")
        self.assertEqual(0, self.run_cli()[0])
        self.assertTrue(os.path.isfile(os.path.join(self.state, "status.json")))

    def test_one_run_at_a_time(self):
        store = Store(self.state)
        self.assertTrue(store.acquire())
        try:
            code, _, err = self.run_cli()
        finally:
            store.release()
        self.assertEqual(3, code)
        self.assertIn("another run holds the lock", err)
        self.assertEqual([], self.sos.requests)

    def test_a_device_that_fails_does_not_stop_the_others(self):
        self.vendor.fail_device = "mfp-2"
        code, out, err = self.run_cli()
        self.assertEqual(1, code)
        self.assertIn("ALERT: print server: /api/v1/devices/mfp-2/counters: HTTP 500", err)
        self.assertIn("read 2, spooled 2, accepted 2", out)

    def test_the_vendor_unreachable_or_wrong(self):
        for fault, text in (("down", "HTTP 500"), ("garbage", "not JSON"), ("wrong", "not the documented answer"),
                            ("redirect", "HTTP 302")):
            with self.subTest(fault):
                self.vendor.fault = fault
                code, _, err = self.run_cli()
                self.assertEqual(1, code)
                self.assertIn(text, err)
                self.assertEqual([], self.sos.requests)
        self.vendor.fault = None
        self.env(EXAMPLE_API_KEY="wrong-key")
        code, _, err = self.run_cli()
        self.assertIn("HTTP 401", err)
        self.assertNotIn("wrong-key", err)

    def test_only_the_listed_devices(self):
        self.env(EXAMPLE_DEVICES="mfp-1, ghost")
        code, out, err = self.run_cli()
        self.assertEqual(1, code)
        self.assertIn("ghost: the print server does not know this device", err)
        self.assertEqual(["mfp-1"], [m["data"]["device"] for m in self.sos.messages()])

    def test_a_still_spooled_message_is_spooled_once(self):
        self.env(EXAMPLE_SEND_ATTEMPTS="1")
        self.sos.faults = ["500", "500"]
        self.run_cli()
        code, out, _ = self.run_cli()
        self.assertIn("spooled 0", out)
        self.assertEqual(3, len(self.spool()))

    def test_a_full_spool_keeps_what_it_has(self):
        self.env(EXAMPLE_SPOOL_MAX_ITEMS="2", EXAMPLE_SEND_ATTEMPTS="1")
        self.sos.faults = ["500"]
        code, _, err = self.run_cli()
        self.assertEqual(1, code)
        self.assertIn("the spool holds 2 messages", err)
        self.assertEqual(2, len(self.spool()))

    def test_dry_run_and_check_write_and_send_nothing(self):
        self.env(SOS_URL=None, SOS_TOKEN=None, SOS_INSTANCE=None)
        code, out, _ = self.run_cli("--dry-run")
        self.assertEqual(0, code)
        messages = [json.loads(line) for line in out.splitlines()]
        self.assertEqual(["lab-printer", "mfp-1", "mfp-2"], [m["data"]["device"] for m in messages])
        code, out, _ = self.run_cli("--check")
        self.assertEqual(0, code)
        self.assertIn("mfp-1: full, 4 account(s), measured 2026-11-30T07:45:00+01:00", out)
        self.assertFalse(os.path.exists(self.state))
        self.assertEqual([], self.sos.requests)

    def test_status(self):
        self.run_cli()
        code, out, _ = self.run_cli("--status")
        self.assertEqual(0, code)
        status = json.loads(out)
        self.assertEqual((VERSION, 3, 0, 0, []), (status["version"], status["sent"]["accepted"], status["spool"],
                                                  status["failed"], status["alerts"]))

    def test_journal_priorities(self):
        self.env(JOURNAL_STREAM="8:1234", EXAMPLE_SEND_ATTEMPTS="1")
        self.vendor.fail_device = "mfp-2"
        self.sos.faults = ["500"]
        code, out, err = self.run_cli()
        self.assertTrue(out.startswith("<6>read 2"), out)
        self.assertIn("<4>not sent now: School OS: HTTP 500", err)
        self.assertIn("<3>ALERT: print server:", err)

    def test_no_secret_in_any_output_or_state(self):
        self.vendor.fail_device = "mfp-2"
        outputs = [self.run_cli(*args) for args in ([], ["--status"], ["--check"], ["--dry-run"])]
        self.env(SOS_TOKEN="a-wrong-token")
        outputs.append(self.run_cli())
        text = "".join(o + e for _, o, e in outputs)
        for top, _, names in os.walk(self.state):
            for name in names:
                with open(os.path.join(top, name), errors="replace") as handle:
                    text += handle.read()
        for secret in (TOKEN, VENDOR_KEY, "a-wrong-token"):
            self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()
