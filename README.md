# School OS adapter template

A template repository for an **external adapter** of School OS: a program on a machine next to a device or a vendor
system (a print server, an access control system, a controller) that reads it and pushes what it reads to School OS
over HTTPS, installed, updated and rolled back by [`sos-adapter`](https://github.com/digiszter/sos-adapter).

It holds a working reference adapter, `example-push`, written in Python (3.8+, standard library only): it reads the
page counters of a synthetic print accounting server and pushes them to School OS's `core.printers` function. Python is
the reference language only: an adapter may be written in any language, as long as it speaks the protocol
([protocol/README.md](protocol/README.md)) and is packaged for `sos-adapter` (`adapter.yaml`).

What is here:

| | |
|---|---|
| `example-push.py`, `example_push/` | the reference adapter: settings, the vendor client, the mapping, the spool, the protocol, the delivery |
| `protocol/` | the HTTPS protocol, language-neutral and versioned: its text, the JSON schemas, examples, their recorded authoritative versions |
| `mock/` | a mock School OS receiver (every answer of the protocol, fault injection) and a mock vendor API with synthetic data |
| `tests/` | unit, protocol and error-handling tests (no network beyond the loopback), the host fixture, the host trial |
| `adapter.yaml`, `units/`, `example-push.env.example` | the package for `sos-adapter`: manifest, systemd units, the settings' example |
| `ci.sh`, `.github/workflows/` | the one check (locally and in CI), the automatic signed release |
| `tools/` | the schema comparison (`contracts.py`), a throwaway test CA (`test_ca.py`), the renaming for a new adapter (`new_adapter.py`) |
| `docs/` | [making a new adapter](docs/new-adapter.md), [the sos-adapter trial](docs/sos-adapter-trial.md) |

## Quick start

```sh
./ci.sh                                   # the check: versions, schemas, tests (Python 3.8 or later, openssl for HTTPS)
python3 mock/vendor_mock.py --live &      # the synthetic print server on 127.0.0.1:8081
EXAMPLE_URL=http://127.0.0.1:8081 EXAMPLE_API_KEY=synthetic-vendor-key ./example-push.py --dry-run
```

`--dry-run` prints the messages a run would send. A whole run against the mock School OS over HTTPS:

```sh
python3 tools/test_ca.py /tmp/example-ca                  # ca.pem, cert.pem, key.pem for localhost
python3 mock/sos_mock.py --cert /tmp/example-ca/cert.pem --key /tmp/example-ca/key.pem &   # 127.0.0.1:8443, core.printers/dev
SOS_URL=https://localhost:8443 SOS_INSTANCE=dev SOS_TOKEN=synthetic-dev-token SOS_CA_FILE=/tmp/example-ca/ca.pem \
EXAMPLE_URL=http://127.0.0.1:8081 EXAMPLE_API_KEY=synthetic-vendor-key EXAMPLE_STATE_DIR=/tmp/example-state \
./example-push.py
```

The commands: a run (no option), `--flush` (send the spool only), `--dry-run`, `--check` (the settings and the vendor,
nothing written or sent), `--status`, `--version`. Exit codes: 0 done, 1 done with an alert, 2 a wrong setting, 3 another
run holds the lock.

### Against a School OS developer host

The School OS developer host is a local School OS with a synthetic school: a private container image, pinned by
digest in `dev/host.lock`, started by `bin/dev` (both from the developer host's release; Docker with Compose v2). An
account that may read the image's repository logs in to its registry once, with the GitHub CLI's own token:

```sh
gh auth refresh -h github.com -s read:packages
gh auth token | docker login ghcr.io -u "$(gh api user --jq .login)" --password-stdin
bin/dev up          # bin/dev status, logs, contracts, down, reset; bin/dev help
```

It binds `core.printers/dev` and serves the protocol at `https://localhost:8443/api/integration/v1/core.printers/dev`;
it writes its CA and the binding's synthetic token into `.dev/` (ignored by git):

```sh
SOS_URL=https://localhost:8443 SOS_INSTANCE=dev SOS_TOKEN="$(cat .dev/credentials/core.printers.dev.token)" \
SOS_CA_FILE=.dev/ca.pem EXAMPLE_URL=http://127.0.0.1:8081 EXAMPLE_API_KEY=synthetic-vendor-key \
EXAMPLE_STATE_DIR=/tmp/example-state ./example-push.py
```

`bin/dev contracts` puts the host's published contracts into `.dev/contracts/`; `tools/contracts.py compare
.dev/contracts` checks that this repository's schemas are the same contracts. Another function or instance is bound by
the host's own settings overlay (its documentation).

## School OS side

School OS takes the messages only through a binding of the function's instance: `adapters.core.printers.<instance>`
with `transport: https` and its own credential (two at a time while one is rotated). Its address, its instance and its
credential are the adapter's `SOS_URL`, `SOS_INSTANCE` and `SOS_TOKEN`. School OS refuses a request from outside the
binding's networks, without https, over its size or rate, or during a restore (protocol/README.md, "The answers").

## Delivery

The patterns every external adapter keeps (protocol/README.md, "The sender's duties"); the reference adapter's code is
named in brackets:

- **Durable state first** (`store.py`): a measurement is written to the spool (atomic: a temporary file, fsync, rename)
  before it is sent; the spool, the failed messages and the state live in the unit's state directory, which survives
  an update, a rollback and a reboot. One run at a time (a lock).
- **Acknowledgement** (`delivery.py`): a message leaves the spool only after School OS answered `accepted` or
  `duplicate` for its id. Every other answer keeps it.
- **Idempotency** (`messages.py`): a message's id is stable for the same event at the source (here the device and the
  time of its measurement), so a resend after a crash or a lost answer is a `duplicate`, never a second event.
- **Retry with backoff**: a `transient` answer, a 429, a 503, another 5xx or no answer is tried again after a doubling
  wait (`EXAMPLE_FIRST_WAIT`, at most `EXAMPLE_SEND_ATTEMPTS` per run), honouring `Retry-After`; a wait longer than
  `EXAMPLE_MAX_WAIT` ends the run and is kept (`hold.json`) for the next runs.
- **Never resent unchanged**: a `permanent` or `uncertain` message goes to `failed/` with its reason and an alert; a
  person checks it (an `uncertain` one may have been applied) and moves it back to `spool/` after fixing the cause.
  While it is in `failed/`, a later run that reads the same measurement does not spool it again. A refusal of the whole request (400, 401, 403, 404, 413, a redirect, an answer for another id) keeps everything, stops
  sending and alerts.
- **Bounded**: the spool holds at most `EXAMPLE_SPOOL_MAX_ITEMS` messages; one older than `EXAMPLE_SPOOL_MAX_AGE_DAYS`
  goes to `failed/`; no acknowledgement for `EXAMPLE_ALERT_HOURS` while messages wait is an alert.
- **Logging** (`log.py`): one summary line per run; under systemd each line carries its journal priority, an alert
  starts with `ALERT:` and makes the unit failed. A token, a key or a message's content is never logged.

## Install with sos-adapter

An institution's deployment repository pins the release (`sos-adapter/deployment/v1`: the instance, `adapter:
example.printers`, `binding: core.printers/<instance>`, the repository, version and digest); on the machine
`sos-adapter <instance> install` makes `/etc/sos-adapter/instances/<instance>/env` from `example-push.env.example`,
the units wait until it is filled in, then `install` again starts the timer. `update plan|apply` and `rollback`
switch releases; the settings and the state stay. The whole round on a throwaway systemd machine, with its commands and
outputs: [docs/sos-adapter-trial.md](docs/sos-adapter-trial.md).

## Releases

Semantic Versioning, one version in `VERSION`, `example_push/__init__.py`, `adapter.yaml` (`version`, `check.expect`)
and the first entry of `CHANGELOG.md` (`./ci.sh` checks them). The entry's heading says whether it is released:
`## X.Y.Z — YYYY-MM-DD` (the release's date) or `## X.Y.Z — unreleased`. A push to `main` whose `VERSION` has no GitHub
Release yet and whose heading is dated is released by `.github/workflows/release.yml` with no manual step; an
`unreleased` heading releases nothing, until a change dates it. The release: the check, the package (`./ci.sh dist`:
a reproducible archive of `adapter.yaml` and the files it lists), `SHA256SUMS` signed with the repository's release
key (an SSH key; its only copy is the `RELEASE_SIGNING_KEY` secret, its public half is `allowed_signers`), the tag
`vX.Y.Z` and the GitHub Release with the three files. `sos-adapter` checks the signature against the host's copy of
`allowed_signers` and the archive against the pinned digest. Check a release by hand:

```sh
ssh-keygen -Y verify -f allowed_signers -I release@adapter-template -n file -s SHA256SUMS.sig < SHA256SUMS
sha256sum -c SHA256SUMS
```

## Licence

Apache License 2.0 (`LICENSE`). Copyright 2026 Frank Tamás.
