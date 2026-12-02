"""The School OS integration protocol v1 over HTTPS (protocol/README.md): one request with up to 100 messages,

  POST <SOS_URL>/api/integration/v1/<function>/<instance>
  X-Integration-Token: <the binding's own credential>
  {"version": "<function contract version>", "messages": [{"id", "occurred_at", "data"}, ...]}

and its answer: 200 with one result per message, in the request's order ({"id", "outcome", "reason"?,
"retry_after"?}), or an error status with {"error": "..."}.

send() turns the answer into per-message outcomes or raises:
  Transient  the host did not take the request now (429, 503, other 5xx, no answer, an answer that is not the
             contract's): keep every message, try again later (retry_after: what the host asked for)
  Refused    the host refuses every message the same way (400, 401, 403, 404, 413, a redirect, an acknowledgement for
             another message id): keep every message, stop sending, alert; a person must fix the cause
"""

import http.client
import json
import re
import socket
import ssl
import urllib.error
import urllib.request

from . import FUNCTION, FUNCTION_VERSION, NAME, VERSION
from .log import bounded

OUTCOMES = ("accepted", "duplicate", "transient", "permanent", "uncertain")
MAX_ANSWER = 4 * 1024 * 1024


class Transient(Exception):
    def __init__(self, reason, retry_after=None):
        Exception.__init__(self, reason)
        self.retry_after = retry_after


class Refused(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is never followed: it would take the token to another address. It comes back as its own 3xx
    status, which send() refuses."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def opener(ca_file=None):
    handlers = [_NoRedirect()]
    if ca_file:
        handlers.append(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=ca_file)))
    return urllib.request.build_opener(*handlers)


def seconds(value):
    """A Retry-After (header or result field) in seconds, 1-86400; None if it is not a number."""
    try:
        return min(max(1, int(str(value).strip())), 86400)
    except (TypeError, ValueError):
        return None


def endpoint(cfg):
    return "%s/api/integration/v1/%s/%s" % (cfg["url"], FUNCTION, cfg["instance"])


def post(cfg, payload, transport=None):
    """(status, parsed body or None, Retry-After header). No answer at all is Transient."""
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    request = urllib.request.Request(endpoint(cfg), data=body, method="POST", headers={
        "Content-Type": "application/json", "Accept": "application/json", "User-Agent": "%s/%s" % (NAME, VERSION),
        "X-Integration-Token": cfg["token"]})
    try:
        with (transport or opener(cfg.get("ca"))).open(request, timeout=cfg["timeout"]) as response:
            return response.status, _json(response.read(MAX_ANSWER)), response.headers.get("Retry-After")
    except urllib.error.HTTPError as e:
        with e:
            return e.code, _json(e.read(MAX_ANSWER)), e.headers.get("Retry-After") if e.headers else None
    except ssl.SSLCertVerificationError as e:
        raise Refused("School OS's certificate is not trusted (%s); SOS_CA_FILE names a test CA" % bounded(e.verify_message, 80))
    except (urllib.error.URLError, http.client.HTTPException, socket.timeout, ConnectionError, OSError) as e:
        reason = getattr(e, "reason", None) or e.__class__.__name__
        if isinstance(reason, ssl.SSLCertVerificationError):
            raise Refused("School OS's certificate is not trusted (%s); SOS_CA_FILE names a test CA"
                          % bounded(reason.verify_message, 80))
        raise Transient("no answer from School OS (%s)" % bounded(reason, 80))


def _json(raw):
    try:
        return json.loads(raw.decode("utf-8") or "null")
    except ValueError:
        return None


def send(cfg, messages, transport=None):
    """One request: [(outcome, reason, retry_after)] in the messages' order."""
    status, body, retry = post(cfg, {"version": FUNCTION_VERSION, "messages": messages}, transport)
    error = body.get("error") if isinstance(body, dict) and isinstance(body.get("error"), str) else ""
    if status == 200:
        version = body.get("version") if isinstance(body, dict) else None
        if not isinstance(version, str) or not re.match(r"^[0-9]+\.[0-9]+$", version) \
                or version.split(".")[0] != FUNCTION_VERSION.split(".")[0]:
            # not the contract's answer: it acknowledges nothing
            raise Transient("School OS's answer is not the contract's (no version %s.x)" % FUNCTION_VERSION.split(".")[0])
        results = body.get("results")
        if not isinstance(results, list) or len(results) != len(messages):
            raise Transient("School OS's answer is not the contract's (no result per message)")
        out = []
        for msg, result in zip(messages, results):
            result = result if isinstance(result, dict) else {}
            if result.get("id") != msg["id"]:
                # an acknowledgement of another message says nothing of this one
                raise Refused("School OS answered for another message id than %s" % msg["id"])
            outcome = result.get("outcome")
            if outcome not in OUTCOMES:
                raise Transient("School OS's answer for %s has no known outcome" % msg["id"])
            out.append((outcome, bounded(result.get("reason")), seconds(result.get("retry_after"))))
        return out
    if status in (429, 503) or status >= 500:
        raise Transient("School OS: HTTP %d %s" % (status, bounded(error)), seconds(retry))
    raise Refused("School OS: HTTP %d %s" % (status, bounded(error)))
