#!/usr/bin/env python3
"""Make this template a new adapter's repository: rename the program, its package, units and settings, the adapter
type, the settings' prefix, the repository and its release principal; start the version and the changelog anew; empty
allowed_signers (the new repository's own release key goes there: docs/new-adapter.md).

  tools/new_adapter.py --name acme-push --adapter acme.printers --prefix ACME --repository example-org/adapter-acme

Run it once, on a fresh copy, then `git add -A && ./ci.sh`. It removes itself and its test: the copy is no longer the
template. It leaves the template's name where it means the template: the workflows (they name no adapter),
docs/new-adapter.md (how the copy was made from the template) and the template's example runs in
docs/sos-adapter-trial.md (its releases, digests and keys). What it does not change: the School OS function
(core.printers), the vendor client and the mapping (example_push/vendor.py, messages.py), the mocks and the tests of
the synthetic vendor: those are the new adapter's own work. Every file it changes is printed."""

import argparse
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SKIP_DIRS = {".git", "__pycache__", ".dev", "dist"}
# Left as they are: every template name in them means the template. The workflows name no adapter (a changed workflow
# could not be pushed without the token's workflow scope); docs/new-adapter.md tells how a copy is made from the
# template.
UNCHANGED = (".github/", "docs/new-adapter.md")
# The template's own tool and its test: a renamed copy is no longer the template.
REMOVED = ("tools/new_adapter.py", "tests/test_new_adapter.py")
# From this heading to its end, docs/sos-adapter-trial.md is the template's example runs: kept byte for byte, as their
# releases, digests and key fingerprints are the template's.
TRIAL_DOC, TRIAL_RUNS = "docs/sos-adapter-trial.md", "\n## The template's example runs\n"
# What the template says of itself, said of the new adapter ({name}: the program, {package}: its package). Each is
# found exactly once.
OWN = [
    ("README.md", "# School OS adapter template\n", "# {name}\n"),
    ("README.md", "A template repository for an **external adapter** of School OS: a program on a machine next to a device "
     "or a vendor\nsystem (a print server, an access control system, a controller) that reads it and pushes what it "
     "reads to School OS\nover HTTPS, installed",
     "`{name}` is an **external adapter** of School OS, made from the School OS adapter template: a program on a\n"
     "machine next to a device or a vendor system (a print server, an access control system, a controller) that reads\n"
     "it and pushes what it reads to School OS over HTTPS,\ninstalled"),
    ("README.md", "It holds a working reference adapter, `example-push`, written in Python",
     "It starts as the template's reference adapter, renamed, written in Python"),
    ("README.md", "| the reference adapter: settings,", "| the adapter: settings,"),
    ("README.md", "; the reference adapter's code is", "; the adapter's code is"),
    ("README.md", ", the renaming for a new adapter (`new_adapter.py`)", ""),
    ("AGENTS.md", " (and, as a template, the start of every new one).", ", made from the School OS adapter template."),
    ("example-push.py", "the reference external adapter of the School OS adapter template (README.md). The program is "
     "the\nexample_push package next to this file; this is its entry point for the units and for sos-adapter's check.",
     "an external adapter of School OS, made from the School OS adapter template (README.md).\nThe program is the "
     "{package} package next to this file; this is its entry point for the units and for sos-adapter's\ncheck."),
    ("example_push/__init__.py", "the reference external adapter of the School OS adapter template",
     "an external adapter of School OS, made from the School OS adapter template"),
    ("adapter.yaml", " (the adapter template's reference adapter)\"", "\""),
]


def tracked(root):
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             check=True).stdout.decode()
        names = [n for n in out.split("\0") if n]
    except (OSError, subprocess.CalledProcessError):
        names = []
    if not names:
        for base, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            names += [os.path.relpath(os.path.join(base, f), root) for f in files]
    return sorted(n for n in names if os.path.isfile(os.path.join(root, n)))


