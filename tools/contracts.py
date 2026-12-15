#!/usr/bin/env python3
"""The protocol's schemas against their authoritative, published versions.

protocol/contracts.json names the released integration contract the schemas follow (integration_contract) and every
schema of protocol/schemas/ with its $id, the source it was copied from (`derived`: the template's own reading of the
contract's text, which publishes no schema for it; `basis` names that text) and its fingerprint: the SHA-256 of the
schema's canonical JSON without its annotations (title, description, $comment, examples). Annotations may be reworded
here; anything that changes validation may not.

  tools/contracts.py check          the local schemas still have the fingerprints contracts.json records
  tools/contracts.py compare DIR    the published schemas under DIR (found by $id, in any layout: e.g. the
                                    contracts a School OS developer host hands out) validate the same as the local ones,
                                    and DIR's versions.json (when it has one) names the same integration contract
                                    (a patch release apart counts as the same: a patch only clarifies the text)
  tools/contracts.py fingerprint FILE...
Exit code 0: they agree; 1: a difference (printed); 2: usage."""

import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
ANNOTATIONS = {"title", "description", "$comment", "examples"}


def strip(node):
    if isinstance(node, dict):
        return {k: strip(v) for k, v in node.items() if k not in ANNOTATIONS}
    if isinstance(node, list):
        return [strip(v) for v in node]
    return node


def fingerprint(schema):
    canonical = json.dumps(strip(schema), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def recorded():
    return load(os.path.join(REPO, "protocol", "contracts.json"))


def check():
    bad = 0
    for item in recorded()["schemas"]:
        schema = load(os.path.join(REPO, item["file"]))
        if schema.get("$id") != item["id"]:
            print("%s: $id %s, contracts.json says %s" % (item["file"], schema.get("$id"), item["id"]))
            bad += 1
        elif fingerprint(schema) != item["fingerprint"]:
            print("%s: changed (%s, contracts.json: %s)" % (item["file"], fingerprint(schema), item["fingerprint"]))
            bad += 1
        else:
            print("%s: ok" % item["file"])
    return 1 if bad else 0


def published(directory):
    found = {}
    for top, _, names in os.walk(directory):
        for name in sorted(names):
            if name.endswith(".json"):
                try:
                    doc = load(os.path.join(top, name))
                except (OSError, ValueError):
                    continue
                if isinstance(doc, dict) and isinstance(doc.get("$id"), str):
                    found[doc["$id"]] = (os.path.join(top, name), doc)
    return found


def minor(version):
    """MAJOR.MINOR of a MAJOR.MINOR.PATCH version, or None."""
    parts = str(version or "").split(".")
    return tuple(parts[:2]) if len(parts) == 3 and all(p.isdigit() for p in parts) else None


def compare(directory):
    found = published(directory)
    bad = 0
    versions = os.path.join(directory, "versions.json")
    if os.path.isfile(versions):
        theirs, ours = load(versions).get("integration_contract"), recorded().get("integration_contract")
        if theirs == ours:
            print("integration contract %s: same as versions.json" % ours)
        elif minor(theirs) is not None and minor(theirs) == minor(ours):
            # a patch release only clarifies the text (the contract's SemVer); the schemas below decide
            print("integration contract %s, versions.json %s: a patch release apart" % (ours, theirs))
        else:
            print("integration contract: DIFFERS (contracts.json %s, versions.json %s)" % (ours, theirs))
            bad += 1
    for item in recorded()["schemas"]:
        local = load(os.path.join(REPO, item["file"]))
        if item["id"] not in found:
            if item.get("source") == "derived":
                print("%s: not published (the template's own reading of %s)" % (item["id"], item.get("basis", "the protocol's text")))
            else:
                print("%s: MISSING from %s" % (item["id"], directory))
                bad += 1
            continue
        path, theirs = found[item["id"]]
        if fingerprint(theirs) == fingerprint(local):
            print("%s: same as %s" % (item["id"], os.path.relpath(path, directory)))
        else:
            print("%s: DIFFERS from %s" % (item["id"], os.path.relpath(path, directory)))
            bad += 1
    return 1 if bad else 0


def main(args):
    if args == ["check"]:
        return check()
    if len(args) == 2 and args[0] == "compare" and os.path.isdir(args[1]):
        return compare(args[1])
    if len(args) >= 2 and args[0] == "fingerprint":
        for path in args[1:]:
            print("%s  %s" % (fingerprint(load(path)), path))
        return 0
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
