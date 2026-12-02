"""The commands. With no option, one run (what the timer starts): read every device, spool the new measurements, send
the spool. Exit codes: 0 done, 1 done with an alert (the unit becomes failed), 2 a setting is wrong, 3 another run
holds the lock.

  example-push.py              one run
  example-push.py --flush      only send what the spool holds
  example-push.py --dry-run    read the devices and print the messages a run would spool; nothing is written or sent
  example-push.py --check      check the settings and reach the print server; nothing is written or sent
  example-push.py --status     the last run, the spool and the failed messages (status.json)
  example-push.py --version
"""

import datetime
import json
import os
import sys

from . import NAME, VERSION, config, delivery, log
from .messages import UnusableReading, message
from .store import SpoolFull, Store, now
from .vendor import VendorClient, VendorError

USAGE = "usage: %s [--flush | --dry-run | --check | --status | --version]" % NAME


def read_devices(cfg, client, run=None):
    """[(device, model, reading or the error)] of the configured devices (every device the server knows if none)."""
    known = {d["id"]: d["model"] for d in client.devices()}
    wanted = cfg["devices"] or sorted(known)
    out = []
    for device in wanted:
        if device not in known:
            out.append((device, None, VendorError("%s: the print server does not know this device" % device)))
            continue
        try:
            out.append((device, known[device], client.counters(device)))
        except VendorError as e:
            out.append((device, known[device], e))
    return out


def collect(cfg, store, run, client):
    """Read the devices and spool every measurement not yet spooled, failed or acknowledged."""
    try:
        readings = read_devices(cfg, client)
    except VendorError as e:
        run.alert("print server: %s" % e)
        return
    for device, model, reading in readings:
        if isinstance(reading, Exception):
            run.alert("print server: %s" % reading)
            continue
        run.read += 1
        try:
            msg = message(reading, model)
        except UnusableReading as e:
            run.alert("%s: not sent (%s)" % (device, e))
            continue
        if store.last_acked(device) == msg["id"]:
            continue
        try:
            if store.add(msg):
                run.spooled += 1
        except SpoolFull as e:
            run.alert("%s; %s is not kept, the next run reads it again" % (e, msg["id"]))


def expire(cfg, store, run):
    """A message older than EXAMPLE_SPOOL_MAX_AGE_DAYS is not sent any more: it goes to failed/ with an alert."""
    limit = cfg["max_age_days"] * 86400
    for name in store.items():
        if store.age(name) > limit:
            store.quarantine(name, "expired: in the spool for more than %d days" % cfg["max_age_days"])
            run.alert("%s: in the spool for more than %d days, moved to failed/" % (name, cfg["max_age_days"]))


def freshness(cfg, store, run):
    """Alert when School OS has acknowledged nothing for EXAMPLE_ALERT_HOURS while messages wait."""
    if not store.items():
        return
    last = store.state().get("last_ack")
    if last is None:
        return
    try:
        hours = (now() - datetime.datetime.fromisoformat(last)).total_seconds() / 3600
    except ValueError:
        return
    if hours > cfg["alert_hours"]:
        run.alert("School OS has acknowledged nothing for %d hours; %d message(s) wait" % (hours, len(store.items())))


def status(store, run):
    out = {"version": VERSION, "finished_at": now().isoformat(), "read": run.read, "spooled": run.spooled,
           "sent": run.sent, "spool": len(store.items()), "failed": len(store.failed()), "alerts": run.alerts,
           "notes": run.notes, "last_ack": store.state().get("last_ack")}
    hold = store.hold()
    if hold:
        out["hold_until"] = int(hold[0])
    store.write_status(out)
    return out


def run_once(cfg, flush_only=False, client=None, transport=None):
    store = Store(cfg["state"], cfg["max_items"])
    if not store.acquire():
        log.warning("another run holds the lock; nothing done")
        return 3
    try:
        run = delivery.Run()
        if not flush_only:
            collect(cfg, store, run, client or VendorClient(cfg["vendor_url"], cfg["vendor_key"], cfg["timeout"],
                                                           cfg["vendor_ca"]))
        expire(cfg, store, run)
        delivery.flush(cfg, store, run, transport)
        freshness(cfg, store, run)
        out = status(store, run)
        log.info("read %d, spooled %d, accepted %d, duplicate %d, refused %d; spool %d, failed %d"
                 % (run.read, run.spooled, run.sent["accepted"], run.sent["duplicate"], run.sent["refused"],
                    out["spool"], out["failed"]))
        return 1 if run.alerts else 0
    finally:
        store.release()


def main(argv=None, client=None, transport=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["--version"]:
        print("%s %s" % (NAME, VERSION))
        return 0
    if len(args) > 1 or (args and args[0] not in ("--flush", "--dry-run", "--check", "--status")):
        print(USAGE, file=sys.stderr)
        return 2
    command = args[0] if args else None
    try:
        if command == "--status":
            directory = os.environ.get("EXAMPLE_STATE_DIR") or os.environ.get("STATE_DIRECTORY", "").split(":")[0]
            if not directory:
                raise config.ConfigError("no state directory (StateDirectory= of the unit, or EXAMPLE_STATE_DIR)")
            store = Store(directory)
            last = store.read("status.json", {})
            last.update(spool=len(store.items()), failed=len(store.failed()))
            print(json.dumps(last, indent=1, sort_keys=True, ensure_ascii=False))
            return 0
        cfg = config.load(need_school_os=command not in ("--dry-run", "--check"))
        if command in ("--dry-run", "--check"):
            client = client or VendorClient(cfg["vendor_url"], cfg["vendor_key"], cfg["timeout"], cfg["vendor_ca"])
            failed = 0
            for device, model, reading in read_devices(cfg, client):
                if isinstance(reading, Exception):
                    log.alert("print server: %s" % reading)
                    failed += 1
                    continue
                try:
                    msg = message(reading, model)
                except UnusableReading as e:
                    log.alert("%s: not sent (%s)" % (device, e))
                    failed += 1
                    continue
                if command == "--dry-run":
                    print(json.dumps(msg, ensure_ascii=False, sort_keys=True))
                else:
                    print("%s: %s, %d account(s), measured %s" % (device, msg["data"]["snapshot"],
                                                                  len(msg["data"]["users"]), msg["occurred_at"]))
            return 1 if failed else 0
        return run_once(cfg, command == "--flush", client, transport)
    except config.ConfigError as e:
        log.alert("settings: %s" % e)
        return 2
    except VendorError as e:
        log.alert("print server: %s" % e)
        return 1
    except ValueError as e:
        log.alert("state: %s" % e)
        return 1
