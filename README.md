# School OS adapter template

A template repository for an **external adapter** of School OS: a program on a machine next to a device or a vendor
system (a print server, an access control system, a controller) that reads it and pushes what it reads to School OS
over HTTPS, installed, updated and rolled back by [`sos-adapter`](https://github.com/digiszter/sos-adapter).

It holds a working reference adapter, `example-push`, written in Python (3.8+, standard library only): it reads the
page counters of a synthetic print accounting server and pushes them to School OS's `core.printers` function. An
adapter may be written in any language that speaks the protocol ([protocol/README.md](protocol/README.md)) and is
packaged for `sos-adapter` (`adapter.yaml`).

| | |
|---|---|
| `example-push.py`, `example_push/` | the reference adapter: settings, the vendor client, the mapping, the spool, the protocol, the delivery |
| `protocol/` | the HTTPS protocol: its text, the JSON schemas, examples, their recorded authoritative versions |
| `mock/` | a mock School OS receiver (every answer of the protocol, fault injection) and a mock vendor API with synthetic data |
| `tests/` | unit, protocol and error-handling tests (loopback only), the host fixture, the host trial, the host integration trial |
| `adapter.yaml`, `units/`, `example-push.env.example` | the package for `sos-adapter`: manifest, systemd units, the settings' example |
| `ci.sh`, `.github/workflows/` | the check (locally and in CI), the automatic signed release |
| `tools/` | the release (`release.py`, `package.py`), the schema comparison (`contracts.py`), the School OS release of the developer host (`school_os.py`), a test CA (`test_ca.py`), the renaming for a new adapter (`new_adapter.py`) |
| `bin/dev`, `dev/host.lock` | a local School OS developer host: the released School OS development image, pinned |
| `docs/` | [making a new adapter](docs/new-adapter.md), [the sos-adapter trial](docs/sos-adapter-trial.md) |

## Run

```sh
./ci.sh                                   # the check (Python 3.8 or later, openssl)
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

Commands: a run (no option), `--flush` (send the spool only), `--dry-run`, `--check` (the settings and the vendor,
nothing written or sent), `--status`, `--version`. Exit codes: 0 done, 1 done with an alert, 2 a wrong setting, 3
another run holds the lock.

### Against a School OS developer host

`bin/dev` starts a local School OS with synthetic data from the released School OS development image that
`dev/host.lock` pins: one School OS release, by digest (Docker with Compose v2). The image is public: it is pulled
anonymously, without a login, a token or access to School OS's source, and used under the School OS Development
License, whose text is public ([Licence](#licence)). The working copy is attached live (read-only, `/workspace` in the
host).

```sh
bin/dev up          # bin/dev status, logs, shell, contracts, down, reset; bin/dev help
```

It binds `core.printers/dev` at `https://localhost:8443/api/integration/v1/core.printers/dev` and writes its CA and the
binding's synthetic token into `.dev/` (ignored by git):

```sh
SOS_URL=https://localhost:8443 SOS_INSTANCE=dev SOS_TOKEN="$(cat .dev/credentials/core.printers.dev.token)" \
SOS_CA_FILE=.dev/ca.pem EXAMPLE_URL=http://127.0.0.1:8081 EXAMPLE_API_KEY=synthetic-vendor-key \
EXAMPLE_STATE_DIR=/tmp/example-state ./example-push.py
```

`bin/dev contracts` writes the host's published contracts into `.dev/contracts/`; `tools/contracts.py compare
.dev/contracts` checks that this repository's schemas match them. `tests/trial/host_integration.py` is the whole host
integration trial on the running host (the contracts, a run of the adapter, a resend answered `duplicate`); CI runs it
(`.github/workflows/host-integration.yml`) when the adapter changes, and after every School OS release on a newer release than
the pinned one (the release starts it); a passed trial of it moves the pin in a pull request that the workflow merges when CI passes on it.

The releases come from the image's registry (`tools/school_os.py`): a School OS release is `X.Y.Z` (stable) or
`X.Y.Z-fast.N` (fast). Moving the pin by hand is a pull request:

```sh
tools/school_os.py releases          # the releases of the pinned image
tools/school_os.py pin               # the newest stable release into dev/host.lock
tools/school_os.py pin --fast        # the newest release, fast or stable
tools/school_os.py pin <registry>/<owner>/school-os-dev:<version>   # a given one (also: another namespace of the image)
```

The trial after a release follows the fast releases (every release); the repository variable `SCHOOL_OS_CHANNEL=stable` makes it
follow the stable ones only.

## Configuration

The settings are environment variables, listed with their defaults in `example-push.env.example`. School OS takes the
messages only through a binding of the function's instance (`adapters.core.printers.<instance>`, `transport: https`)
with its own credential: its address, instance and credential are `SOS_URL`, `SOS_INSTANCE` and `SOS_TOKEN`.

## Delivery

Every external adapter keeps the sender's duties of the protocol (protocol/README.md); the reference adapter's code is
named in brackets:

- **Durable state first** (`store.py`): a message is written to the spool atomically before it is sent; the spool,
  the failed messages and the state live in the unit's state directory, which survives an update, a rollback and a
  reboot. One run at a time (a lock).
- **Acknowledgement** (`delivery.py`): a message leaves the spool only after `accepted` or `duplicate` for its id.
- **Idempotency** (`messages.py`): a message's id is stable for the same event at the source, so a resend is a
  `duplicate`, never a second event.
- **Bounded retries**: a `transient` answer, a 429, a 5xx or no answer is retried after a doubling wait
  (`EXAMPLE_FIRST_WAIT`, at most `EXAMPLE_SEND_ATTEMPTS` per run), honouring `Retry-After`; a wait longer than
  `EXAMPLE_MAX_WAIT` ends the run and is kept for the next one.
- **Never resent unchanged**: a `permanent` or `uncertain` message goes to `failed/` with its reason and an alert, and
  a later reading of the same event is not spooled again while it is there; a person moves it back to `spool/` after
  fixing the cause. A refusal of the whole request (400, 401, 403, 404, 413, a redirect, an answer for another id)
  keeps everything, stops sending and alerts.
- **Bounded spool**: at most `EXAMPLE_SPOOL_MAX_ITEMS` messages; one older than `EXAMPLE_SPOOL_MAX_AGE_DAYS` goes to
  `failed/`; no acknowledgement for `EXAMPLE_ALERT_HOURS` while messages wait is an alert.
- **Logging** (`log.py`): one summary line per run with its journal priority; an alert starts with `ALERT:` and fails
  the unit. A token, a key or a message's content is never logged.

## Install with sos-adapter

A deployment repository pins the release (`sos-adapter/deployment/v1`: the instance, `adapter: example.printers`,
`binding: core.printers/<instance>`, the repository, version and digest). On the machine, `sos-adapter <instance>
install` makes `/etc/sos-adapter/instances/<instance>/env` from `example-push.env.example`; once it is filled in,
`install` again starts the timer. `update plan|apply` and `rollback` switch releases and keep the settings and the
state. The whole round on a throwaway systemd machine: [docs/sos-adapter-trial.md](docs/sos-adapter-trial.md).

## Development

`./ci.sh` runs every check CI runs on a pull request besides the host trial; the rules for a change are in
[AGENTS.md](AGENTS.md).

## Releases

No version is written by hand: a checkout carries the placeholder 0.0.0 (`adapter.yaml` `version` and
`check.expect`, `VERSION` in `example_push/__init__.py`). Once CI has passed on a push to `main`,
`.github/workflows/release.yml` (`tools/release.py`) releases the commit if a release input changed since the last
published release:

| | |
|---|---|
| a release input | `adapter.yaml` and the files it lists, but `README.md` and `CHANGELOG.md`; `tools/package.py` |
| not one | `README.md`, `CHANGELOG.md` (shipped with the next release), tests, mocks, `protocol/`, `docs/`, other `tools/`, `ci.sh`, `.github/`, `requirements-ci.txt`, `renovate.json`, `dev/`, `bin/` |

The version and the changelog entry come from the [Conventional Commits](https://www.conventionalcommits.org) of the
commits that changed an input: a breaking change (`type!:` or a `BREAKING CHANGE:` footer) raises the major, `feat` the
minor, anything else the patch; below 1.0.0 a breaking change raises the minor and anything else the patch. A change
that needs the installation to act (a renamed or new required setting, another function or contract major, a state
format an old release cannot read) is breaking; `./ci.sh` fails when `adapter.yaml` needs one no commit declares, and
when a file the program needs is not listed in `adapter.yaml`. `./ci.sh` prints what merging HEAD releases
(`tools/release.py plan`). The first release is 0.1.0.

A release is a reproducible archive of `adapter.yaml` and the files it lists (`tools/package.py`) and `SHA256SUMS`,
signed with the repository's release key (an SSH key in the `RELEASE_SIGNING_KEY` secret; its public half is
`allowed_signers`). The run checks its files before and after publishing, and first checks the last published
release; a version is released once and never changed. A release is tagged `X.Y.Z`; the earlier releases keep their
tags `vX.Y.Z`, which count the same (the last release, a version never made again), and `sos-adapter` 0.3.0 or later
finds both (an older CLI only `vX.Y.Z`). Check a release by hand:

```sh
gh release download X.Y.Z -R <owner>/<repository> -D release && cd release     # an earlier one: vX.Y.Z
ssh-keygen -Y verify -f allowed_signers -I release@adapter-template -n file -s SHA256SUMS.sig < SHA256SUMS
sha256sum -c SHA256SUMS
```

## Licence

Apache License 2.0 (`LICENSE`), with the template's copyright notice in `NOTICE`; the package carries both. An adapter
made from the template may put its own code under any licence, but the code it took from the template keeps the Apache
License 2.0 and the template's copyright notice and attributions: `tools/new_adapter.py` keeps `LICENSE` and `NOTICE`
(with `--license-file`, the template's licence moves to `LICENSE-APACHE-2.0` and the adapter's own becomes `LICENSE`),
and `tests/test_package.py` fails when one of them is missing from the package (docs/new-adapter.md, step 2).

The School OS developer host (`bin/dev`) runs School OS's development image, which is not part of this repository and
not under its licence: it is used under the [School OS Development
License](https://github.com/digiszter/integration-contract/tree/main/school-os-license) (`LICENSE-DEVELOPMENT.md`,
`LicenseRef-School-OS-Development`), published with School OS's integration contract, so it can be read before the
image is pulled; each release tag of that repository keeps the version current at its release, and the image carries
the same texts in `/usr/share/school-os/licenses/`. It allows development, testing, CI, demonstration and evaluation,
commercial adapter development among them, not an institution's production use, and does not restrict the licence of
an adapter's own code.
