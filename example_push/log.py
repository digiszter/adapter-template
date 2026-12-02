"""Output for the journal. Under systemd (JOURNAL_STREAM is set) every line starts with its syslog priority (<6> info,
<4> warning, <3> alert), which journald reads as the entry's priority: `journalctl -p warning` shows only what needs
attention. An alert also starts with "ALERT:" and makes the run's exit code 1, so the unit becomes failed.

Nothing secret is ever logged: tokens, keys and passwords are never put into a message, and the vendor's and School
OS's answers are logged only as a status code and a short, bounded reason."""

import os
import sys

INFO, WARNING, ALERT = 6, 4, 3


def _journal():
    return bool(os.environ.get("JOURNAL_STREAM"))


def emit(priority, text, stream=None):
    stream = stream or (sys.stdout if priority == INFO else sys.stderr)
    prefix = "<%d>" % priority if _journal() else ""
    stream.write("%s%s\n" % (prefix, text))
    stream.flush()


def info(text):
    emit(INFO, text)


def warning(text):
    emit(WARNING, text)


def alert(text):
    emit(ALERT, "ALERT: " + text)


def bounded(text, limit=200):
    """A reason from a remote answer, one line and at most `limit` characters."""
    text = " ".join(str(text or "").split())
    return text[:limit]
