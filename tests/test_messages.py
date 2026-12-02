"""The mapping of a vendor reading to a core.printers 1.0 message: stable ids, the measurement's own time, unknown
values left out (never 0), and what the contract cannot take refused before anything is spooled."""

import copy
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "mock"))

import schema  # noqa: E402
from example_push.messages import UnusableReading, message  # noqa: E402

with open(os.path.join(os.path.dirname(HERE), "mock", "data", "vendor.json")) as handle:
    DATA = json.load(handle)
PRINTERS = schema.load("core.printers-1.0.schema.json")


def reading(device="mfp-1", **changes):
    out = copy.deepcopy(DATA["counters"][device])
    out["device"] = device
    out.update(changes)
    return out


class MessageTest(unittest.TestCase):
    def test_a_full_reading(self):
        msg = message(reading(), "Example 4000")
        self.assertEqual("mfp-1@20261130T064500Z", msg["id"])
        self.assertEqual("2026-11-30T07:45:00+01:00", msg["occurred_at"])
        self.assertEqual({"device": "mfp-1", "model": "Example 4000", "snapshot": "full", "unit": "pages"},
                         {k: v for k, v in msg["data"].items() if k != "users"})
        self.assertEqual({"id": "1001", "email": "teacher.one@example.org", "print": {"bw": 1520, "color": 88},
                          "copy": {"bw": 310, "color": 0}, "scan": {"total": 42}}, msg["data"]["users"][0])
        self.assertEqual([], schema.errors(msg["data"], PRINTERS))

    def test_the_id_is_stable_for_the_same_measurement(self):
        self.assertEqual(message(reading())["id"], message(reading())["id"])
        self.assertEqual(message(reading())["id"],
                         message(reading(measured_at="2026-11-30T06:45:00Z"))["id"], "the same instant, another offset")
        self.assertNotEqual(message(reading())["id"], message(reading(measured_at="2026-11-30T07:50:00+01:00"))["id"])

    def test_a_partial_reading_without_copy_and_scan(self):
        msg = message(reading("mfp-2"))
        self.assertEqual("partial", msg["data"]["snapshot"])
        self.assertNotIn("model", msg["data"])
        for user in msg["data"]["users"]:
            self.assertNotIn("copy", user, "an unknown value is left out, never 0")
            self.assertNotIn("scan", user)
        self.assertEqual([], schema.errors(msg["data"], PRINTERS))

    def test_a_null_counter_is_left_out(self):
        msg = message(reading("lab-printer"))
        self.assertNotIn("scan", msg["data"]["users"][0])

    def test_unusable_readings(self):
        cases = {
            "no offset": reading(measured_at="2026-11-30T07:45:00"),
            "not a time": reading(measured_at="yesterday"),
            "bad device": dict(reading(), device="mfp 1"),
            "negative": reading(accounts=[{"account": "1001", "printed": {"mono": -1, "colour": 0}}]),
            "too large": reading(accounts=[{"account": "1001", "printed": {"mono": 2 ** 31, "colour": 0}}]),
            "bool counter": reading(accounts=[{"account": "1001", "printed": {"mono": True, "colour": 0}}]),
            "half printed": reading(accounts=[{"account": "1001", "printed": {"mono": 1}}]),
            "control char": reading(accounts=[{"account": "a\tb", "printed": {"mono": 1, "colour": 0}}]),
            "twice": reading(accounts=[{"account": "1001", "printed": {"mono": 1, "colour": 0}},
                                       {"account": "1001", "printed": {"mono": 2, "colour": 0}}]),
            "too many": reading(accounts=[{"account": str(i), "printed": {"mono": 1, "colour": 0}} for i in range(1001)]),
        }
        for what, item in cases.items():
            with self.subTest(what):
                with self.assertRaises(UnusableReading):
                    message(item)

    def test_an_account_id_is_trimmed_but_kept_otherwise(self):
        msg = message(reading(accounts=[{"account": " office 2 ", "printed": {"mono": 1, "colour": 0}}]))
        self.assertEqual("office 2", msg["data"]["users"][0]["id"])


if __name__ == "__main__":
    unittest.main()