def rename(rel, text, pairs, name):
    """The file's text with the template's names replaced, but what OWN says of the template said of the adapter and
    the template's example runs kept as they are."""
    kept = ""
    if rel == TRIAL_DOC:
        if text.count(TRIAL_RUNS) != 1:
            raise SystemExit("%s: the heading %r is not there once: not a fresh copy of the template"
                             % (rel, TRIAL_RUNS.strip()))
        at = text.index(TRIAL_RUNS)
        text, kept = text[:at], text[at:]
    own = [(old, new) for path, old, new in OWN if path == rel]
    for number, (old, _) in enumerate(own):
        if text.count(old) != 1:
            raise SystemExit("%s: %r is not there once: not a fresh copy of the template" % (rel, old))
        text = text.replace(old, "\0%d\0" % number)
    for old, value in pairs:
        text = text.replace(old, value)
    for number, (_, new) in enumerate(own):
        text = text.replace("\0%d\0" % number, new.format(name=name, package=name.replace("-", "_")))
    return text + kept


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--name", required=True, help="the program, e.g. acme-push")
    parser.add_argument("--adapter", required=True, help="the adapter type <vendor>.<function>, e.g. acme.printers")
    parser.add_argument("--prefix", required=True, help="the settings' prefix, e.g. ACME")
    parser.add_argument("--repository", required=True, help="the new repository, <owner>/<name>")
    parser.add_argument("--root", default=REPO, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    checks = [(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$", args.name, "--name"),
              (r"^[a-z][a-z0-9-]*\.[a-z][a-z0-9_-]*$", args.adapter, "--adapter"),
              (r"^[A-Z][A-Z0-9]*$", args.prefix, "--prefix"),
              (r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", args.repository, "--repository")]
    for pattern, value, what in checks:
        if not re.match(pattern, value):
            parser.error("%s: %r is not a valid value" % (what, value))
    if args.prefix in ("SOS", "EXAMPLE") or args.name == "example-push":
        parser.error("choose the new adapter's own names")
    root = args.root
    if not os.path.isfile(os.path.join(root, "example-push.py")):
        parser.error("not a fresh copy of the template (example-push.py is missing)")
    package = args.name.replace("-", "_")
    repo_name = args.repository.split("/")[1]
    pairs = [("digiszter/adapter-template", args.repository), ("release@adapter-template", "release@" + repo_name),
             ("example_push", package), ("example-push", args.name), ("example.printers", args.adapter),
             ("EXAMPLE_", args.prefix + "_")]
    changes = {}
    for rel in tracked(root):
        if rel.startswith(UNCHANGED) or rel in REMOVED:
            continue
        with open(os.path.join(root, rel), "rb") as handle:
            raw = handle.read()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        new = rename(rel, text, pairs, args.name)
        if new != text:
            changes[rel] = new
    for rel in sorted(changes):
        with open(os.path.join(root, rel), "w", encoding="utf-8") as handle:
            handle.write(changes[rel])
        print("changed  " + rel)
    moves = [("example-push.py", args.name + ".py"), ("example_push", package),
             ("units/example-push.service", "units/%s.service" % args.name),
             ("units/example-push.timer", "units/%s.timer" % args.name),
             ("example-push.env.example", "%s.env.example" % args.name)]
    for old, new in moves:
        os.rename(os.path.join(root, old), os.path.join(root, new))
        print("renamed  %s -> %s" % (old, new))
    version = open(os.path.join(root, "VERSION")).read().strip()
    for rel, old, new in (("VERSION", version, "0.1.0"), ("%s/__init__.py" % package, 'VERSION = "%s"' % version,
                                                          'VERSION = "0.1.0"'),
                          ("adapter.yaml", "version: %s\n" % version, "version: 0.1.0\n"),
                          ("adapter.yaml", "%s %s\n" % (args.name, version), "%s 0.1.0\n" % args.name)):
        path = os.path.join(root, rel)
        text = open(path).read()
        with open(path, "w") as handle:
            handle.write(text.replace(old, new, 1))
    with open(os.path.join(root, "CHANGELOG.md"), "w") as handle:
        handle.write("# Changelog: %s\n\nThe adapter's versions (`VERSION`; Semantic Versioning).\n\n## 0.1.0 — unreleased\n\n"
                     "- The first version, made from the School OS adapter template.\n" % args.name)
    with open(os.path.join(root, "allowed_signers"), "w") as handle:
        handle.write("# release@%s namespaces=\"file\" ssh-ed25519 <the release key's public half: docs/new-adapter.md>\n"
                     % repo_name)
    for rel in REMOVED:
        os.remove(os.path.join(root, rel))
        print("removed  " + rel)
    print("reset    VERSION, CHANGELOG.md, allowed_signers\nnext: docs/new-adapter.md (the release key, the vendor "
          "client, the mapping, ./ci.sh)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
