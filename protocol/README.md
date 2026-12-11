# The School OS integration protocol v1 over HTTPS

What an external adapter speaks with School OS, in any language. The JSON schemas are in `schemas/`, examples in
`examples/`; `contracts.json` records the released integration contract they follow (1.1.3) and, for every schema, its
`$id`, the source it is a copy of and its fingerprint (the SHA-256 of the schema without its annotations). The contract
publishes the function schemas; the HTTPS envelope and the error answer it gives as text: those schemas are the
template's own reading of it (`derived`). The authoritative versions are School OS's published contracts (a
developer host hands them out: `bin/dev contracts`); `../tools/contracts.py compare DIR` checks that the copies here
validate exactly as those do, `../tools/contracts.py check` that nobody changed a copy here by hand.

| Schema | `$id` | |
|---|---|---|
| `schemas/request.schema.json` | `https://school-os.example/schemas/integration/v1/request.json` | the request envelope; derived from the contract's text, not published |
| `schemas/response.schema.json` | `https://school-os.example/schemas/integration/v1/response.json` | the answer (200); derived from the contract's text, not published |
| `schemas/error.schema.json` | `https://school-os.example/schemas/integration/v1/error.json` | the error body; derived from the protocol's text, not published |
| `schemas/core.printers-1.0.schema.json` | `https://school-os.example/schemas/integration/v1/core.printers/1.0.json` | the function `core.printers` 1.0: the `data` of a message |

The protocol's version is the path's `v1`; a function's contract version is `MAJOR.MINOR` (the request's `version`).
A minor version only adds optional keys (a receiver ignores keys it does not know); anything else is a new major.

## The request

```
POST /api/integration/v1/<function>/<instance>
Content-Type: application/json
X-Integration-Token: <the binding's credential>

{"version": "1.0", "messages": [{"id": "...", "occurred_at": "2026-11-30T07:45:00+01:00", "data": {...}}]}
```

- Over **https** only; never follow a redirect (it would take the token elsewhere).
- `<function>` is School OS's function (`core.printers`), `<instance>` the binding's instance, set up by the
  institution (`adapters.<function>.<instance>`, `transport: https`). The token is that binding's own secret.
- `version`: the function's contract version the sender speaks: the receiver's major, at most its minor.
- `messages`: 1 to 100. Each has:
  - `id`: the sender's **stable** id of the event, 1 to 128 printable ASCII characters without spaces; the same event
    always gets the same id, so a resend is recognised (`duplicate`);
  - `occurred_at`: when the event happened at the source (RFC 3339 with an offset), not when it is sent; it must be a
    real time and at most 300 seconds after the receiver's clock;
  - `data`: the function's own document (its schema).

## The answers

The receiver checks a request in this order; the first failing check answers, with `{"error": "<reason>"}`:

| Status | When | The sender |
|---|---|---|
| 404 | an unknown, unbound or switched-off instance | keeps everything, alerts: the binding is missing |
| 403 | not https, or from outside the binding's networks | keeps everything, alerts |
| 401 / 403 | no token / a wrong token (another binding's too) | keeps everything, alerts |
| 503 + `Retry-After` | maintenance or a restore | keeps everything, waits at least `Retry-After` |
| 413 | the request is over the binding's size limit | keeps everything, alerts (send fewer messages per request) |
| 429 + `Retry-After` | over the binding's rate | keeps everything, waits at least `Retry-After` |
| 400 | not JSON, not the envelope, a contract version the receiver does not speak | keeps everything, alerts |
| 200 | the request is taken: one result per message, in the request's order | per message, below |

A 200 answer (`schemas/response.schema.json`): `{"version": "1.0", "results": [{"id", "outcome", "reason"?,
"retry_after"?}]}`.

| `outcome` | Meaning | The sender |
|---|---|---|
| `accepted` | stored durably | deletes the message |
| `duplicate` | an earlier message with this id is already stored | deletes the message |
| `transient` | not now (`retry_after` seconds at the earliest) | keeps it, tries again later, a bounded number of times |
| `permanent` | never as it is (not the function's schema, a time in the future …) | never resends it unchanged; alerts |
| `uncertain` | the receiver does not know whether it was applied | does not resend it blindly; a person reconciles it |

An answer that is not this (no `version` of the sender's major, another number of results, a result for another id, an
unknown outcome) acknowledges nothing: keep every message.

## The sender's duties

1. **Keep a message until it is acknowledged** (`accepted` or `duplicate`): write it to durable storage before
   sending, delete it only after the acknowledgement.
2. **Stable ids**: a resend carries the same id.
3. **Bounded retries with backoff**, honouring `Retry-After` and `retry_after`; no retry storm after an outage.
4. **Never resend a `permanent` message unchanged**; reconcile an `uncertain` one.
5. **Report what is missing as missing**: a value the source does not give is left out, never sent as 0.
6. **No secret in a log**: neither the token nor the content of the messages.

## `core.printers` 1.0

One message is one device's counters at one measurement (`schemas/core.printers-1.0.schema.json`): `device` (its
stable id at the source), `model`, `snapshot` (`full`: every account of the device, one missing has left it;
`partial`: only the accounts listed), `unit` (`pages`), `day` (only when loading an earlier export), and `users`: per
account `id`, `email` (only to suggest a pairing), the cumulative `print` counters (`bw`, `color`; required) and, from a
source that has them, `copy` (`bw`, `color`) and `scan` (`total`). What the schema cannot say: an account at most once
per message, `occurred_at` not in the future, a missing value is unknown (never 0).

`examples/request.json` is one message, `../tests/fixtures/host-fixture.json` the whole request the reference adapter
sends for its synthetic data.
