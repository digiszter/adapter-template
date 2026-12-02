#!/usr/bin/env python3
"""The host trial: this adapter installed, updated and rolled back by sos-adapter on a real systemd host, as root.

    sudo python3 tests/trial/host_trial.py                       local releases (CI)
    sudo python3 tests/trial/host_trial.py --released A B        the published releases A and B of this repository

Only for a throwaway machine (the CI runner, a test VM or a systemd container): it installs into /opt/sos-adapter,
/etc/sos-adapter, /usr/local/sbin, /etc/systemd/system and /var/lib, and leaves them there.

The CLI is the pinned sos-adapter release (tests/trial/sos-adapter.lock), downloaded from its public GitHub release
and checked against the pinned digest and its release key before anything runs. The adapter's releases:
  local       built from this checkout as its VERSION and as the next patch version, signed with a key made for the
              trial and served by a fake GitHub on 127.0.0.1; nothing leaves the machine but the CLI's download
  --released  the repository's own published releases A and B, from GitHub, checked against allowed_signers (the
              release key's public half in this repository) and the digests in their signed SHA256SUMS

School OS is the mock receiver over HTTPS on 127.0.0.1:8443 with a test CA, the print server the mock vendor on
127.0.0.1:8081 (a new measurement every minute). The trial: bootstrap, install (the settings from the example, the
units waiting for them), fill in the settings, a run (School OS receives the measurements; the adapter runs as a
dynamic user), update to B (the state is kept), a run of B, roll back to A, a run of A, uninstall (the settings and the
state stay). Every command and its output is printed (docs/sos-adapter-trial.md shows a run).
"""

import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "tools"))
sys.path.insert(0, HERE)
import test_ca  # noqa: E402
from sos_adapter import download as download_cli, fetch, lock, sha256, verify  # noqa: E402

REPOSITORY = "digiszter/adapter-template"
NAME = "example-push"
ADAPTER = "example.printers"
HOST, INSTANCE, BINDING = "example-host", "printers", "core.printers/dev"
DEPLOYMENT = "/srv/sos-deployment/hosts/%s.yaml" % HOST
ENV = "/etc/sos-adapter/instances/%s/env" % INSTANCE
STATE = "/var/lib/sos-adapter-%s" % INSTANCE
SBIN = "/usr/local/sbin/sos-adapter"
SERVICE, TIMER = "sos-%s_%s.service" % (INSTANCE, NAME), "sos-%s_%s.timer" % (INSTANCE, NAME)
TRIAL = "/etc/sos-adapter-trial"     # the trial's CA and the mocks' files: readable by the adapter's dynamic user
TOKEN, VENDOR_KEY = "synthetic-trial-token", "synthetic-vendor-key"


def step(text):
    print("\n== " + text, flush=True)


