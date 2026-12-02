"""The vendor's API client: the one part that knows the device or server the adapter reads. A new adapter replaces
this module (and messages.py); the rest stays.

The synthetic vendor here is a print accounting server with a small JSON API (mock/vendor_mock.py serves it):

  GET /api/v1/devices                        {"devices": [{"id": "mfp-1", "model": "Example 4000"}, ...]}
  GET /api/v1/devices/<id>/counters          {"device": "mfp-1", "measured_at": "<ISO 8601 with offset>",
                                              "complete": true, "accounts": [{"account": "...", "mail": "...",
                                              "printed": {"mono": N, "colour": N}, "copied": {...}, "scanned": N}]}

Every request carries the API key (X-Api-Key). A redirect is never followed (it would take the key elsewhere). The
client only reads; it checks the answer's shape and raises VendorError for anything else, so one device's failure
does not stop the others."""

import http.client
import json
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request

from . import NAME, VERSION
from .log import bounded

MAX_ANSWER = 8 * 1024 * 1024


class VendorError(Exception):
    """This reading failed (unreachable, refused, or not the documented answer): try again on the next run."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _opener(ca_file):
    handlers = [_NoRedirect()]
    if ca_file:
        handlers.append(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=ca_file)))
    return urllib.request.build_opener(*handlers)


class VendorClient:
    def __init__(self, base_url, api_key, timeout=60, ca_file=None):
        self.base = base_url.rstrip("/")
        self.key = api_key
        self.timeout = timeout
        self.opener = _opener(ca_file)

    def _get(self, path):
        request = urllib.request.Request(self.base + path, headers={
            "Accept": "application/json", "X-Api-Key": self.key, "User-Agent": "%s/%s" % (NAME, VERSION)})
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read(MAX_ANSWER + 1)
        except urllib.error.HTTPError as e:
            e.close()
            raise VendorError("%s: HTTP %d" % (path, e.code))
        except (urllib.error.URLError, http.client.HTTPException, socket.timeout, ConnectionError, OSError) as e:
            raise VendorError("%s: no answer (%s)" % (path, bounded(getattr(e, "reason", None) or e.__class__.__name__, 80)))
        if len(raw) > MAX_ANSWER:
            raise VendorError("%s: the answer is larger than %d bytes" % (path, MAX_ANSWER))
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            raise VendorError("%s: the answer is not JSON" % path)

    def devices(self):
        """[{"id", "model"}] of every device the server knows."""
        body = self._get("/api/v1/devices")
        items = body.get("devices") if isinstance(body, dict) else None
        if not isinstance(items, list) or not all(isinstance(d, dict) and isinstance(d.get("id"), str) for d in items):
            raise VendorError("/api/v1/devices: not the documented answer")
        return [{"id": d["id"], "model": d.get("model") if isinstance(d.get("model"), str) else None} for d in items]

    def counters(self, device):
        """One measurement of a device: {"device", "measured_at", "complete", "accounts": [...]}."""
        path = "/api/v1/devices/%s/counters" % urllib.parse.quote(device, safe="")
        body = self._get(path)
        if not isinstance(body, dict) or body.get("device") != device or not isinstance(body.get("measured_at"), str) \
                or not isinstance(body.get("accounts"), list):
            raise VendorError("%s: not the documented answer" % path)
        for account in body["accounts"]:
            if not isinstance(account, dict) or not isinstance(account.get("account"), str) \
                    or not isinstance(account.get("printed"), dict):
                raise VendorError("%s: an account without its id or printed counters" % path)
        return body
