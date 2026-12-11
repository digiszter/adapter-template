#!/usr/bin/env python3
"""Make this template a new adapter's repository: rename the program, its package, units and settings, the adapter
type, the settings' prefix, the repository and its release principal; start the changelog anew (a checkout carries no
version: the first release is 0.1.0); empty allowed_signers (the new repository's own release key goes there:
docs/new-adapter.md); keep the template's licence and copyright notice.

  tools/new_adapter.py --name acme-push --adapter acme.printers --prefix ACME --repository example-org/adapter-acme \
      [--license-file ../acme-licence.txt]

The adapter's own code is under the template's Apache License 2.0 (LICENSE), or with --license-file under the licence
that file holds: it becomes LICENSE, and the template's Apache License 2.0 moves to LICENSE-APACHE-2.0, where it stays
the licence of the code taken from the template. Either way NOTICE, the template's copyright notice, stays as it is,
and the package (adapter.yaml) carries every licence file and NOTICE.

Run it once, on a fresh copy, then `git add -A && ./ci.sh`. It removes itself and its test: the copy is no longer the
template. It leaves the template's name where it means the template: the workflows (they name no adapter),
docs/new-adapter.md (how the copy was made from the template), LICENSE and NOTICE (the template's licence and its
copyright notice). What it does not change: the School OS function (core.printers), the vendor client and the mapping
(example_push/vendor.py, messages.py), the mocks and the tests of the synthetic vendor: those are the new adapter's own
work. Every file it changes is printed."""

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
# template; LICENSE and NOTICE are the template's licence and copyright notice, which the copy keeps (Apache-2.0, 4).
UNCHANGED = (".github/", "docs/new-adapter.md", "LICENSE", "NOTICE")
# Where the template's licence goes when the adapter's own code has another one (--license-file).
TEMPLATE_LICENSE = "LICENSE-APACHE-2.0"
# The template's own tool and its test: a renamed copy is no longer the template.
REMOVED = ("tools/new_adapter.py", "tests/test_new_adapter.py")
# What the template says of itself, said of the new adapter ({name}: the program, {package}: its package). Each is
# found exactly once. A pair of texts is the adapter's under the template's licence and under its own.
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
    ("README.md", "Apache License 2.0 (`LICENSE`), with the template's copyright notice in `NOTICE`; the package carries "
     "both. An adapter\nmade from the template may put its own code under any licence, but the code it took from the "
     "template keeps the Apache\nLicense 2.0 and the template's copyright notice and attributions: "
     "`tools/new_adapter.py` keeps `LICENSE` and `NOTICE`\n(with `--license-file`, the template's licence moves to "
     "`LICENSE-APACHE-2.0` and the adapter's own becomes `LICENSE`),\nand `tests/test_package.py` fails when one of "
     "them is missing from the package (docs/new-adapter.md, step 2).\n",
     ("Apache License 2.0 (`LICENSE`). `{name}` is made from the School OS adapter template: the template's copyright\n"
      "notice and attributions are in `NOTICE`. Both stay in the repository and in the package (`tests/test_package.py`"
      ").\n",
      "`{name}`'s own code is under its own licence (`LICENSE`). It is made from the School OS adapter template: the "
      "code\ntaken from the template stays under the Apache License 2.0 (`LICENSE-APACHE-2.0`), with the template's "
      "copyright\nnotice and attributions (`NOTICE`). All three stay in the repository and in the package\n"
      "(`tests/test_package.py`).\n")),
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


def rename(rel, text, pairs, name, own_license=False):
    """The file's text with the template's names replaced, but what OWN says of the template said of the adapter."""
    own = [(old, new) for path, old, new in OWN if path == rel]
    for number, (old, _) in enumerate(own):
        if text.count(old) != 1:
            raise SystemExit("%s: %r is not there once: not a fresh copy of the template" % (rel, old))
        text = text.replace(old, "\0%d\0" % number)
    for old, value in pairs:
        text = text.replace(old, value)
    for number, (_, new) in enumerate(own):
        if isinstance(new, tuple):
            new = new[1] if own_license else new[0]
        text = text.replace("\0%d\0" % number, new.format(name=name, package=name.replace("-", "_")))
    return text


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--name", required=True, help="the program, e.g. acme-push")
    parser.add_argument("--adapter", required=True, help="the adapter type <vendor>.<function>, e.g. acme.printers")
    parser.add_argument("--prefix", required=True, help="the settings' prefix, e.g. ACME")
    parser.add_argument("--repository", required=True, help="the new repository, <owner>/<name>")
    parser.add_argument("--license-file", help="the adapter's own licence, if not the template's Apache License 2.0: "
                        "it becomes LICENSE, the template's moves to " + TEMPLATE_LICENSE)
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
    own_license = None
    if args.license_file:
        try:
            with open(args.license_file, "rb") as handle:
                own_license = handle.read()
        except OSError as error:
            parser.error("--license-file: %s" % error)
        if not own_license.strip():
            parser.error("--license-file: %s is empty" % args.license_file)
    root = args.root
    if not os.path.isfile(os.path.join(root, "example-push.py")):
        parser.error("not a fresh copy of the template (example-push.py is missing)")
    if os.path.exists(os.path.join(root, TEMPLATE_LICENSE)) or not os.path.isfile(os.path.join(root, "NOTICE")):
        parser.error("not a fresh copy of the template (%s is there or NOTICE is missing)" % TEMPLATE_LICENSE)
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
        new = rename(rel, text, pairs, args.name, own_license is not None)
        if new != text:
            changes[rel] = new
    if own_license is not None:
        # The package keeps the template's licence beside the adapter's own.
        listed = "  - path: LICENSE\n"
        if changes.get("adapter.yaml", "").count(listed) != 1:
            raise SystemExit("adapter.yaml: %r is not there once: not a fresh copy of the template" % listed)
        changes["adapter.yaml"] = changes["adapter.yaml"].replace(listed, listed + "  - path: %s\n" % TEMPLATE_LICENSE)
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
    with open(os.path.join(root, "CHANGELOG.md"), "w") as handle:
        handle.write("# Changelog: %s\n\nThe adapter's versions (Semantic Versioning). The release writes each "
                     "version's entry from the Conventional Commits\nthat changed the package (README.md, "
                     "\"Releases\"): the GitHub Release and the package's `CHANGELOG.md` carry it.\n" % args.name)
    with open(os.path.join(root, "allowed_signers"), "w") as handle:
        handle.write("# release@%s namespaces=\"file\" ssh-ed25519 <the release key's public half: docs/new-adapter.md>\n"
                     % repo_name)
    if own_license is not None:
        os.rename(os.path.join(root, "LICENSE"), os.path.join(root, TEMPLATE_LICENSE))
        print("renamed  LICENSE -> %s (the template's code keeps it)" % TEMPLATE_LICENSE)
        with open(os.path.join(root, "LICENSE"), "wb") as handle:
            handle.write(own_license)
        print("wrote    LICENSE (the adapter's own, from %s)" % args.license_file)
    for rel in REMOVED:
        os.remove(os.path.join(root, rel))
        print("removed  " + rel)
    print("reset    CHANGELOG.md, allowed_signers\nnext: docs/new-adapter.md (the release key, the vendor "
          "client, the mapping, ./ci.sh)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