def run(*argv, expect=0, quiet=False):
    done = subprocess.run(list(argv), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    if not quiet:
        print("$ %s  (exit %d)\n%s" % (" ".join(argv), done.returncode, done.stdout.rstrip()), flush=True)
    if expect is not None and done.returncode != expect:
        raise SystemExit("FAILED: %s: exit %d, expected %d" % (" ".join(argv), done.returncode, expect))
    return done.stdout


def check(condition, text):
    if not condition:
        raise SystemExit("FAILED: " + text)
    print("ok: " + text, flush=True)


# --- local releases ---------------------------------------------------------------------------------------------------

class FakeGitHub:
    """GitHub's release API on the loopback, the calls sos-adapter makes: releases/tags/v<V>, releases/assets/<id>."""

    def __init__(self):
        self.releases, self.assets = {}, {}
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                match = re.match(r"^/repos/([^/]+/[^/]+)/releases/tags/v([0-9.]+)$", self.path)
                if match and match.groups() in fake.releases:
                    return self.send(200, json.dumps(fake.releases[match.groups()]).encode(), "application/json")
                match = re.match(r"^/repos/[^/]+/[^/]+/releases/assets/([0-9]+)$", self.path)
                if match and int(match.group(1)) in fake.assets:
                    with open(fake.assets[int(match.group(1))], "rb") as handle:
                        return self.send(200, handle.read(), "application/octet-stream")
                return self.send(404, b'{"message": "Not Found"}', "application/json")

            def send(self, code, body, kind):
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def publish(self, repository, version, directory):
        assets = []
        for name in sorted(os.listdir(directory)):
            asset_id = len(self.assets) + 1
            self.assets[asset_id] = os.path.join(directory, name)
            assets.append({"id": asset_id, "name": name, "digest": sha256(os.path.join(directory, name))})
        self.releases[(repository, version)] = {"tag_name": "v" + version, "draft": False, "prerelease": False,
                                                "published_at": "2026-01-01T00:00:00Z", "assets": assets}

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def build(out, version, key):
    """This checkout's package as `version` (what ./ci.sh dist builds, with the version in its four places), signed."""
    current = open(os.path.join(REPO, "VERSION")).read().strip()
    with open(os.path.join(REPO, "adapter.yaml")) as handle:
        manifest = handle.read()
    files = re.findall(r"^  - path: (.*)$", manifest, re.M)
    os.makedirs(out)
    archive = os.path.join(out, "%s-%s.tar.gz" % (NAME, version))
    with tarfile.open(archive, "w:gz") as tar:
        for rel in ["adapter.yaml"] + files:
            with open(os.path.join(REPO, rel), "rb") as handle:
                data = handle.read()
            if rel in ("adapter.yaml", "example_push/__init__.py", "CHANGELOG.md"):
                text = data.decode("utf-8")
                if rel == "CHANGELOG.md":
                    text = text.replace("\n## %s " % current, "\n## %s — trial build\n\n- A trial build.\n\n## %s "
                                        % (version, current), 1) if version != current else text
                else:
                    text = text.replace("version: %s\n" % current, "version: %s\n" % version) \
                        .replace("%s %s\n" % (NAME, current), "%s %s\n" % (NAME, version)) \
                        .replace('VERSION = "%s"' % current, 'VERSION = "%s"' % version)
                data = text.encode("utf-8")
            info = tarfile.TarInfo("%s-%s/%s" % (NAME, version, rel))
            info.size = len(data)
            info.mode = 0o755 if os.access(os.path.join(REPO, rel), os.X_OK) else 0o644
            info.mtime = 946684800
            tar.addfile(info, io.BytesIO(data))
    with open(os.path.join(out, "SHA256SUMS"), "w") as handle:
        handle.write("%s  %s\n" % (sha256(archive)[7:], os.path.basename(archive)))
    subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", key, "-n", "file", os.path.join(out, "SHA256SUMS")],
                   check=True)
    return {"version": version, "digest": sha256(archive)}


def local_releases(work, github):
    current = open(os.path.join(REPO, "VERSION")).read().strip()
    major, minor, patch = current.split(".")
    following = "%s.%s.%d" % (major, minor, int(patch) + 1)
    key = os.path.join(work, "trial-release-key")
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "release@adapter-template", "-f", key],
                   check=True)
    with open(key + ".pub") as handle:
        allowed = 'release@adapter-template namespaces="file" %s\n' % " ".join(handle.read().split()[:2])
    releases = []
    for version in (current, following):
        out = os.path.join(work, "release-" + version)
        releases.append(build(out, version, key))
        github.publish(REPOSITORY, version, out)
    return allowed, releases


def published_releases(work, versions):
    """The repository's own releases from GitHub (public: no token), checked like sos-adapter checks them."""
    allowed = open(os.path.join(REPO, "allowed_signers")).read()
    releases = []
    for version in versions:
        out = os.path.join(work, "published-" + version)
        os.makedirs(out)
        base = "https://github.com/%s/releases/download/v%s/" % (REPOSITORY, version)
        for name in ("SHA256SUMS", "SHA256SUMS.sig", "%s-%s.tar.gz" % (NAME, version)):
            fetch(base + name, os.path.join(out, name))
        verify(out, os.path.join(REPO, "allowed_signers"), "release@adapter-template")
        releases.append({"version": version, "digest": sha256(os.path.join(out, "%s-%s.tar.gz" % (NAME, version)))})
    return allowed, releases


# --- the trial ------------------------------------------------------------------------------------------------------

