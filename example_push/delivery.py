"""Sending the spool, oldest first, in requests of at most EXAMPLE_BATCH messages.

  accepted, duplicate   acknowledged: School OS has stored it durably; deleted from the spool
  transient             kept; the rest of the spool waits, the request is tried again after a doubling wait
                        (EXAMPLE_FIRST_WAIT, at most EXAMPLE_SEND_ATTEMPTS attempts per run), honouring a Retry-After;
                        a wait longer than EXAMPLE_MAX_WAIT ends the run and is kept (hold.json) for the next runs
  permanent, uncertain  moved to failed/ with its reason and an alert: never sent again unchanged (an uncertain one
                        may have been applied: a person checks it before resending it)
  Refused (protocol.py) everything kept, sending stops, alert

A message keeps its id across retries and runs, so School OS answers a resend of an applied message with duplicate.
"""

import datetime
import time

from . import log, protocol
from .store import now

# The waits between two attempts are taken with this function (the tests replace it).
sleep = time.sleep


class Run:
    """One run's account, for status.json and the exit code."""

    def __init__(self):
        self.alerts = []
        self.notes = []
        self.sent = {"accepted": 0, "duplicate": 0, "refused": 0}
        self.read = 0
        self.spooled = 0

    def alert(self, text):
        self.alerts.append(text)
        log.alert(text)

    def note(self, text):
        self.notes.append(text)
        log.warning(text)


def flush(cfg, store, run, transport=None):
    """Send what the spool holds. True if the spool is empty afterwards."""
    hold = store.hold()
    if hold is not None and store.items():
        if now().timestamp() < hold[0]:
            run.note("School OS asked to wait until %s (%s): %d message(s) kept, nothing sent"
                     % (_clock(hold[0]), hold[1], len(store.items())))
            return False
        store.hold_until(None)
    pending = []
    for name in store.items():
        try:
            item = store.load(name)
        except (OSError, ValueError) as e:
            store.quarantine(name, "unreadable spool item: %s" % e.__class__.__name__)
            run.alert("%s: an unreadable spool item, moved to failed/" % name)
            continue
        pending.append((name, item["message"]))
    wait, attempt = cfg["first_wait"], 1
    while pending:
        chunk = pending[:cfg["batch"]]
        try:
            results = protocol.send(cfg, [m for _, m in chunk], transport)
            done, retry = 0, None
            for (name, msg), (outcome, reason, after) in zip(chunk, results):
                if outcome == "transient":
                    retry = protocol.Transient("transient for %s (%s)" % (msg["id"], reason), after)
                    break
                if outcome in ("accepted", "duplicate"):
                    store.done(name)
                    store.acknowledged(msg["id"], msg.get("data", {}).get("device"))
                    run.sent[outcome] += 1
                else:
                    store.quarantine(name, "%s: %s" % (outcome, reason))
                    run.sent["refused"] += 1
                    run.alert("%s: %s by School OS (%s), moved to failed/" % (msg["id"], outcome, reason or "no reason"))
                done += 1
            if done:
                del pending[:done]
                attempt, wait = 1, cfg["first_wait"]
            if retry is not None:
                raise retry
        except protocol.Transient as e:
            delay = e.retry_after or wait
            if attempt >= cfg["attempts"] or delay > cfg["max_wait"]:
                if e.retry_after:
                    store.hold_until(now().timestamp() + e.retry_after, str(e))
                run.note("not sent now: %s; %d message(s) kept for the next run" % (e, len(pending)))
                return False
            log.info("%s; attempt %d of %d in %d s" % (e, attempt + 1, cfg["attempts"], delay))
            sleep(delay)
            wait = min(wait * 2, cfg["max_wait"])
            attempt += 1
        except protocol.Refused as e:
            run.alert("%s; %d message(s) kept, nothing more sent this run" % (e, len(pending)))
            return False
    return True


def _clock(timestamp):
    return datetime.datetime.fromtimestamp(timestamp).astimezone().isoformat(timespec="seconds")
