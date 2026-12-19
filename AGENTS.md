# Instructions for agents and contributors

This repository is a School OS external adapter (and, as a template, the start of every new one). Read `README.md`
first, then `protocol/README.md`. These rules hold for every change.

## The one check

`./ci.sh` runs everything CI runs on a pull request, besides the host trial and the host integration trial: the schemas against their recorded
versions (`tools/contracts.py check`), the unit, protocol, error-handling and release tests, the host fixture, and the
release plan (`tools/release.py plan`: what merging HEAD releases). Run it before every commit; `git add` a new file
first (`tests/test_repository.py` reads `git ls-files`).
Python 3.8 is the oldest supported version: no syntax or library newer than 3.8 (no `match`, no `str.removeprefix`, no
`zoneinfo` without a fallback). The adapter uses the standard library only; `requirements-ci.txt` is for CI's checks.

The host trial (`tests/trial/host_trial.py`) installs into the machine as root: run it only on a throwaway systemd
machine or container (docs/sos-adapter-trial.md); CI runs it on its runner. The host integration trial
(`tests/trial/host_integration.py`) runs the adapter against the School OS developer host of `bin/dev up`: the released
development image `dev/host.lock` pins, pulled anonymously. The pin moves only with `tools/school_os.py pin` (by hand, or by the
trial after a School OS release when it passes), never by editing the file; the unit and contract tests never need a host.

## The protocol's rules are not negotiable

- A message leaves the spool only after `accepted` or `duplicate` for its id; every other answer keeps it.
- A message id is stable for the same event at the source; a resend must be a `duplicate`, never a second event.
- Retries are bounded, with a doubling wait, and honour `Retry-After` / `retry_after`.
- `permanent` is never resent unchanged; `uncertain` is never resent blindly: both go to `failed/` with an alert,
  and a later reading of the same event is not spooled again while it is there.
- An answer without the contract's `version` (the sender's major), for another id, with another number of results, a
  redirect: nothing is acknowledged.
- https only; a redirect is never followed; the token, the vendor's key and a message's content are never logged or
  written to the state.
- A value the source does not report is left out, never sent as 0.
- The schemas in `protocol/schemas/` are copies of School OS's published contracts: change one only together with its
  authoritative version (`tools/contracts.py compare DIR`), and record its new fingerprint in `protocol/contracts.json`.

## Where a change goes

- The vendor: `example_push/vendor.py` (the API client) and `example_push/messages.py` (the mapping), with
  `mock/vendor_mock.py`, `mock/data/` and their tests. The rest (settings, store, protocol, delivery, log, cli) is the
  common part: change it only for a reason every adapter shares.
- A new setting: `example_push/config.py`, `example-push.env.example` (`tests/test_package.py` checks that every
  setting read is there), README.md.
- A new file of the program: its line in `adapter.yaml` `files` (the package holds only what is listed; `./ci.sh`,
  the build and the release fail on a file it does not list in a listed file's directory, a Python file at the top,
  or a file the program imports; a data file or a module imported by a computed name must be listed by hand).
- The state's format: `store.STATE_FORMAT` and `adapter.yaml` `state` (`version`, and the formats it `reads`): an update
  needs the installed format in the new release's `reads`, a rollback in the old one's (or the change is breaking).
- The licence: the template's Apache License 2.0 (`LICENSE`, or `LICENSE-APACHE-2.0` beside an adapter's own
  `LICENSE`: docs/new-adapter.md) and its copyright notice (`NOTICE`) stay with the code taken from the template, never
  changed or removed; `adapter.yaml` lists every licence file and `NOTICE` (`tests/test_package.py`).
- The units follow sos-adapter's unit rules (`tests/test_package.py`): a dynamic user, `@CONFIG@`, `@STATE@`,
  `@RELEASE@`, no write access outside the state directory.

## Releases

Never write a version or a changelog entry: a checkout carries the placeholder 0.0.0 (`adapter.yaml` `version` and
`check.expect`, `VERSION` in `example_push/__init__.py`; the package build fails on another value), and
`.github/workflows/release.yml` releases every merge to `main` that changed a release input (`adapter.yaml`, the files
it lists but `README.md` and `CHANGELOG.md`, `tools/package.py`) once CI passed on it, with the next version and the
entry from the Conventional Commits of the commits that changed one (README.md, "Releases"). So the commit's type is
the Semantic Versioning class, and part of the review: a fix or anything else is a patch, `feat` a new optional
behaviour (a minor; below 1.0.0 a patch), and a change that needs the installation to act (a renamed setting, a new
required one, another function or contract major, a state format an old release cannot read) is breaking: `type!:`
or a `BREAKING CHANGE:` footer (the major; below 1.0.0 the minor). `./ci.sh` prints the plan and fails when
`adapter.yaml` needs a breaking change no commit declares. A version is released once and never replaced; a run that
stopped half way is made good by a rerun, and every run first checks the last published release's files. The signing
key lives only in the `RELEASE_SIGNING_KEY` secret; never ask for it, print it or copy it.

## Commits and pull requests

One English line in the Conventional Commits form (`fix: …`, `feat(delivery): …`), no body. Every change through a
pull request against `main`; CI must be green.

## The repository mentions only itself

It is public and generic: no institution, person, host name, internal address, e-mail or credential; examples use
`example.org`, `192.0.2.x` and synthetic data (`tests/test_repository.py` checks addresses, hosts and mail domains). No
references to another project's issues, decisions or history.
