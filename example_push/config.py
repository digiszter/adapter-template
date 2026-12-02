"""The settings, from the environment (the instance's env file, read by systemd; example-push.env.example lists them).
A wrong or missing setting is a ConfigError: nothing is read or sent, exit code 2."""

import os
import re
import urllib.parse

# A token never goes over plain HTTP: School OS is reached over https only. The tests' fake School OS on the loopback
# turns this on in the code itself; no setting can.
ALLOW_HTTP = False

INSTANCE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
DEVICE = re.compile(r"^[0-9A-Za-z._:-]{1,40}$")


class ConfigError(Exception):
    """A setting is missing or wrong."""


def _int(name, default, minimum=0, maximum=None):
    raw = os.environ.get(name, "").strip()
    if raw == "":
        return default
    if not re.match(r"^\d+$", raw) or int(raw) < minimum or (maximum is not None and int(raw) > maximum):
        raise ConfigError("%s must be a whole number from %d%s" % (name, minimum, "" if maximum is None else " to %d" % maximum))
    return int(raw)


def _file(name):
    path = os.environ.get(name, "").strip()
    if path and not os.path.isfile(path):
        raise ConfigError("%s: %s is not a readable file" % (name, path))
    return path or None


def load(need_school_os=True):
    """The settings as a dict. need_school_os: School OS's address and the binding must be set (not for the commands
    that only read the vendor)."""
    vendor = os.environ.get("EXAMPLE_URL", "").strip().rstrip("/")
    parts = urllib.parse.urlsplit(vendor)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigError("EXAMPLE_URL must be the print server's http:// or https:// address")
    devices = [d for d in re.split(r"[,\s]+", os.environ.get("EXAMPLE_DEVICES", "").strip()) if d]
    for device in devices:
        if not DEVICE.match(device):
            raise ConfigError("EXAMPLE_DEVICES: %r is not a device id (1-40 of 0-9 A-Z a-z . _ : -)" % device)
    state = os.environ.get("EXAMPLE_STATE_DIR") or os.environ.get("STATE_DIRECTORY", "").split(":")[0]
    if not state:
        raise ConfigError("no state directory (StateDirectory= of the unit, or EXAMPLE_STATE_DIR)")
    if not os.environ.get("EXAMPLE_API_KEY", ""):
        raise ConfigError("EXAMPLE_API_KEY is not set")
    cfg = {
        "vendor_url": vendor,
        "vendor_key": os.environ["EXAMPLE_API_KEY"],
        "vendor_ca": _file("EXAMPLE_CA_FILE"),
        "devices": devices,
        "state": state,
        "batch": _int("EXAMPLE_BATCH", 20, 1, 100),
        "attempts": _int("EXAMPLE_SEND_ATTEMPTS", 3, 1, 10),
        "first_wait": _int("EXAMPLE_FIRST_WAIT", 5, 1),
        "max_wait": _int("EXAMPLE_MAX_WAIT", 120, 1),
        "timeout": _int("EXAMPLE_HTTP_TIMEOUT", 60, 1, 600),
        "max_items": _int("EXAMPLE_SPOOL_MAX_ITEMS", 500, 1),
        "max_age_days": _int("EXAMPLE_SPOOL_MAX_AGE_DAYS", 30, 1),
        "alert_hours": _int("EXAMPLE_ALERT_HOURS", 24, 1),
    }
    if not need_school_os:
        return cfg
    url = os.environ.get("SOS_URL", "").strip().rstrip("/")
    parts = urllib.parse.urlsplit(url)
    if not parts.hostname or (parts.scheme != "https" and not (ALLOW_HTTP and parts.scheme == "http")):
        raise ConfigError("SOS_URL must be an https:// address (the token is never sent unencrypted)")
    if parts.path or parts.query or parts.fragment:
        raise ConfigError("SOS_URL: only the scheme, host and port of School OS (no path)")
    instance = os.environ.get("SOS_INSTANCE", "").strip()
    if not INSTANCE.match(instance):
        raise ConfigError("SOS_INSTANCE: the School OS binding's instance, 1-40 of a-z 0-9 _ (a letter first)")
    if not os.environ.get("SOS_TOKEN", ""):
        raise ConfigError("SOS_TOKEN is not set")
    cfg.update(url=url, instance=instance, token=os.environ["SOS_TOKEN"], ca=_file("SOS_CA_FILE"))
    return cfg
