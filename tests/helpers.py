"""Shared test set-up: the adapter's settings for a run against the two mocks on the loopback, a fresh state
directory per test, and no real waiting (delivery.sleep records the waits instead)."""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "mock"))

from example_push import cli, config, delivery  # noqa: E402
from sos_mock import SosMock  # noqa: E402
from vendor_mock import VendorMock  # noqa: E402

TOKEN = "synthetic-dev-token"
VENDOR_KEY = "synthetic-vendor-key"


def _ours(key):
    return key.startswith(("EXAMPLE_", "SOS_")) or key in ("STATE_DIRECTORY", "JOURNAL_STREAM")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def read_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, data):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle)


class AdapterTest(unittest.TestCase):
    """Starts both mocks and sets the environment of an instance bound to core.printers/dev."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="example-push-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.vendor = VendorMock(VENDOR_KEY).start()
        self.addCleanup(self.vendor.stop)
        self.sos = SosMock({"core.printers/dev": TOKEN}).start()
        self.addCleanup(self.sos.stop)
        saved = {k: v for k, v in os.environ.items() if _ours(k)}
        self.addCleanup(self._restore, saved)
        for key in list(saved):
            del os.environ[key]
        self.state = os.path.join(self.tmp, "state")
        self.env(EXAMPLE_URL=self.vendor.url, EXAMPLE_API_KEY=VENDOR_KEY, EXAMPLE_STATE_DIR=self.state,
                 SOS_URL=self.sos.url, SOS_INSTANCE="dev", SOS_TOKEN=TOKEN, EXAMPLE_FIRST_WAIT="1")
        config.ALLOW_HTTP = True
        self.addCleanup(setattr, config, "ALLOW_HTTP", False)
        self.waits = []
        delivery.sleep = self.waits.append
        self.addCleanup(setattr, delivery, "sleep", __import__("time").sleep)

    @staticmethod
    def _restore(saved):
        for key in [k for k in os.environ if _ours(k)]:
            del os.environ[key]
        os.environ.update(saved)

    def env(self, **values):
        for key, value in values.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = str(value)

    def run_cli(self, *args):
        """(exit code, stdout, stderr) of one command."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def spool(self):
        path = os.path.join(self.state, "spool")
        return sorted(os.listdir(path)) if os.path.isdir(path) else []

    def failed(self):
        path = os.path.join(self.state, "failed")
        return sorted(n for n in os.listdir(path) if n.endswith(".json")) if os.path.isdir(path) else []
