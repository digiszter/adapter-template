"""The durable state: atomic writes, a spooled message kept once, the run lock, the state format a release reads
(adapter.yaml state.version and state.reads), and an unreadable state refused rather than overwritten."""

import json
import os
import re
import shutil
import tempfile
import unittest

from helpers import REPO
from example_push import store as store_module
from example_push.store import SpoolFull, Store

MSG = {"id": "mfp-1@20261130T064500Z", "occurred_at": "2026-11-30T07:45:00+01:00", "data": {"device": "mfp-1"}}


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="example-push-store-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_a_message_is_spooled_once_and_freed(self):
        store = Store(self.dir)
        self.assertTrue(store.add(MSG))
        self.assertFalse(store.add(dict(MSG)))
        self.assertEqual(1, len(store.items()))
        self.assertEqual(MSG, store.load(store.items()[0])["message"])
        store.done(store.items()[0])
        self.assertEqual([], store.items())

    def test_the_spool_keeps_its_order_and_limit(self):
        store = Store(self.dir, max_items=3)
        for i in range(3):
            store.add(dict(MSG, id="m%d" % i))
        self.assertEqual(["m0", "m1", "m2"], [store.load(n)["message"]["id"] for n in store.items()])
        with self.assertRaises(SpoolFull):
            store.add(dict(MSG, id="m3"))

    def test_the_directories_are_private(self):
        Store(self.dir)
        for name in ("spool", "failed"):
            self.assertEqual(0o700, os.stat(os.path.join(self.dir, name)).st_mode & 0o777)

    def test_an_interrupted_write_leaves_the_old_file(self):
        store = Store(self.dir)
        store.save(acked={"mfp-1": "a"})
        original = store_module.os.replace

        def crash(*args):
            raise OSError("power cut")
        store_module.os.replace = crash
        try:
            with self.assertRaises(OSError):
                store.save(acked={"mfp-1": "b"})
        finally:
            store_module.os.replace = original
        self.assertEqual("a", Store(self.dir).last_acked("mfp-1"))

    def test_the_lock(self):
        first, second = Store(self.dir), Store(self.dir)
        self.assertTrue(first.acquire())
        self.assertFalse(second.acquire())
        first.release()
        self.assertTrue(second.acquire())
        second.release()

    def test_quarantine_keeps_the_message_and_its_reason(self):
        store = Store(self.dir)
        store.add(MSG)
        name = store.items()[0]
        store.quarantine(name, "permanent: data.device: does not match")
        self.assertEqual([name], store.failed())
        with open(os.path.join(self.dir, "failed", name[:-5] + ".reason")) as handle:
            self.assertEqual("permanent: data.device: does not match\n", handle.read())

    def test_the_state_format_is_the_manifests(self):
        with open(os.path.join(REPO, "adapter.yaml")) as handle:
            manifest = handle.read()
        self.assertIn("\n  version: %d\n" % store_module.STATE_FORMAT, manifest)
        reads = re.search(r"^  reads: \[(.*)\]$", manifest, re.M).group(1)
        self.assertIn(str(store_module.STATE_FORMAT), reads.split(", "))

    def test_another_state_format_is_refused(self):
        with open(os.path.join(self.dir, "state.json"), "w") as handle:
            json.dump({"format": 99}, handle)
        with self.assertRaises(ValueError):
            Store(self.dir)

    def test_an_unreadable_state_is_refused_not_overwritten(self):
        with open(os.path.join(self.dir, "state.json"), "w") as handle:
            handle.write("{half")
        with self.assertRaises(ValueError):
            Store(self.dir)
        with open(os.path.join(self.dir, "state.json")) as handle:
            self.assertEqual("{half", handle.read())


if __name__ == "__main__":
    unittest.main()
