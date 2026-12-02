"""The committed host fixture (tests/fixtures/host-fixture.json) is exactly the request the adapter sends for the
synthetic vendor data: School OS's receiver tests, a developer host or another implementation of the adapter can take
it as the reference of what reaches the host. UPDATE_HOST_FIXTURE=1 rewrites it."""

import json
import os
import unittest

from helpers import HERE, AdapterTest

FIXTURE = os.path.join(HERE, "fixtures", "host-fixture.json")


class HostFixtureTest(AdapterTest):
    def test_the_fixture_is_what_the_adapter_sends(self):
        sent = []
        original = self.sos.handle

        def record(path, token, body, length, fault=None):
            sent.append(json.loads(body.decode("utf-8")))
            return original(path, token, body, length, fault)
        self.sos.handle = record
        self.assertEqual(0, self.run_cli()[0])
        self.assertEqual(1, len(sent))
        request = sent[0]
        if os.environ.get("UPDATE_HOST_FIXTURE") == "1":
            with open(FIXTURE, "w", encoding="utf-8") as handle:
                json.dump(request, handle, indent=2, ensure_ascii=False, sort_keys=True)
                handle.write("\n")
        with open(FIXTURE, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), request)


if __name__ == "__main__":
    unittest.main()
