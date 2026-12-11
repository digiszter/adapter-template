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
docker exec adapter-trial python3 -B /src/tests/trial/host_trial.py                       # local releases
docker exec adapter-trial python3 -B /src/tests/trial/host_trial.py --released 0.1.0 0.1.1   # two published ones
docker rm -f adapter-trial
```

Each run needs a fresh container (the trial leaves its installation in place).

**A read token for `--released`.** The trial reads the published releases through GitHub's API, as `sos-adapter` does:
a release (`releases/tags/X.Y.Z`, or `releases/tags/vX.Y.Z` of an earlier release), then its three files
(`releases/assets/<id>`). Anonymously that works only for a public repository, at 60 requests an hour per address (on
a shared address it may answer 403); a private repository answers 404. So for a private repository, or to lift the
limit, put a read token on the fresh container before the trial, where `sos-adapter` reads it too:
`/etc/sos-adapter/github-token`, root, mode 0600, the only file in `/etc/sos-adapter` (the trial refuses any other
trace of an installation). A fine-grained token with only this repository and *Contents: Read-only* is enough; pipe
it in, so it is neither in a command line nor in a file of the checkout:

```sh
docker exec -i adapter-trial sh -c 'install -d -m 755 /etc/sos-adapter && umask 077 && cat > /etc/sos-adapter/github-token' \
  < token-file          # or: gh auth token | docker exec -i adapter-trial sh -c '…'
docker exec adapter-trial python3 -B /src/tests/trial/host_trial.py --released 0.1.0 0.1.1
```

The trial sends the token only to GitHub's API (an asset's download is redirected to GitHub's storage without it) and
never prints it. Without `--released` it needs no token and refuses one: the local releases come from a fake GitHub on
the loopback (CI's run).

## What it does

1. **The CLI**: the release pinned in `tests/trial/sos-adapter.lock`, from its GitHub release; its archive must have
   the pinned digest and its `SHA256SUMS` a good signature of `release@sos-adapter`
   (`tests/trial/sos-adapter.allowed_signers`) before anything of it runs.
2. **The adapter's two releases**: by default built from the checkout as 0.1.0 and 0.1.1 (`tools/package.py`, the
   release's own recipe), signed with a key made for the trial and served by a fake GitHub on 127.0.0.1; with
   `--released A B` this repository's published releases through GitHub's API (with the read token in
   `/etc/sos-adapter/github-token`, if there is one), checked against `allowed_signers`.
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

