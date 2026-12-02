"""The adapter's durable state, in its state directory (StateDirectory= of the unit: /var/lib/sos-adapter-<instance>,
kept across updates, rollbacks and reboots; only the instance's own user can read it):

  spool/<time>-<hash>.json   a message not yet acknowledged by School OS, oldest first; written before it is sent,
                             deleted only after an accepted or duplicate answer
  failed/<name>, .reason     a message School OS refused for good (permanent, uncertain) or one too old to send: never
                             sent again by itself; move it back to spool/ after fixing the cause
  state.json                 the state format, the last acknowledged message id per device (a measurement is not
                             spooled twice), when the last message was acknowledged
  hold.json                  a Retry-After longer than one run waits, kept for the next runs
  status.json                the last run, for --status and the operator
  lock                       one run at a time (the timer, a manual command)

Every write is atomic: a temporary file, fsync, rename, fsync of the directory. A crash leaves either the old or the
new file, never half of one; a message sent but not yet deleted from the spool is sent again and is a duplicate."""

import datetime
import fcntl
import hashlib
import json
import os
import time

STATE_FORMAT = 1


class SpoolFull(Exception):
    """The spool holds EXAMPLE_SPOOL_MAX_ITEMS messages: a new one is not kept (the source is read again next run)."""


def now():
    return datetime.datetime.now().astimezone().replace(microsecond=0)


def _fsync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_atomic(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=1, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    _fsync_dir(os.path.dirname(path))


def _hash(msg_id):
    return hashlib.sha256(msg_id.encode("utf-8")).hexdigest()[:16]


class Store:
    def __init__(self, directory, max_items=500):
        self.dir = directory
        self.spool_dir = os.path.join(directory, "spool")
        self.failed_dir = os.path.join(directory, "failed")
        self.max_items = max_items
        for path in (directory, self.spool_dir, self.failed_dir):
            os.makedirs(path, mode=0o700, exist_ok=True)
        self.lock = None
        state = self.state()
        if state.get("format", STATE_FORMAT) != STATE_FORMAT:
            raise ValueError("state.json has format %r; this version reads %d" % (state.get("format"), STATE_FORMAT))

    def path(self, name):
        return os.path.join(self.dir, name)

    # --- one run at a time --------------------------------------------------------------------------------------------

    def acquire(self):
        self.lock = open(self.path("lock"), "a")
        try:
            fcntl.flock(self.lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self.lock.close()
            self.lock = None
            return False

    def release(self):
        if self.lock is not None:
            self.lock.close()
            self.lock = None

    # --- state.json, hold.json, status.json ---------------------------------------------------------------------------

    def read(self, name, default=None):
        try:
            with open(self.path(name), encoding="utf-8") as handle:
                return json.load(handle)
        except FileNotFoundError:
            return default
        except (OSError, ValueError):
            if name == "state.json":
                raise ValueError("%s is unreadable: fix or remove it (the spool is kept apart)" % self.path(name))
            return default

    def state(self):
        return self.read("state.json", {}) or {}

    def save(self, **changes):
        data = self.state()
        data.update(changes, format=STATE_FORMAT)
        write_atomic(self.path("state.json"), data)

    def acknowledged(self, msg_id, device):
        acked = dict(self.state().get("acked", {}))
        if device:
            acked[device] = msg_id
        self.save(acked=acked, last_ack=now().isoformat())

    def last_acked(self, device):
        return self.state().get("acked", {}).get(device)

    def hold(self):
        hold = self.read("hold.json")
        try:
            return float(hold["until"]), str(hold.get("reason", ""))[:200]
        except (TypeError, KeyError, ValueError):
            return None

    def hold_until(self, until, reason=""):
        if until is None:
            if os.path.exists(self.path("hold.json")):
                os.unlink(self.path("hold.json"))
            return
        write_atomic(self.path("hold.json"), {"until": int(until), "reason": reason[:200]})

    def write_status(self, status):
        write_atomic(self.path("status.json"), status)

    # --- the spool ----------------------------------------------------------------------------------------------------

    def items(self):
        """The spooled messages' file names, oldest first."""
        return sorted(n for n in os.listdir(self.spool_dir) if n.endswith(".json"))

    def failed(self):
        return sorted(n for n in os.listdir(self.failed_dir) if n.endswith(".json"))

    def holds(self, msg_id):
        """The message is in the spool or in failed/: a failed one waits for a person, it is never spooled again by
        itself (a permanent or uncertain message must not be resent unchanged)."""
        suffix = "-%s.json" % _hash(msg_id)
        return any(n.endswith(suffix) for n in self.items() + self.failed())

    def add(self, msg):
        """Spool a message (once: an id already spooled or failed is left as it is). Returns False if it was there
        already."""
        if self.holds(msg["id"]):
            return False
        if len(self.items()) >= self.max_items:
            raise SpoolFull("the spool holds %d messages (EXAMPLE_SPOOL_MAX_ITEMS)" % len(self.items()))
        name = "%020d-%s.json" % (time.time_ns(), _hash(msg["id"]))
        write_atomic(os.path.join(self.spool_dir, name), {"message": msg, "spooled_at": now().isoformat()})
        return True

    def load(self, name):
        with open(os.path.join(self.spool_dir, name), encoding="utf-8") as handle:
            item = json.load(handle)
        if not isinstance(item, dict) or not isinstance(item.get("message"), dict) or "id" not in item["message"]:
            raise ValueError("not a spool item")
        return item

    def age(self, name):
        return time.time() - os.stat(os.path.join(self.spool_dir, name)).st_mtime

    def done(self, name):
        os.unlink(os.path.join(self.spool_dir, name))
        _fsync_dir(self.spool_dir)

    def quarantine(self, name, reason):
        with open(os.path.join(self.failed_dir, name[:-5] + ".reason"), "w", encoding="utf-8") as handle:
            handle.write(reason[:500] + "\n")
        os.replace(os.path.join(self.spool_dir, name), os.path.join(self.failed_dir, name))
        _fsync_dir(self.failed_dir)
        _fsync_dir(self.spool_dir)
