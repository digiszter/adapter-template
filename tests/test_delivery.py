"""Delivery against the mock School OS: the acknowledgement rules (only accepted and duplicate free a message), the
retry with a doubling wait, Retry-After and the hold it leaves, and the refusals that stop sending and alert. The
spool is the proof: what is not acknowledged is still there."""

import os
import time
import unittest

from helpers import AdapterTest, read, read_json, write_json


class DeliveryTest(AdapterTest):
    def test_a_run_sends_every_device_and_empties_the_spool(self):
        code, out, err = self.run_cli()
        self.assertEqual((0, ""), (code, err))
        self.assertIn("read 3, spooled 3, accepted 3, duplicate 0, refused 0; spool 0, failed 0", out)
        self.assertEqual(["lab-printer", "mfp-1", "mfp-2"], sorted(m["data"]["device"] for m in self.sos.messages()))
        self.assertEqual([], self.spool())

    def test_an_unchanged_measurement_is_not_sent_again(self):
        self.run_cli()
        code, out, _ = self.run_cli()
        self.assertEqual(0, code)
        self.assertIn("read 3, spooled 0, accepted 0", out)
        self.assertEqual(1, len([r for r in self.sos.requests if r[0] == 200]), self.sos.requests)

    def test_a_resend_of_an_applied_message_is_a_duplicate_and_freed(self):
        self.run_cli()
        os.unlink(os.path.join(self.state, "state.json"))  # e.g. a crash after sending, before the state was saved
        code, out, _ = self.run_cli()
        self.assertEqual(0, code)
        self.assertIn("accepted 0, duplicate 3", out)
        self.assertEqual([], self.spool())

    def test_a_503_keeps_everything_and_honours_retry_after(self):
        self.sos.faults = ["503"]
        code, out, err = self.run_cli()
        self.assertEqual(0, code, "a host in maintenance is no alert")
        self.assertIn("HTTP 503", err)
        self.assertEqual(3, len(self.spool()))
        self.assertEqual([], self.waits, "300 s is longer than EXAMPLE_MAX_WAIT: not waited for in the run")
        hold = read_json(os.path.join(self.state, "hold.json"))
        self.assertAlmostEqual(time.time() + 300, hold["until"], delta=5)
        # the next run respects the hold and sends nothing
        code, _, err = self.run_cli("--flush")
        self.assertIn("asked to wait until", err)
        self.assertEqual(1, len(self.sos.requests))
        # after the hold
        hold["until"] = int(time.time()) - 1
        write_json(os.path.join(self.state, "hold.json"), hold)
        self.assertEqual(0, self.run_cli("--flush")[0])
        self.assertEqual([], self.spool())
        self.assertFalse(os.path.exists(os.path.join(self.state, "hold.json")))

    def test_a_429_is_retried_after_its_retry_after(self):
        self.sos.faults = ["429"]
        code, out, _ = self.run_cli()
        self.assertEqual(0, code)
        self.assertEqual([2], self.waits)
        self.assertIn("accepted 3", out)

    def test_transient_answers_are_retried_with_a_doubling_wait_then_kept(self):
        self.env(EXAMPLE_SEND_ATTEMPTS="4", EXAMPLE_FIRST_WAIT="3")
        self.sos.faults = ["500", "drop", "garbage", "500"]
        code, _, err = self.run_cli()
        self.assertEqual(0, code)
        self.assertEqual([3, 6, 12], self.waits)
        self.assertEqual(3, len(self.spool()))
        self.assertIn("kept for the next run", err)
        self.assertEqual(0, self.run_cli("--flush")[0])
        self.assertEqual([], self.spool())

    def test_a_transient_outcome_keeps_the_message(self):
        self.env(EXAMPLE_SEND_ATTEMPTS="1")
        self.sos.faults = ["transient"]
        self.assertEqual(0, self.run_cli()[0])
        self.assertEqual(3, len(self.spool()))

    def test_permanent_and_uncertain_go_to_failed_and_alert(self):
        for fault in ("permanent", "uncertain"):
            with self.subTest(fault):
                self.setUp()
                self.sos.faults = [fault]
                code, _, err = self.run_cli()
                self.assertEqual(1, code)
                self.assertIn("ALERT: ", err)
                self.assertIn("%s by School OS (injected %s)" % (fault, fault), err)
                self.assertEqual([], self.spool())
                self.assertEqual(3, len(self.failed()), (self.failed(), self.spool(), self.sos.requests, err))
                reason = read(os.path.join(self.state, "failed", self.failed()[0][:-5] + ".reason"))
                self.assertEqual("%s: injected %s\n" % (fault, fault), reason)
                # never resent by itself: not by a flush, not when the next run reads the same measurement
                self.assertEqual(0, self.run_cli("--flush")[0])
                self.assertEqual(0, self.run_cli()[0])
                self.assertEqual(1, len(self.sos.requests))
                self.assertEqual(3, len(self.failed()))
                self.assertEqual([], self.spool())

    def test_refusals_keep_everything_and_alert(self):
        cases = {"wrong token": ("SOS_TOKEN", "not-the-token", "HTTP 403"),
                 "no such instance": ("SOS_INSTANCE", "other", "HTTP 404")}
        for what, (key, value, text) in cases.items():
            with self.subTest(what):
                self.setUp()
                self.env(**{key: value})
                code, _, err = self.run_cli()
                self.assertEqual(1, code)
                self.assertIn(text, err)
                self.assertEqual(3, len(self.spool()))
                self.assertNotIn("not-the-token", err, "a token is never logged")
        for fault, text in (("redirect", "HTTP 307"), ("wrong-id", "another message id")):
            with self.subTest(fault):
                self.setUp()
                self.sos.faults = [fault]
                code, _, err = self.run_cli()
                self.assertEqual(1, code)
                self.assertIn(text, err)
                self.assertEqual(3, len(self.spool()))
                self.assertEqual({}, self.sos.accepted)

    def test_a_short_answer_is_transient(self):
        self.env(EXAMPLE_SEND_ATTEMPTS="1")
        self.sos.faults = ["short"]
        code, _, err = self.run_cli()
        self.assertEqual(0, code)
        self.assertIn("no result per message", err)
        self.assertEqual(3, len(self.spool()))

    def test_an_answer_without_the_contract_version_acknowledges_nothing(self):
        for fault in ("no-version", "other-version"):
            with self.subTest(fault):
                self.setUp()
                self.env(EXAMPLE_SEND_ATTEMPTS="1")
                self.sos.faults = [fault]
                code, _, err = self.run_cli()
                self.assertEqual(0, code)
                self.assertIn("no version 1.x", err)
                self.assertEqual(3, len(self.spool()))
                # the next answer is the contract's: the stored messages are duplicates, then they leave the spool
                self.assertEqual(0, self.run_cli("--flush")[0])
                self.assertEqual([], self.spool())
                self.assertEqual(3, len(self.sos.accepted))

    def test_batches_are_sent_in_order(self):
        self.env(EXAMPLE_BATCH="2")
        self.assertEqual(0, self.run_cli()[0])
        self.assertEqual([2, 1], [n for _, _, n in self.sos.requests])

    def test_a_failure_in_a_later_batch_keeps_only_the_rest(self):
        self.env(EXAMPLE_BATCH="2", EXAMPLE_SEND_ATTEMPTS="1")
        self.sos.faults = [None, "500"]
        self.assertEqual(0, self.run_cli()[0])
        self.assertEqual(1, len(self.spool()))
        self.assertEqual(2, len(self.sos.accepted))

    def test_school_os_unreachable(self):
        self.env(SOS_URL="http://127.0.0.1:9", EXAMPLE_SEND_ATTEMPTS="2")
        code, _, err = self.run_cli()
        self.assertEqual(0, code)
        self.assertIn("no answer from School OS", err)
        self.assertEqual([1], self.waits)
        self.assertEqual(3, len(self.spool()))

    def test_no_acknowledgement_for_long_alerts(self):
        self.run_cli()
        state = read_json(os.path.join(self.state, "state.json"))
        state["last_ack"] = "2026-01-01T00:00:00+00:00"
        write_json(os.path.join(self.state, "state.json"), state)
        self.vendor.live = True
        self.env(EXAMPLE_SEND_ATTEMPTS="1")
        self.sos.faults = ["500"]
        code, _, err = self.run_cli()
        self.assertEqual(1, code)
        self.assertIn("has acknowledged nothing for", err)

    def test_an_expired_message_goes_to_failed(self):
        self.env(EXAMPLE_SEND_ATTEMPTS="1")
        self.sos.faults = ["500"]
        self.run_cli()
        old = time.time() - 31 * 86400
        for name in self.spool():
            os.utime(os.path.join(self.state, "spool", name), (old, old))
        code, _, err = self.run_cli("--flush")
        self.assertEqual(1, code)
        self.assertIn("in the spool for more than 30 days", err)
        self.assertEqual(3, len(self.failed()))


if __name__ == "__main__":
    unittest.main()