def write_manifest(cli, adapter):
    lines = ["schema: sos-adapter/deployment/v1", "host: " + HOST, "cli:", "  repository: %s" % cli["repository"],
             "  version: %s" % cli["version"], "  digest: %s" % cli["digest"], "instances:", "  %s:" % INSTANCE,
             "    adapter: " + ADAPTER, "    binding: " + BINDING, "    repository: " + REPOSITORY,
             "    version: %s" % adapter["version"], "    digest: %s" % adapter["digest"]]
    os.makedirs(os.path.dirname(DEPLOYMENT), exist_ok=True)
    with open(DEPLOYMENT, "w") as handle:
        handle.write("\n".join(lines) + "\n")
    print("$ cat %s\n%s" % (DEPLOYMENT, "\n".join(lines)), flush=True)


def active(unit):
    return subprocess.run(["systemctl", "is-active", unit], stdout=subprocess.PIPE, universal_newlines=True).stdout.strip()


def current():
    return os.path.basename(os.readlink("/opt/sos-adapter/adapters/%s/current" % INSTANCE))


def status():
    with open(os.path.join(STATE, "status.json")) as handle:
        return json.load(handle)


def received():
    path = os.path.join(TRIAL, "received.jsonl")
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        return [json.loads(line)["message"] for line in handle]


def start_run(text):
    """One run of the service (what the timer starts), waited for: its status.json. The timer may have started a run
    of its own just before (on a host booted long ago its OnBootSec is already over), so what School OS received is
    counted at the mock, not in the last run's status."""
    run("systemctl", "start", SERVICE)
    out = status()
    print("status.json: version %s, read %d, spooled %d, sent %s, spool %d, failed %d, alerts %s"
          % (out["version"], out["read"], out["spooled"], out["sent"], out["spool"], out["failed"], out["alerts"]))
    check(out["alerts"] == [] and out["spool"] == 0, text)
    return out


def next_minute():
    """The mock vendor measures once a minute: wait for a new measurement."""
    time.sleep(61 - time.time() % 60)


def trial(work, released):
    step("the CLI: sos-adapter %s from its GitHub release, checked against the pinned digest and its release key"
         % lock()["version"])
    cli = download_cli(work)
    github = None
    if released:
        step("the adapter: the published releases %s of %s, checked against allowed_signers" % (" and ".join(released),
                                                                                             REPOSITORY))
        allowed, releases = published_releases(work, released)
    else:
        github = FakeGitHub()
        allowed, releases = local_releases(work, github)
        step("the adapter: this checkout as %s and %s, signed with a trial key, on a fake GitHub (%s)"
             % (releases[0]["version"], releases[1]["version"], github.url))
    a, b = releases

    step("the mocks: School OS over HTTPS on 127.0.0.1:8443 (a test CA), the print server on 127.0.0.1:8081")
    os.makedirs(TRIAL, mode=0o755, exist_ok=True)
    ca, cert, key = test_ca.make(os.path.join(TRIAL, "tls"))
    os.chmod(os.path.join(TRIAL, "tls"), 0o755)
    os.chmod(ca, 0o644)
    with open(os.path.join(TRIAL, "token"), "w") as handle:
        handle.write(TOKEN)
    mocks = [subprocess.Popen([sys.executable, os.path.join(REPO, "mock", "sos_mock.py"), "--port", "8443",
                               "--cert", cert, "--key", key, "--binding", "%s=%s" % (BINDING, os.path.join(TRIAL, "token")),
                               "--received", os.path.join(TRIAL, "received.jsonl")]),
             subprocess.Popen([sys.executable, os.path.join(REPO, "mock", "vendor_mock.py"), "--port", "8081", "--live",
                               "--key", VENDOR_KEY])]
    try:
        time.sleep(1)
        steps(cli, allowed, a, b, ca, github)
    finally:
        for process in mocks:
            process.terminate()
            process.wait()


