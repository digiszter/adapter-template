"""The protocol (protocol/README.md): its schemas are the recorded authoritative versions, the examples and the host
fixture validate, the mock School OS answers in the protocol's order, and the adapter talks HTTPS with a test CA (and
refuses a certificate it does not trust). With the jsonschema package installed (CI's current-Python job) the mock's
small validator is checked against the reference implementation on the same documents."""

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import REPO, TOKEN, AdapterTest
import schema
from sos_mock import SosMock

sys.path.insert(0, os.path.join(REPO, "tools"))
import test_ca  # noqa: E402

try:
    import jsonschema
except ImportError:  # the Python 3.8 job and a plain checkout: the subset validator only
    jsonschema = None

PROTOCOL = os.path.join(REPO, "protocol")


def load(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return json.load(handle)


FIXTURE = load(REPO, "tests", "fixtures", "host-fixture.json")
REQUEST, RESPONSE, ERROR = (schema.load(n) for n in ("request.schema.json", "response.schema.json", "error.schema.json"))
PRINTERS = schema.load("core.printers-1.0.schema.json")


def invalid_requests():
    good = load(PROTOCOL, "examples", "request.json")
    cases = []
    for change in (lambda r: r.pop("version"), lambda r: r.update(version="1"), lambda r: r.update(messages=[]),
                   lambda r: r["messages"][0].update(id="has space"), lambda r: r["messages"][0].update(id=""),
                   lambda r: r["messages"][0].update(occurred_at="2026-11-30 07:45"),
                   lambda r: r["messages"][0].update(data=[]), lambda r: r["messages"][0].pop("data"),
                   lambda r: r.update(messages=r["messages"] * 101)):
        item = copy.deepcopy(good)
        change(item)
        cases.append(item)
    return cases


def invalid_data():
    good = FIXTURE["messages"][1]["data"]
    cases = []
    for change in (lambda d: d.pop("device"), lambda d: d.update(device="a/b"), lambda d: d.update(snapshot="some"),
                   lambda d: d.update(unit="sheets"), lambda d: d.update(day="30.11.2026"),
                   lambda d: d["users"][0]["print"].pop("bw"), lambda d: d["users"][0]["print"].update(bw=-1),
                   lambda d: d["users"][0]["print"].update(bw=1.5), lambda d: d["users"][0].update(id=" x"),
                   lambda d: d["users"][0].update(copy={"bw": "3"}), lambda d: d.update(model="m" * 61)):
        item = copy.deepcopy(good)
        change(item)
        cases.append(item)
    return cases


class SchemaTest(unittest.TestCase):
    def test_the_schemas_are_the_recorded_versions(self):
        result = subprocess.run(["python3", "-B", os.path.join(REPO, "tools", "contracts.py"), "check"],
                                stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(0, result.returncode, result.stdout)
        recorded = load(PROTOCOL, "contracts.json")["schemas"]
        self.assertEqual(sorted(os.listdir(os.path.join(PROTOCOL, "schemas"))),
                         sorted(os.path.basename(s["file"]) for s in recorded))

    def test_a_published_copy_with_other_wording_is_the_same_contract(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        for item in load(PROTOCOL, "contracts.json")["schemas"]:
            doc = load(REPO, item["file"])
            doc["description"] = "reworded"
            os.makedirs(os.path.join(tmp, "nested"), exist_ok=True)
            with open(os.path.join(tmp, "nested", os.path.basename(item["file"])), "w") as handle:
                json.dump(doc, handle)
        compare = ["python3", "-B", os.path.join(REPO, "tools", "contracts.py"), "compare", tmp]
        self.assertEqual(0, subprocess.run(compare, stdout=subprocess.DEVNULL).returncode)
        path = os.path.join(tmp, "nested", "core.printers-1.0.schema.json")
        doc = load(path)
        doc["properties"]["users"]["maxItems"] = 2000
        with open(path, "w") as handle:
            json.dump(doc, handle)
        result = subprocess.run(compare, stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(1, result.returncode)
        self.assertIn("core.printers/1.0.json: DIFFERS", result.stdout)

    def test_the_published_contracts_name_the_same_integration_contract(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        ours = load(PROTOCOL, "contracts.json")["integration_contract"]
        compare = ["python3", "-B", os.path.join(REPO, "tools", "contracts.py"), "compare", tmp]
        for item in load(PROTOCOL, "contracts.json")["schemas"]:
            shutil.copy(os.path.join(REPO, item["file"]), tmp)
        major, minor_, patch = ours.split(".")
        patch_apart = "%s.%s.%d" % (major, minor_, int(patch) + 2)
        next_minor = "%s.%d.0" % (major, int(minor_) + 1)
        for version, code in ((ours, 0), (patch_apart, 0), (next_minor, 1), ("0.9.0", 1)):
            with open(os.path.join(tmp, "versions.json"), "w") as handle:
                json.dump({"integration_contract": version}, handle)
            result = subprocess.run(compare, stdout=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(code, result.returncode, result.stdout)

    def test_the_examples_and_the_fixture_validate(self):
        self.assertEqual([], schema.errors(load(PROTOCOL, "examples", "request.json"), REQUEST))
        self.assertEqual([], schema.errors(load(PROTOCOL, "examples", "response.json"), RESPONSE))
        self.assertEqual([], schema.errors(load(PROTOCOL, "examples", "error.json"), ERROR))
        self.assertEqual([], schema.errors(FIXTURE, REQUEST))
        for msg in FIXTURE["messages"]:
            self.assertEqual([], schema.errors(msg["data"], PRINTERS), msg["id"])

    def test_invalid_documents_are_refused(self):
        for item in invalid_requests():
            self.assertNotEqual([], schema.errors(item, REQUEST), item)
        for item in invalid_data():
            self.assertNotEqual([], schema.errors(item, PRINTERS), item)

    @unittest.skipIf(jsonschema is None, "the jsonschema package is not installed")
    def test_the_subset_validator_agrees_with_jsonschema(self):
        checker = jsonschema.FormatChecker()
        if "date-time" not in checker.checkers:
            self.skipTest("jsonschema without its date-time format checker (requirements-ci.txt installs it)")
        pairs = [(REQUEST, d) for d in [load(PROTOCOL, "examples", "request.json"), FIXTURE] + invalid_requests()]
        pairs += [(PRINTERS, m["data"]) for m in FIXTURE["messages"]] + [(PRINTERS, d) for d in invalid_data()]
        pairs += [(RESPONSE, load(PROTOCOL, "examples", "response.json")), (ERROR, load(PROTOCOL, "examples", "error.json"))]
        for document_schema, document in pairs:
            cls = jsonschema.validators.validator_for(document_schema)
            cls.check_schema(document_schema)
            theirs = not list(cls(document_schema, format_checker=checker).iter_errors(document))
            ours = not schema.errors(document, document_schema)
            self.assertEqual(theirs, ours, json.dumps(document)[:200])


class MockOrderTest(unittest.TestCase):
    """The mock School OS's answers, in the protocol's order of checks."""

    def setUp(self):
        self.sos = SosMock({"core.printers/dev": TOKEN})

    def post(self, body, path="/api/integration/v1/core.printers/dev", token=TOKEN):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        return self.sos.handle(path, token, raw, len(raw))

    def test_the_order(self):
        good = load(PROTOCOL, "examples", "request.json")
        self.assertEqual(404, self.post(good, "/api/integration/v1/core.printers/other")[0])
        self.assertEqual(404, self.post(good, path="/api/integration/v1/core.entry_system/dev", token=None)[0])
        self.assertEqual(401, self.post(good, token=None)[0])
        self.assertEqual(403, self.post(good, token="wrong")[0])
        self.sos.max_bytes = 10
        self.assertEqual(413, self.post(good)[0])
        self.sos.max_bytes = 1048576
        self.assertEqual(400, self.post(b"{")[0])
        self.assertEqual(400, self.post({"version": "1.0", "messages": []})[0])
        self.assertEqual(400, self.post(dict(good, version="2.0"))[0])
        self.assertEqual(400, self.post(dict(good, version="1.1"))[0])
        status, answer, _ = self.post(good)
        self.assertEqual((200, "accepted"), (status, answer["results"][0]["outcome"]))
        self.assertEqual([], schema.errors(answer, RESPONSE))
        self.assertEqual("duplicate", self.post(good)[1]["results"][0]["outcome"])

    def test_per_message_outcomes(self):
        good = load(PROTOCOL, "examples", "request.json")
        bad = copy.deepcopy(good["messages"][0])
        bad["id"] = "bad-1"
        bad["data"]["unit"] = "sheets"
        future = copy.deepcopy(good["messages"][0])
        future["id"] = "future-1"
        future["occurred_at"] = "2099-01-01T00:00:00+00:00"
        _, answer, _ = self.post({"version": "1.0", "messages": [bad, future, good["messages"][0]]})
        self.assertEqual(["permanent", "permanent", "accepted"], [r["outcome"] for r in answer["results"]])
        self.assertIn("unit", answer["results"][0]["reason"])
        self.assertIn("future", answer["results"][1]["reason"])


def openssl():
    return shutil.which("openssl")


@unittest.skipIf(openssl() is None, "openssl is not installed")
class HttpsTest(AdapterTest):
    """The adapter against the mock School OS over HTTPS, with a throwaway test CA (as a developer host gives one)."""

    def setUp(self):
        AdapterTest.setUp(self)
        from example_push import config
        config.ALLOW_HTTP = False
        ca, cert, key = test_ca.make(os.path.join(self.tmp, "ca"))
        self.https = SosMock({"core.printers/dev": TOKEN}, cert=cert, key=key).start()
        self.addCleanup(self.https.stop)
        self.ca = ca
        self.env(SOS_URL=self.https.url.replace("127.0.0.1", "localhost"))

    def test_https_with_the_test_ca(self):
        self.env(SOS_CA_FILE=self.ca)
        code, out, _ = self.run_cli()
        self.assertEqual(0, code)
        self.assertIn("accepted 3", out)
        self.assertEqual(3, len(self.https.accepted))

    def test_an_untrusted_certificate_is_refused(self):
        code, _, err = self.run_cli()
        self.assertEqual(1, code)
        self.assertIn("certificate is not trusted", err)
        self.assertEqual(3, len(self.spool()))
        self.assertEqual([], self.https.requests)


if __name__ == "__main__":
    unittest.main()
