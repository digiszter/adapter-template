# The sos-adapter trial: install, update, rollback

`tests/trial/host_trial.py` installs this adapter with [`sos-adapter`](https://github.com/digiszter/sos-adapter) on a
real systemd host as root, updates it, rolls it back and uninstalls it, and checks after every step what School OS (the
mock receiver over HTTPS) received. CI runs it on its runner on every pull request (`ci.yml`, `host-trial`). It writes
into the system: run it only on a throwaway machine, a test VM or a systemd container.

## On a systemd container

```sh
cat > Dockerfile.trial <<'DOCKERFILE'
FROM ubuntu:24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      systemd systemd-sysv python3 openssl openssh-client ca-certificates git && rm -rf /var/lib/apt/lists/*
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
DOCKERFILE
docker build -t adapter-trial -f Dockerfile.trial .
docker run -d --name adapter-trial --privileged --cgroupns=host -v /sys/fs/cgroup:/sys/fs/cgroup:rw \
  --tmpfs /run --tmpfs /run/lock adapter-trial
docker exec adapter-trial mkdir /src && docker cp . adapter-trial:/src/
docker exec adapter-trial python3 -B /src/tests/trial/host_trial.py                     # local releases
docker exec adapter-trial python3 -B /src/tests/trial/host_trial.py --released 0.1.0 0.1.1   # published ones
docker rm -f adapter-trial
```

Each run needs a fresh container (the trial leaves its installation in place).

## What it does

1. **The CLI**: the release pinned in `tests/trial/sos-adapter.lock`, from its GitHub release; its archive must have
   the pinned digest and its `SHA256SUMS` a good signature of `release@sos-adapter`
   (`tests/trial/sos-adapter.allowed_signers`) before anything of it runs.
2. **The adapter's two releases**: by default built from the checkout as `VERSION` and the next patch, signed with a
   key made for the trial and served by a fake GitHub on 127.0.0.1; with `--released A B` this repository's published
   releases, checked against `allowed_signers`.
3. **The mocks**: School OS over HTTPS on 127.0.0.1:8443 (a throwaway CA, the binding `core.printers/dev`), the print
   server on 127.0.0.1:8081 (a new measurement every minute).
4. **Bootstrap**: the trust anchors in `/etc/sos-adapter/trust/`, the host's deployment manifest, `sos-adapter self
   install`.
5. **Install A**: the settings file is made from `example-push.env.example`, `validate` names the empty secrets, the
   timer waits; the settings filled in, `install` again starts it. A run: School OS accepts every measurement; the
   adapter ran as a dynamic user.
6. **Update to B**: the manifest pins B, `update check` (exit 3: pending), `update plan`, `update apply`; a run of B
   sends the new measurements, the state is kept.
7. **Roll back to A**: `rollback`; a run of A; School OS holds every measurement exactly once.
8. **Uninstall**: the units and the program go, the settings and the state stay.

## A run with local releases

On a systemd container as above (Ubuntu 24.04, sos-adapter 0.2.1), `host_trial.py` without options, 2 min 7 s. The
adapter's digests are those of the trial's own builds.

```text

== the CLI: sos-adapter 0.2.1 from its GitHub release, checked against the pinned digest and its release key
ok: the sos-adapter 0.2.1 archive has the pinned digest
Good "file" signature for release@sos-adapter with ED25519 key SHA256:X/iRcqsb2W3HGsL0Y1PR1R3KP2qTeZqypnzULRplLvM
sos-adapter-0.2.1.tar.gz: OK

== the adapter: this checkout as 0.1.0 and 0.1.1, signed with a trial key, on a fake GitHub (http://127.0.0.1:41573)

== the mocks: School OS over HTTPS on 127.0.0.1:8443 (a test CA), the print server on 127.0.0.1:8081
vendor mock on http://127.0.0.1:8081 (live: True)
School OS mock on https://127.0.0.1:8443, bound: core.printers/dev

== bootstrap: the trust anchors (placed by the operator), the host's manifest, sos-adapter self install
$ cat /srv/sos-deployment/hosts/example-host.yaml
schema: sos-adapter/deployment/v1
host: example-host
cli:
  repository: digiszter/sos-adapter
  version: 0.2.1
  digest: sha256:da65426faca27d9daff1782b018e693ca24cf7ed0274c2f30a44e732c430bfcc
instances:
  printers:
    adapter: example.printers
    binding: core.printers/dev
    repository: digiszter/adapter-template
    version: 0.1.0
    digest: sha256:f60b2073686b96635cb8f353546bb38bcfdcf2bdea2e767fe9b06f94bd0e9019
$ /usr/bin/python3 /tmp/adapter-host-trial-j8__qqxo/cli/sos-adapter-0.2.1/sos-adapter self install --host example-host --deployment /srv/sos-deployment/hosts/example-host.yaml --from /tmp/adapter-host-trial-j8__qqxo/release --api http://127.0.0.1:41573  (exit 0)
enabled the automatic update timer (sos-adapter-update.timer); the manifest's `updates` decides what it applies
sos-adapter 0.2.1 is installed (/usr/local/sbin/sos-adapter -> /opt/sos-adapter/cli/current/sos-adapter)
$ /usr/local/sbin/sos-adapter --version  (exit 0)
sos-adapter 0.2.1
ok: the installed CLI is the pinned one
$ /usr/local/sbin/sos-adapter list  (exit 0)
host example-host (/srv/sos-deployment/hosts/example-host.yaml)
sos-adapter: pinned 0.2.1, installed 0.2.1
updates: manual; last automatic run never
printers     example.printers                     pinned 0.1.0     installed -         not installed  (binding core.printers/dev)

== install 0.1.0: the settings are made from the example, the units wait for them
$ /usr/local/sbin/sos-adapter printers update plan  (exit 0)
instance:  printers (example.printers) on host example-host
version:   none -> 0.1.0 (sha256:f60b2073686b96635cb8f353546bb38bcfdcf2bdea2e767fe9b06f94bd0e9019)
release:   digiszter/adapter-template v0.1.0: signed by release@adapter-template, digest verified, adapter.yaml valid
state:     installed format none; 0.1.0 reads [1], writes 1
config:    /etc/sos-adapter/instances/printers/env will be made from example-push.env.example (then fill it in)
unit:      sos-printers_example-push.service new
unit:      sos-printers_example-push.timer new
steps:     stop the timers, wait for a running collection (up to 300 s), stop the services, switch to 0.1.0, reload systemd, put the units back as they were, check them
$ /usr/local/sbin/sos-adapter printers install  (exit 0)
switching printers: none -> 0.1.0
example.printers 0.1.0 is the active version (it was: none)
the settings were made from the package's example: /etc/sos-adapter/instances/printers/env: SOS_TOKEN is empty; /etc/sos-adapter/instances/printers/env: EXAMPLE_API_KEY is empty; fill it in, then: sos-adapter printers install
ok: the settings file is root 0600
ok: the timer waits for the settings
$ /usr/local/sbin/sos-adapter printers validate  (exit 1)
PROBLEM: /etc/sos-adapter/instances/printers/env: SOS_TOKEN is empty
PROBLEM: /etc/sos-adapter/instances/printers/env: EXAMPLE_API_KEY is empty
printers: 2 problem(s)

== the settings: School OS's address, the binding's instance and token, the test CA, the print server
(/etc/sos-adapter/instances/printers/env: SOS_URL, SOS_INSTANCE, SOS_TOKEN, SOS_CA_FILE, EXAMPLE_URL, EXAMPLE_API_KEY)
$ /usr/local/sbin/sos-adapter printers install  (exit 0)
example.printers 0.1.0 is installed already
$ /usr/local/sbin/sos-adapter printers validate  (exit 0)
printers: valid
ok: the timer runs
$ systemctl start sos-printers_example-push.service  (exit 0)

status.json: version 0.1.0, read 3, spooled 3, sent {'accepted': 3, 'duplicate': 0, 'refused': 0}, spool 0, failed 0, alerts []
ok: a run of 0.1.0 sent every measurement
ok: School OS accepted 3 measurements
ok: the mock School OS holds 3 messages
ok: the adapter ran as a dynamic user (uid 62762), not as root
$ /usr/local/sbin/sos-adapter printers status  (exit 0)
instance:  printers (example.printers, binding core.printers/dev)
pinned:    digiszter/adapter-template 0.1.0 (sha256:f60b2073686b96635cb8f353546bb38bcfdcf2bdea2e767fe9b06f94bd0e9019)
installed: 0.1.0
previous:  -
releases:  0.1.0
state:     format 1
config:    /etc/sos-adapter/instances/printers/env (mode 600)
unit:      sos-printers_example-push.service        static, inactive
unit:      sos-printers_example-push.timer          enabled, active

== update to 0.1.1: plan, apply; the state is kept
$ cat /srv/sos-deployment/hosts/example-host.yaml
schema: sos-adapter/deployment/v1
host: example-host
cli:
  repository: digiszter/sos-adapter
  version: 0.2.1
  digest: sha256:da65426faca27d9daff1782b018e693ca24cf7ed0274c2f30a44e732c430bfcc
instances:
  printers:
    adapter: example.printers
    binding: core.printers/dev
    repository: digiszter/adapter-template
    version: 0.1.1
    digest: sha256:058d30e2dd996cf6102778de306cd89d3309a91ec8c295c85f9ea1fa91725e04
$ /usr/local/sbin/sos-adapter printers update check  (exit 3)
printers: installed 0.1.0, pinned 0.1.1 -> an update is pending (sos-adapter printers update plan)
release:   digiszter/adapter-template v0.1.1: signed, the pinned digest is in its SHA256SUMS
$ /usr/local/sbin/sos-adapter printers update plan  (exit 0)
instance:  printers (example.printers) on host example-host
version:   0.1.0 -> 0.1.1 (sha256:058d30e2dd996cf6102778de306cd89d3309a91ec8c295c85f9ea1fa91725e04)
release:   digiszter/adapter-template v0.1.1: signed by release@adapter-template, digest verified, adapter.yaml valid
state:     installed format 1; 0.1.1 reads [1], writes 1
rollback:  to 0.1.0 possible (automatic if the switch fails)
config:    /etc/sos-adapter/instances/printers/env: complete
unit:      sos-printers_example-push.service unchanged
unit:      sos-printers_example-push.timer unchanged
steps:     stop the timers, wait for a running collection (up to 300 s), stop the services, switch to 0.1.1, reload systemd, put the units back as they were, check them
$ /usr/local/sbin/sos-adapter printers update apply  (exit 0)
switching printers: 0.1.0 -> 0.1.1
example.printers 0.1.1 is the active version (it was: 0.1.0)
ok: 0.1.1 is active
$ systemctl start sos-printers_example-push.service  (exit 0)

status.json: version 0.1.1, read 3, spooled 3, sent {'accepted': 3, 'duplicate': 0, 'refused': 0}, spool 0, failed 0, alerts []
ok: a run of 0.1.1 sent the new measurements
ok: 0.1.1 sent 3 new measurements
ok: the mock School OS holds 6 messages

== roll back to 0.1.0; the state is kept
$ /usr/local/sbin/sos-adapter printers rollback  (exit 0)
printers 0.1.0 is the active version (it was: 0.1.1)
ok: 0.1.0 is active again
$ systemctl start sos-printers_example-push.service  (exit 0)

status.json: version 0.1.0, read 3, spooled 3, sent {'accepted': 3, 'duplicate': 0, 'refused': 0}, spool 0, failed 0, alerts []
ok: a run of 0.1.0 after the rollback
ok: 0.1.0 sent 3 new measurements
ok: School OS holds 9 measurements, none twice
$ /usr/local/sbin/sos-adapter printers status  (exit 0)
instance:  printers (example.printers, binding core.printers/dev)
pinned:    digiszter/adapter-template 0.1.1 (sha256:058d30e2dd996cf6102778de306cd89d3309a91ec8c295c85f9ea1fa91725e04)
installed: 0.1.0  (differs from the pin)
previous:  0.1.1
releases:  0.1.0 0.1.1
state:     format 1
config:    /etc/sos-adapter/instances/printers/env (mode 600)
unit:      sos-printers_example-push.service        static, inactive
unit:      sos-printers_example-push.timer          enabled, active
$ /usr/local/sbin/sos-adapter printers logs -n 8  (exit 0)
Dec 02 12:20:01 64bfefdd27fa systemd[1]: Finished sos-printers_example-push.service - example-push printers: push the print counters to School OS.
Dec 02 12:20:02 64bfefdd27fa systemd[1]: sos-printers_example-push.timer: Deactivated successfully.
Dec 02 12:20:02 64bfefdd27fa systemd[1]: Stopped sos-printers_example-push.timer - example-push printers: a run every fifteen minutes.
Dec 02 12:20:02 64bfefdd27fa systemd[1]: Started sos-printers_example-push.timer - example-push printers: a run every fifteen minutes.
Dec 02 12:21:00 64bfefdd27fa systemd[1]: Starting sos-printers_example-push.service - example-push printers: push the print counters to School OS...
Dec 02 12:21:01 64bfefdd27fa python3[372]: read 3, spooled 3, accepted 3, duplicate 0, refused 0; spool 0, failed 0
Dec 02 12:21:01 64bfefdd27fa systemd[1]: sos-printers_example-push.service: Deactivated successfully.
Dec 02 12:21:01 64bfefdd27fa systemd[1]: Finished sos-printers_example-push.service - example-push printers: push the print counters to School OS.

== uninstall: the units go, the settings and the state stay
$ /usr/local/sbin/sos-adapter printers uninstall  (exit 0)
printers uninstalled: the units and the program are removed
kept: /etc/sos-adapter/instances/printers/env (remove it by hand when it is no longer needed)
kept: /var/lib/sos-adapter-printers (remove it by hand when it is no longer needed)
kept: /var/lib/sos-adapter/instances/printers.json (remove it by hand when it is no longer needed)
ok: the units are removed
ok: the settings and the state stay

HOST TRIAL PASSED
```
