"""tools/new_adapter.py on a fresh clone of this repository: every name of the template is replaced but where it means
the template, the README and AGENTS.md speak of the new adapter, the workflows stay as they are, the tool and this test
are gone, the changelog starts empty, the template's licence and NOTICE stay with its code (also beside the adapter's
own licence), and docs/new-adapter.md's step 2 (`git add -A && ./ci.sh`) passes as written."""

import contextlib
import io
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

NAMES = ("example-push", "example_push", "example.printers", "EXAMPLE_", "adapter-template")
# The places of a renamed copy that rightly name the template: the command that makes a repository from it.
TEMPLATE_NAMED = [("docs/new-adapter.md", "`gh repo create <owner>/<name> --template\n   digiszter/adapter-template`")]
OWN_LICENSE = "Acme Push licence\n\nCopyright 2026 Example Vendor. All rights reserved (a synthetic licence).\n"


def read(path):
    with open(path, encoding="utf-8", errors="replace") as handle:
        return handle.read()


def git(root, *args):
    subprocess.run(["git", "-c", "init.defaultBranch=main"] + list(args), cwd=root, check=True,
                   stdout=subprocess.DEVNULL)


class NewAdapterTest(unittest.TestCase):
    def renamed_copy(self, *options):
        """A fresh copy of the template, renamed acme-push with the options, then checked as docs/new-adapter.md says."""
        tmp = tempfile.mkdtemp(prefix="new-adapter-")
        self.addCleanup(shutil.rmtree, tmp, True)
        root = os.path.join(tmp, "repo")
        for rel in new_adapter.tracked(REPO):
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            shutil.copy2(os.path.join(REPO, rel), os.path.join(root, rel))
        git(root, "init", "-q")
        git(root, "add", "-A")
        with open(os.path.join(tmp, "acme-licence.txt"), "w") as handle:
            handle.write(OWN_LICENSE)
        done = subprocess.run([sys.executable, "-B", os.path.join(root, "tools", "new_adapter.py"), "--name", "acme-push",
                               "--adapter", "acme.printers", "--prefix", "ACME", "--repository",
                               "example-org/adapter-acme"] + list(options), cwd=tmp, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True)
        self.assertEqual(0, done.returncode, done.stdout)
        for rel in new_adapter.REMOVED:
            self.assertFalse(os.path.exists(os.path.join(root, rel)), rel + " is left in the copy")
        for rel in new_adapter.tracked(REPO):
            if rel.startswith(".github/") or rel in ("docs/new-adapter.md", "NOTICE"):
                self.assertEqual(read(os.path.join(REPO, rel)), read(os.path.join(root, rel)), rel + " was changed")

        git(root, "add", "-A")
        left = []
        for rel in new_adapter.tracked(root):
            text = read(os.path.join(root, rel))
            for path, place in TEMPLATE_NAMED:
                if rel == path:
                    self.assertEqual(1, text.count(place), "%s: %r" % (rel, place))
                    text = text.replace(place, "")
            left += ["%s: %s" % (rel, old) for old in NAMES if old in text]
        self.assertEqual([], left)

        readme, agents = read(os.path.join(root, "README.md")), read(os.path.join(root, "AGENTS.md"))
        self.assertTrue(readme.startswith("# acme-push\n\n`acme-push` is an **external adapter** of School OS, made "
                                          "from the School OS adapter template:"), readme[:200])
        for text, what in ((readme, "template repository"), (readme, "new_adapter"), (agents, "as a template")):
            self.assertNotIn(what, text)
        for rel in ("acme-push.py", "acme_push/__init__.py", "adapter.yaml"):
            self.assertNotIn("reference adapter", read(os.path.join(root, rel)), rel)
        self.assertIn("adapter: acme.printers\n", read(os.path.join(root, "adapter.yaml")))
        self.assertFalse(os.path.exists(os.path.join(root, "VERSION")))
        self.assertNotIn("\n## ", read(os.path.join(root, "CHANGELOG.md")), "the release writes the first entry")
        self.assertIn("  - path: NOTICE\n", read(os.path.join(root, "adapter.yaml")))
        self.assertIn("https://github.com/digiszter/integration-contract/tree/main/school-os-license", readme)

        check = subprocess.run(["./ci.sh"], cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               universal_newlines=True)
        self.assertEqual(0, check.returncode, check.stdout[-3000:])
        return root

    def test_a_renamed_copy_passes_its_check(self):
        root = self.renamed_copy()
        self.assertEqual(read(os.path.join(REPO, "LICENSE")), read(os.path.join(root, "LICENSE")))
        self.assertFalse(os.path.exists(os.path.join(root, new_adapter.TEMPLATE_LICENSE)))
        self.assertIn("Apache License 2.0 (`LICENSE`). `acme-push` is made from the School OS adapter template",
                      read(os.path.join(root, "README.md")))

    def test_a_copy_with_its_own_licence_keeps_the_templates(self):
        root = self.renamed_copy("--license-file", "acme-licence.txt")
        self.assertEqual(OWN_LICENSE, read(os.path.join(root, "LICENSE")))
        self.assertEqual(read(os.path.join(REPO, "LICENSE")), read(os.path.join(root, new_adapter.TEMPLATE_LICENSE)))
        manifest = read(os.path.join(root, "adapter.yaml"))
        self.assertIn("  - path: LICENSE\n  - path: %s\n  - path: NOTICE\n" % new_adapter.TEMPLATE_LICENSE, manifest)
        readme = read(os.path.join(root, "README.md"))
        self.assertIn("`acme-push`'s own code is under its own licence (`LICENSE`).", readme)
        self.assertIn("stays under the Apache License 2.0 (`LICENSE-APACHE-2.0`)", readme)

    def test_an_empty_or_missing_licence_changes_nothing(self):
        tmp = tempfile.mkdtemp(prefix="new-adapter-")
        self.addCleanup(shutil.rmtree, tmp, True)
        empty = os.path.join(tmp, "empty.txt")
        open(empty, "w").close()
        for path in (empty, os.path.join(tmp, "missing.txt")):
            errors = io.StringIO()
            with self.assertRaises(SystemExit) as raised, contextlib.redirect_stderr(errors):
                new_adapter.main(["--name", "acme-push", "--adapter", "acme.printers", "--prefix", "ACME",
                                  "--repository", "example-org/adapter-acme", "--license-file", path, "--root", tmp])
            self.assertEqual(2, raised.exception.code)
            self.assertIn("--license-file: ", errors.getvalue())
        self.assertEqual(["empty.txt"], os.listdir(tmp))


if __name__ == "__main__":
    unittest.main()
