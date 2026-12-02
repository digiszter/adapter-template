# Changelog: the School OS adapter template and its reference adapter, example-push

The versions of `example-push` (Semantic Versioning). After 0.1.2 the release writes each version's entry from the
Conventional Commits that changed the package (README.md, "Releases"): the GitHub Release and the package's
`CHANGELOG.md` carry it; this file holds only the entries written by hand before. A repository made from this
template starts its own changelog (docs/new-adapter.md).

## 0.1.2 — 2026-12-02

- A `permanent` or `uncertain` message in `failed/` is no longer spooled and sent again when a later run reads the same
  measurement; it waits for a person.
- An answer (HTTP 200) without the contract's `version` of the sender's major acknowledges nothing: the messages stay in
  the spool.

## 0.1.1 — 2026-12-02

- No change to the program or its package's behaviour.
- The host trial counts what School OS received at the mock receiver, not in the last run's status: on a host booted
  long ago the timer starts a run of its own as soon as the settings are complete.

## 0.1.0 — 2026-12-02

- The reference adapter `example-push`: reads a synthetic print accounting server's counters and pushes them to School
  OS's `core.printers` 1.0 over HTTPS, with a durable spool, acknowledgements, stable message ids, bounded retries with
  backoff and `Retry-After`, failed messages kept apart, alerts and journal priorities.
- The protocol: its text, the JSON schemas with their recorded authoritative versions and examples
  (`protocol/`, `tools/contracts.py`).
- The mocks: a School OS receiver with fault injection, a vendor API with synthetic data (`mock/`).
- The package for `sos-adapter` (`adapter.yaml`, units, the settings' example), the check (`ci.sh`), the CI and the
  automatic signed release, the host trial with `sos-adapter` (install, update, rollback).
