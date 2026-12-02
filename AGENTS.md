# Instructions for agents and contributors

This repository is a School OS external adapter (and, as a template, the start of every new one). Read `README.md`
first, then `protocol/README.md`. These rules hold for every change.

## The one check

`./ci.sh` runs everything CI runs on a pull request, besides the host trial: the version in its four places, the
schemas against their recorded versions (`tools/contracts.py check`), the unit, protocol and error-handling tests, the
host fixture. Run it before every commit; `git add` a new file first (`tests/test_repository.py` reads `git ls-files`).
Python 3.8 is the oldest supported version: no syntax or library newer than 3.8 (no `match`, no `str.removeprefix`, no
`zoneinfo` without a fallback). The adapter uses the standard library only; `requirements-ci.txt` is for CI's checks.

The host trial (`tests/trial/host_trial.py`) installs into the machine as root: run it only on a throwaway systemd
machine or container (docs/sos-adapter-trial.md); CI runs it on its runner.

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
- A new file of the program: its line in `adapter.yaml` `files` (the package holds only what is listed).
- The state's format: `store.STATE_FORMAT` and `adapter.yaml` `state` (`version`, and the formats it `reads`): an update
  needs the installed format in the new release's `reads`, a rollback in the old one's.
- The units follow sos-adapter's unit rules (`tests/test_package.py`): a dynamic user, `@CONFIG@`, `@STATE@`,
  `@RELEASE@`, no write access outside the state directory.

## Releases

A release is a merged pull request that raises the version in `VERSION`, `example_push/__init__.py`, `adapter.yaml`
(`version` and `check.expect`) and a new first entry of `CHANGELOG.md` whose heading carries the release's date
(`## X.Y.Z — YYYY-MM-DD`); `.github/workflows/release.yml` builds, signs, tags and publishes it with no manual step.
A heading `## X.Y.Z — unreleased` releases nothing: a later pull request that dates it makes the release. A version
is released once and never replaced. Semantic Versioning: a fix is a patch, a new optional behaviour a minor, a change
that needs the installation to act (a renamed setting, a new required one, another function or contract major, a
state format an old release cannot read) a major. The signing key lives only in the `RELEASE_SIGNING_KEY` secret;
never ask for it, print it or copy it.

## Commits and pull requests

One English line in the Conventional Commits form (`fix: …`, `feat(delivery): …`), no body. Every change through a
pull request against `main`; CI must be green.

## The repository mentions only itself

It is public and generic: no institution, person, host name, internal address, e-mail or credential; examples use
`example.org`, `192.0.2.x` and synthetic data (`tests/test_repository.py` checks addresses, hosts and mail domains). No
references to another project's issues, decisions or history.
