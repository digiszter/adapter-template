"""tools/new_adapter.py on a copy of this repository: every name of the template is replaced, the workflows stay as
they are, the version starts at 0.1.0, and the renamed copy passes its own tests (all but this one)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "tools"))
import new_adapter  # noqa: E402


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


@unittest.skipIf(os.environ.get("NEW_ADAPTER_COPY"), "the renamed copy itself")
class NewAdapterTest(unittest.TestCase):
    def test_a_renamed_copy_passes_its_tests(self):
        tmp = tempfile.mkdtemp(prefix="new-adapter-")
        self.addCleanup(shutil.rmtree, tmp, True)
        root = os.path.join(tmp, "repo")
        for rel in new_adapter.tracked(REPO):
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            shutil.copy2(os.path.join(REPO, rel), os.path.join(root, rel))
        done = subprocess.run([sys.executable, "-B", os.path.join(root, "tools", "new_adapter.py"), "--name", "acme-push",
                               "--adapter", "acme.printers", "--prefix", "ACME", "--repository",
                               "example-org/adapter-acme"], stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(0, done.returncode, done.stdout)
        for rel in new_adapter.tracked(REPO):
            if rel.startswith(".github/"):
                self.assertEqual(read(os.path.join(REPO, rel)), read(os.path.join(root, rel)), rel + " was changed")
        left = []
        for rel in new_adapter.tracked(root):
            if rel in ("tools/new_adapter.py", "tests/test_new_adapter.py"):
                continue
            with open(os.path.join(root, rel), encoding="utf-8", errors="replace") as handle:
                text = handle.read()
            for old in ("example-push", "example_push", "example.printers", "EXAMPLE_", "adapter-template"):
                if old in text:
                    left.append("%s: %s" % (rel, old))
        self.assertEqual([], left)
        self.assertTrue(os.path.isfile(os.path.join(root, "acme-push.py")))
        self.assertIn("adapter: acme.printers\n", read(os.path.join(root, "adapter.yaml")))
        self.assertEqual("0.1.0\n", read(os.path.join(root, "VERSION")))
        env = dict(os.environ, NEW_ADAPTER_COPY="1")
        tests = subprocess.run([sys.executable, "-B", "-W", "ignore", "-m", "unittest", "discover", "-s", "tests"],
                               cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               universal_newlines=True)
        self.assertEqual(0, tests.returncode, tests.stdout[-3000:])


if __name__ == "__main__":
    unittest.main()