def steps(cli, allowed, a, b, ca, github):
    step("bootstrap: the trust anchors (placed by the operator), the host's manifest, sos-adapter self install")
    os.makedirs("/etc/sos-adapter/trust")
    shutil.copy(os.path.join(HERE, "sos-adapter.allowed_signers"),
                "/etc/sos-adapter/trust/digiszter__sos-adapter.allowed_signers")
    with open("/etc/sos-adapter/trust/%s.allowed_signers" % REPOSITORY.replace("/", "__"), "w") as handle:
        handle.write(allowed)
    write_manifest(cli, a)
    args = [sys.executable, cli["script"], "self", "install", "--host", HOST, "--deployment", DEPLOYMENT,
            "--from", cli["from"]]
    run(*(args + (["--api", github.url] if github else [])))
    check(run(SBIN, "--version").strip() == "sos-adapter %s" % cli["version"], "the installed CLI is the pinned one")
    run(SBIN, "list")

    step("install %s: the settings are made from the example, the units wait for them" % a["version"])
    run(SBIN, INSTANCE, "update", "plan")
    run(SBIN, INSTANCE, "install")
    check(os.stat(ENV).st_mode & 0o777 == 0o600, "the settings file is root 0600")
    check(active(TIMER) != "active", "the timer waits for the settings")
    run(SBIN, INSTANCE, "validate", expect=1)

    step("the settings: School OS's address, the binding's instance and token, the test CA, the print server")
    settings = ["SOS_URL=https://localhost:8443", "SOS_INSTANCE=dev", "SOS_TOKEN=" + TOKEN, "SOS_CA_FILE=" + ca,
                "EXAMPLE_URL=http://127.0.0.1:8081", "EXAMPLE_API_KEY=" + VENDOR_KEY]
    with open(ENV, "w") as handle:
        handle.write("\n".join(settings) + "\n")
    print("(%s: %s)" % (ENV, ", ".join(s.split("=")[0] for s in settings)))
    run(SBIN, INSTANCE, "install")
    run(SBIN, INSTANCE, "validate")
    check(active(TIMER) == "active", "the timer runs")
    out = start_run("a run of %s sent every measurement" % a["version"])
    check(out["version"] == a["version"], "the last run was %s's" % a["version"])
    check(len(received()) == 3, "the mock School OS holds 3 messages")
    owner = os.stat(os.path.realpath(STATE)).st_uid
    check(owner != 0, "the adapter ran as a dynamic user (uid %d), not as root" % owner)
    run(SBIN, INSTANCE, "status")

    step("update to %s: plan, apply; the state is kept" % b["version"])
    write_manifest(cli, b)
    run(SBIN, INSTANCE, "update", "check", expect=3)
    run(SBIN, INSTANCE, "update", "plan")
    run(SBIN, INSTANCE, "update", "apply")
    check(current() == b["version"], "%s is active" % b["version"])
    next_minute()
    out = start_run("a run of %s sent the new measurements" % b["version"])
    check(out["version"] == b["version"], "the last run was %s's" % b["version"])
    check(len(received()) == 6, "the mock School OS holds 6 messages: 3 new ones from %s" % b["version"])

    step("roll back to %s; the state is kept" % a["version"])
    run(SBIN, INSTANCE, "rollback")
    check(current() == a["version"], "%s is active again" % a["version"])
    next_minute()
    out = start_run("a run of %s after the rollback" % a["version"])
    check(out["version"] == a["version"], "the last run was %s's" % a["version"])
    check(len(set(m["id"] for m in received())) == 9, "School OS holds 9 measurements, none twice")
    run(SBIN, INSTANCE, "status")
    run(SBIN, INSTANCE, "logs", "-n", "8")

    step("uninstall: the units go, the settings and the state stay")
    run(SBIN, INSTANCE, "uninstall")
    check(not os.path.exists("/etc/systemd/system/" + SERVICE), "the units are removed")
    check(os.path.exists(ENV) and os.path.exists(os.path.join(STATE, "state.json")), "the settings and the state stay")


def main(args):
    released = None
    if args[:1] == ["--released"] and len(args) == 3:
        released = args[1:]
    elif args:
        raise SystemExit(__doc__.split("\n\n")[1])
    if os.geteuid() != 0:
        raise SystemExit("run it as root, on a throwaway host")
    if os.path.exists("/etc/sos-adapter") or os.path.exists("/opt/sos-adapter"):
        raise SystemExit("sos-adapter is installed here already: the trial needs a clean host")
    work = tempfile.mkdtemp(prefix="adapter-host-trial-")
    try:
        trial(work, released)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("\nHOST TRIAL PASSED")


if __name__ == "__main__":
    main(sys.argv[1:])
