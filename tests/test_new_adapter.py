"""tools/new_adapter.py on a fresh clone of this repository: every name of the template is replaced but where it means
the template, the README and AGENTS.md speak of the new adapter, the workflows stay as they are, the tool and this test
are gone, the changelog starts empty, and docs/new-adapter.md's step 2 (`git add -A && ./ci.sh`) passes as written."""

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
# ...and the template's example runs, from this heading to the end of the file, kept byte for byte.
TEMPLATE_RUNS = ("docs/sos-adapter-trial.md", "\n## The template's example runs\n")


def read(path):
    with open(path, encoding="utf-8", errors="replace") as handle:
        return handle.read()


def git(root, *args):
    subprocess.run(["git", "-c", "init.defaultBranch=main"] + list(args), cwd=root, check=True,
                   stdout=subprocess.DEVNULL)


class NewAdapterTest(unittest.TestCase):
    def test_a_renamed_copy_passes_its_check(self):
        tmp = tempfile.mkdtemp(prefix="new-adapter-")
        self.addCleanup(shutil.rmtree, tmp, True)
        root = os.path.join(tmp, "repo")
        for rel in new_adapter.tracked(REPO):
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            shutil.copy2(os.path.join(REPO, rel), os.path.join(root, rel))
        git(root, "init", "-q")
        git(root, "add", "-A")
        done = subprocess.run([sys.executable, "-B", os.path.join(root, "tools", "new_adapter.py"), "--name", "acme-push",
                               "--adapter", "acme.printers", "--prefix", "ACME", "--repository",
                               "example-org/adapter-acme"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              universal_newlines=True)
        self.assertEqual(0, done.returncode, done.stdout)
        for rel in new_adapter.REMOVED:
            self.assertFalse(os.path.exists(os.path.join(root, rel)), rel + " is left in the copy")
        for rel in new_adapter.tracked(REPO):
            if rel.startswith(".github/") or rel == "docs/new-adapter.md":
                self.assertEqual(read(os.path.join(REPO, rel)), read(os.path.join(root, rel)), rel + " was changed")

        git(root, "add", "-A")
        left = []
        for rel in new_adapter.tracked(root):
            text = read(os.path.join(root, rel))
            for path, place in TEMPLATE_NAMED:
                if rel == path:
                    self.assertEqual(1, text.count(place), "%s: %r" % (rel, place))
                    text = text.replace(place, "")
            if rel == TEMPLATE_RUNS[0]:
                runs = read(os.path.join(REPO, rel))
                runs = runs[runs.index(TEMPLATE_RUNS[1]):]
                self.assertTrue(text.endswith(runs), rel + ": the template's example runs were changed")
                text = text[:-len(runs)]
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

        check = subprocess.run(["./ci.sh"], cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               universal_newlines=True)
        self.assertEqual(0, check.returncode, check.stdout[-3000:])


if __name__ == "__main__":
    unittest.main()
