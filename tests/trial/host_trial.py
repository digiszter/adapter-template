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
  --released  the repository's own published releases A and B, through GitHub's API, checked against allowed_signers
              (the release key's public half in this repository) and the digests in their signed SHA256SUMS; with a
              read token in /etc/sos-adapter/github-token (root, 0600, the only file in /etc/sos-adapter, placed
              before the trial), which sos-adapter reads too, for a private repository (never printed)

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
import stat
import subprocess
import tarfile
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "tools"))
sys.path.insert(0, HERE)
import test_ca  # noqa: E402
from sos_adapter import download as download_cli, lock, sha256, verify  # noqa: E402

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
GITHUB_API = "https://api.github.com"
READ_TOKEN = "/etc/sos-adapter/github-token"   # sos-adapter's download token: --released only, placed by the operator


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


def api_get(url, accept, token):
    """A GET of GitHub's API, with the read token if there is one. It goes in an unredirected header: an asset's
    download is redirected to GitHub's storage, which gets no token. The token is never printed."""
    request = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "sos-adapter-host-trial",
                                                   "X-GitHub-Api-Version": "2022-11-28"})
    if token:
        request.add_unredirected_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        if token:
            hint = "not found, or the read token in %s cannot read it" % READ_TOKEN
        else:
            hint = "not found, or a private repository: it needs a read token in %s (docs/sos-adapter-trial.md)" \
                % READ_TOKEN
        raise SystemExit("FAILED: %s: HTTP %d: %s" % (url, exc.code, hint))


def published_releases(work, versions, token):
    """The repository's own releases through GitHub's API (with the read token, if any: a private repository needs
    one), checked like sos-adapter checks them."""
    allowed = open(os.path.join(REPO, "allowed_signers")).read()
    releases = []
    for version in versions:
        out = os.path.join(work, "published-" + version)
        os.makedirs(out)
        url = "%s/repos/%s/releases/tags/v%s" % (GITHUB_API, REPOSITORY, version)
        release = json.loads(api_get(url, "application/vnd.github+json", token).decode())
        assets = {asset["name"]: asset["id"] for asset in release.get("assets", [])}
        for name in ("SHA256SUMS", "SHA256SUMS.sig", "%s-%s.tar.gz" % (NAME, version)):
            if name not in assets:
                raise SystemExit("FAILED: the release v%s of %s has no %s" % (version, REPOSITORY, name))
            data = api_get("%s/repos/%s/releases/assets/%d" % (GITHUB_API, REPOSITORY, int(assets[name])),
                           "application/octet-stream", token)
            with open(os.path.join(out, name), "wb") as handle:
                handle.write(data)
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


def holds(before, text):
    """What the mock School OS holds after a run: at least the 3 measurements of a new minute on top of what it held
    before, each once. At least, not exactly: the timer may start a run of its own during the trial (on a host booted
    a minute or two before, its OnBootSec ends then), which reads the minute it runs in and sends that one too."""
    ids = [m["id"] for m in received()]
    check(len(ids) >= before + 3 and len(set(ids)) == len(ids),
          "the mock School OS holds %d messages, none twice: %s (it held %d)" % (len(ids), text, before))
    return len(ids)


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


def trial(work, released, token):
    step("the CLI: sos-adapter %s from its GitHub release, checked against the pinned digest and its release key"
         % lock()["version"])
    cli = download_cli(work)
    github = None
    if released:
        step("the adapter: the published releases %s of %s through GitHub's API (%s), checked against allowed_signers"
             % (" and ".join(released), REPOSITORY, "with the read token in " + READ_TOKEN if token else "anonymously"))
        allowed, releases = published_releases(work, released, token)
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
    held = holds(0, "the measurements of %s" % a["version"])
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
    held = holds(held, "the new measurements of %s" % b["version"])

    step("roll back to %s; the state is kept" % a["version"])
    run(SBIN, INSTANCE, "rollback")
    check(current() == a["version"], "%s is active again" % a["version"])
    next_minute()
    out = start_run("a run of %s after the rollback" % a["version"])
    check(out["version"] == a["version"], "the last run was %s's" % a["version"])
    holds(held, "the new measurements of %s after the rollback" % a["version"])
    run(SBIN, INSTANCE, "status")
    run(SBIN, INSTANCE, "logs", "-n", "8")

    step("uninstall: the units go, the settings and the state stay")
    run(SBIN, INSTANCE, "uninstall")
    check(not os.path.exists("/etc/systemd/system/" + SERVICE), "the units are removed")
    check(os.path.exists(ENV) and os.path.exists(os.path.join(STATE, "state.json")), "the settings and the state stay")


def clean_host(released):
    """No trace of an installation: no /opt/sos-adapter, no /etc/sos-adapter, but with --released the read token
    placed for it (/etc/sos-adapter/github-token, root, 0600, the only file there). Returns the token or None."""
    if not os.path.lexists("/etc/sos-adapter") and not os.path.lexists("/opt/sos-adapter"):
        return None
    if os.path.lexists("/opt/sos-adapter"):
        raise SystemExit("sos-adapter is installed here already: the trial needs a clean host")
    if not released:
        raise SystemExit("/etc/sos-adapter exists: the trial needs a clean host (a read token in %s is for --released "
                         "only)" % READ_TOKEN)
    folder = os.lstat("/etc/sos-adapter")
    if not stat.S_ISDIR(folder.st_mode) or folder.st_uid != 0 or folder.st_mode & 0o022 \
            or os.listdir("/etc/sos-adapter") != [os.path.basename(READ_TOKEN)]:
        raise SystemExit("/etc/sos-adapter: the trial needs a clean host, with at most the read token %s in it "
                         "(a root directory, not writable by others)" % READ_TOKEN)
    found = os.lstat(READ_TOKEN)
    if not stat.S_ISREG(found.st_mode) or found.st_uid != 0 or stat.S_IMODE(found.st_mode) != 0o600:
        raise SystemExit("%s: the read token must be a file of root with mode 0600" % READ_TOKEN)
    with open(READ_TOKEN) as handle:
        token = handle.read().strip()
    if not token:
        raise SystemExit("%s is empty" % READ_TOKEN)
    return token


def main(args):
    released = None
    if args[:1] == ["--released"] and len(args) == 3:
        released = args[1:]
    elif args:
        raise SystemExit(__doc__.split("\n\n")[1])
    if os.geteuid() != 0:
        raise SystemExit("run it as root, on a throwaway host")
    token = clean_host(released)
    work = tempfile.mkdtemp(prefix="adapter-host-trial-")
    try:
        trial(work, released, token)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("\nHOST TRIAL PASSED")


if __name__ == "__main__":
    main(sys.argv[1:])
