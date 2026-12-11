#!/usr/bin/env python3
"""The host integration trial: this checkout's adapter against a real School OS, the developer host that `bin/dev up`
started from the released School OS development image of dev/host.lock (.github/workflows/host-integration.yml runs it
on CI's runner; locally the same two commands).

    bin/dev up && python3 tests/trial/host_integration.py

1. The host serves the adapter's function in a compatible version (its contracts' versions.json: the same major, at
   least the adapter's minor), and its published contracts validate as protocol/ records them (`bin/dev contracts`,
   tools/contracts.py compare).
2. A run of the adapter (the mock vendor in this process, live) sends every reading over HTTPS to the binding the host
   hands out (core.printers/dev, its CA and synthetic token in .dev/): every message `accepted`, the spool empty, no
   alert.
3. The committed host fixture twice: the second answer is `duplicate` for every id (a resend is never a second event).

Nothing is installed; the adapter's state is a temporary directory. Exit code 0: passed; 1: failed; 3: no compatible
host (the developer host was never started, is stopped or does not answer, or it does not serve the function in a
compatible version): no pass."""

import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "mock"))
sys.path.insert(0, REPO)
from example_push import FUNCTION, FUNCTION_VERSION, NAME  # noqa: E402
from vendor_mock import VendorMock  # noqa: E402

DEV = os.path.join(REPO, ".dev")
INSTANCE = "dev"
URL = "https://localhost:%s" % os.environ.get("DEV_HOST_PORT_HTTPS", "8443")
CA = os.path.join(DEV, "ca.pem")
TOKEN = os.path.join(DEV, "credentials", "%s.%s.token" % (FUNCTION, INSTANCE))
VENDOR_KEY = "synthetic-vendor-key"


class Unavailable(Exception):
    pass


def step(text):
    print("\n== " + text, flush=True)


def check(condition, text):
    if not condition:
        raise SystemExit("FAILED: " + text)
    print("ok: " + text, flush=True)


def run(argv, env=None, expect=0):
    done = subprocess.run(argv, cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          universal_newlines=True)
    print("$ %s  (exit %d)\n%s" % (" ".join(os.path.relpath(a, REPO) if a.startswith(REPO) else a for a in argv),
                                   done.returncode, done.stdout.rstrip()), flush=True)
    if expect is not None and done.returncode != expect:
        raise SystemExit("FAILED: exit %d, expected %d" % (done.returncode, expect))
    return done.stdout


def compatible():
    step("the host: %s %s served, its contracts as protocol/ records them" % (FUNCTION, FUNCTION_VERSION))
    if not (os.path.isfile(CA) and os.path.isfile(TOKEN)):
        raise Unavailable("no developer host: .dev/ca.pem and %s are missing (bin/dev up)" % os.path.relpath(TOKEN, REPO))
    answers()
    contracts = os.path.join(DEV, "contracts")
    shutil.rmtree(contracts, ignore_errors=True)
    run([os.path.join(REPO, "bin", "dev"), "contracts"])
    with open(os.path.join(contracts, "versions.json"), encoding="utf-8") as handle:
        versions = json.load(handle)
    served = [f["version"] for f in versions.get("core_functions", []) if f.get("id") == FUNCTION]
    print("School OS commit %s: integration contract %s, %s %s" % (
        versions.get("school_os_commit"), versions.get("integration_contract"), FUNCTION,
        ", ".join(served) or "not served"))
    major, minor = (int(p) for p in FUNCTION_VERSION.split("."))
    if not any(int(v.split(".")[0]) == major and int(v.split(".")[1]) >= minor for v in served):
        raise Unavailable("the host does not serve %s %s (it serves: %s)"
                          % (FUNCTION, FUNCTION_VERSION, ", ".join(served) or "none"))
    run([sys.executable, "-B", os.path.join(REPO, "tools", "contracts.py"), "compare", contracts])


def answers():
    """The developer host answers on its https endpoint (any HTTP status will do): .dev/ outlives a stopped host."""
    request = urllib.request.Request("%s/api/integration/v1/%s/%s" % (URL, FUNCTION, INSTANCE))
    try:
        urllib.request.urlopen(request, context=ssl.create_default_context(cafile=CA), timeout=10).close()
    except urllib.error.HTTPError:
        pass
    except (urllib.error.URLError, OSError) as error:
        raise Unavailable("the developer host does not answer at %s (%s): bin/dev up"
                          % (URL, getattr(error, "reason", error)))
    print("the developer host answers at %s" % URL, flush=True)


def post(body):
    request = urllib.request.Request("%s/api/integration/v1/%s/%s" % (URL, FUNCTION, INSTANCE), data=body, method="POST",
                                     headers={"Content-Type": "application/json", "X-Integration-Token": token()})
    context = ssl.create_default_context(cafile=CA)
    with urllib.request.urlopen(request, context=context, timeout=30) as answer:
        return json.load(answer)


def token():
    with open(TOKEN, encoding="utf-8") as handle:
        return handle.read().strip()


def adapter_run(state):
    step("a run of %s: the mock vendor's readings to %s/dev over HTTPS" % (NAME, FUNCTION))
    vendor = VendorMock(VENDOR_KEY, live=True).start()
    env = dict(os.environ, SOS_URL=URL, SOS_INSTANCE=INSTANCE, SOS_TOKEN=token(), SOS_CA_FILE=CA,
               EXAMPLE_URL=vendor.url, EXAMPLE_API_KEY=VENDOR_KEY, EXAMPLE_STATE_DIR=state)
    try:
        run([sys.executable, "-B", os.path.join(REPO, NAME + ".py")], env=env)
    finally:
        vendor.stop()
    out = json.loads(run([sys.executable, "-B", os.path.join(REPO, NAME + ".py"), "--status"], env=env))
    check(out["read"] > 0 and out["sent"]["accepted"] == out["spooled"] == out["read"],
          "School OS accepted every reading (%d)" % out["read"])
    check(out["spool"] == 0 and out["failed"] == 0 and out["alerts"] == [], "the spool is empty, nothing failed, no alert")


def resend():
    step("the host fixture twice: the second answer is duplicate for every id")
    with open(os.path.join(REPO, "tests", "fixtures", "host-fixture.json"), "rb") as handle:
        body = handle.read()
    ids = [m["id"] for m in json.loads(body.decode("utf-8"))["messages"]]
    for attempt, allowed in ((1, ("accepted", "duplicate")), (2, ("duplicate",))):
        answer = post(body)
        print("answer %d: %s" % (attempt, json.dumps(answer, sort_keys=True)), flush=True)
        check(answer.get("version", "").split(".")[0] == FUNCTION_VERSION.split(".")[0]
              and [r.get("id") for r in answer.get("results", [])] == ids
              and all(r.get("outcome") in allowed for r in answer["results"]),
              "answer %d: the contract's major, every id in order, %s" % (attempt, " or ".join(allowed)))


def main():
    state = tempfile.mkdtemp(prefix="host-integration-")
    try:
        compatible()
        adapter_run(state)
        resend()
    except Unavailable as reason:
        print("NO COMPATIBLE HOST: %s" % reason, flush=True)
        return 3
    finally:
        shutil.rmtree(state, ignore_errors=True)
    print("\nPASSED: %s against the School OS developer host" % NAME, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
