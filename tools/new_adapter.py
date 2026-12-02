#!/usr/bin/env python3
"""Make this template a new adapter's repository: rename the program, its package, units and settings, the adapter
type, the settings' prefix, the repository and its release principal; start the version and the changelog anew; empty
allowed_signers (the new repository's own release key goes there: docs/new-adapter.md).

  tools/new_adapter.py --name acme-push --adapter acme.printers --prefix ACME --repository example-org/adapter-acme

Run it once, on a fresh copy, then ./ci.sh. What it does not change: the School OS function (core.printers), the
vendor client and the mapping (example_push/vendor.py, messages.py), the mocks and the tests of the synthetic vendor:
those are the new adapter's own work. Every file it changes is printed."""

import argparse
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SKIP_DIRS = {".git", "__pycache__", ".dev", "dist"}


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
    for rel in tracked(root):
        # The workflows name no adapter: a changed workflow could not be pushed without the token's workflow scope.
        if rel.startswith(("tools/new_adapter.py", "tests/test_new_adapter.py", ".github/")):
            continue
        path = os.path.join(root, rel)
        with open(path, "rb") as handle:
            raw = handle.read()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        new = text
        for old, value in pairs:
            new = new.replace(old, value)
        if new != text:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(new)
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
    print("reset    VERSION, CHANGELOG.md, allowed_signers\nnext: docs/new-adapter.md (the release key, the vendor "
          "client, the mapping, ./ci.sh)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
