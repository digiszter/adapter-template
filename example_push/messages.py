"""A vendor reading -> one message of School OS's core.printers 1.0 (protocol/README.md; its schema:
protocol/schemas/core.printers-1.0.schema.json). A new adapter replaces this mapping with its own function's.

The rules every mapping keeps:
  - The message id is stable for the same measurement at the source (here: the device and the measurement's time), so
    a resend of it is a duplicate at School OS, never a second measurement.
  - occurred_at is the time of the measurement, with its offset, never the time of sending.
  - A value the source does not report is left out, never sent as 0.
  - Anything the contract cannot take is an UnusableReading: it is not spooled, and the run alerts.
"""

import datetime
import re

from .config import DEVICE

MAX_ACCOUNTS = 1000
MAX_COUNTER = 2147483647
ACCOUNT = re.compile(r"^[^\x00-\x20\x7f]([^\x00-\x1f\x7f]*[^\x00-\x20\x7f])?$")


class UnusableReading(Exception):
    """The reading cannot become a message of the contract."""


def measured_at(value):
    """The vendor's ISO 8601 time with an offset (a trailing Z too) as an aware datetime."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        at = datetime.datetime.fromisoformat(text)
    except ValueError:
        raise UnusableReading("measured_at %r is not an ISO 8601 time" % value[:40])
    if at.tzinfo is None:
        raise UnusableReading("measured_at %r has no offset" % value[:40])
    return at.replace(microsecond=0)


def _counter(value, what):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_COUNTER:
        raise UnusableReading("%s: %r is not a counter (0-%d)" % (what, value, MAX_COUNTER))
    return value


def _pair(source, what):
    """{"mono", "colour"} -> {"bw", "color"} without the values the source does not report."""
    if not isinstance(source, dict):
        return {}
    out = {}
    for theirs, ours in (("mono", "bw"), ("colour", "color")):
        value = _counter(source.get(theirs), "%s.%s" % (what, theirs))
        if value is not None:
            out[ours] = value
    return out


def account(item):
    ident = item["account"].strip()
    if not ACCOUNT.match(ident) or len(ident) > 100:
        raise UnusableReading("account %r is not an account id (1-100 characters, no control characters)" % ident[:40])
    printed = _pair(item.get("printed"), ident + " printed")
    if set(printed) != {"bw", "color"}:
        raise UnusableReading("account %s: printed needs both mono and colour" % ident)
    out = {"id": ident, "print": printed}
    mail = item.get("mail")
    if isinstance(mail, str) and mail.strip():
        out["email"] = mail.strip()[:100]
    copied = _pair(item.get("copied"), ident + " copied")
    if copied:
        out["copy"] = copied
    scanned = _counter(item.get("scanned"), ident + " scanned")
    if scanned is not None:
        out["scan"] = {"total": scanned}
    return out


def message(reading, model=None):
    device = reading["device"]
    if not DEVICE.match(device):
        raise UnusableReading("device %r is not a device id (1-40 of 0-9 A-Z a-z . _ : -)" % device[:40])
    at = measured_at(reading["measured_at"])
    users = [account(item) for item in reading["accounts"]]
    seen = set()
    for user in users:
        if user["id"] in seen:
            raise UnusableReading("device %s: account %s twice in one measurement" % (device, user["id"]))
        seen.add(user["id"])
    if len(users) > MAX_ACCOUNTS:
        raise UnusableReading("device %s: %d accounts, more than the %d one message takes" % (device, len(users), MAX_ACCOUNTS))
    data = {"device": device, "snapshot": "full" if reading.get("complete") is True else "partial", "unit": "pages",
            "users": users}
    if model:
        data["model"] = model[:60]
    stamp = at.astimezone(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return {"id": "%s@%s" % (device, stamp), "occurred_at": at.isoformat(), "data": data}
