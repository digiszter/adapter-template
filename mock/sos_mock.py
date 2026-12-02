#!/usr/bin/env python3
"""A mock School OS receiver of the integration protocol v1 (protocol/README.md): the checks a real School OS makes,
in its order, for one or more bound function instances.

  mock/sos_mock.py [--port 8443] [--cert FILE --key FILE] [--binding core.printers/dev=TOKEN_FILE ...]
                   [--received FILE]

Over HTTPS with --cert/--key (the token is never sent unencrypted to a real host); plain HTTP otherwise, for the tests
on the loopback. The answers, in the order School OS checks:

  unknown function or instance       404 {"error"}
  no X-Integration-Token             401
  a wrong token                      403
  a body over max_bytes              413
  not JSON, not the envelope, another major version, a function minor above ours    400
  per message: not the function's schema, occurred_at over 300 s in the future      permanent
               an id already accepted (same function and instance)                   duplicate
               otherwise                                                              accepted

The tests drive it in-process (SosMock) and queue faults, one per request: "503" and "429" (with Retry-After),
"500", "transient", "permanent", "uncertain" (for every message), "wrong-id", "short" (fewer results), "no-version" and
"other-version" (an answer without the version or with another major; the messages are stored), "redirect",
"garbage" (200 that is not JSON), "drop" (the connection closes without an answer), "slow" (waits `delay` s).
--received writes every accepted message as one JSON line (the trials read it)."""

import argparse
import datetime
import hmac
import json
import os
import socket
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import schema  # noqa: E402

PREFIX = "/api/integration/v1/"
FUNCTIONS = {"core.printers": ("1.0", "core.printers-1.0.schema.json")}
REQUEST = schema.load("request.schema.json")


class _Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _future(occurred_at):
    at = schema.parse_datetime(occurred_at)
    return at is not None and (at - datetime.datetime.now(datetime.timezone.utc)).total_seconds() > 300


class SosMock:
    def __init__(self, bindings=None, host="127.0.0.1", port=0, cert=None, key=None, max_bytes=1048576,
                 received=None):
        # bindings: {"core.printers/dev": "token"}
        self.bindings = dict(bindings or {"core.printers/dev": "synthetic-dev-token"})
        self.max_bytes = max_bytes
        self.received_file = received
        self.faults = []
        self.delay = 0
        self.accepted = {}      # (binding, id) -> message
        self.requests = []      # (status, binding, number of messages)
        self.lock = threading.Lock()
        mock = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                self.reply(405, {"error": "POST only"})

            def do_POST(self):
                fault = mock.faults.pop(0) if mock.faults else None
                if fault == "drop":
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                if fault == "slow":
                    time.sleep(mock.delay)
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(min(length, mock.max_bytes + 1))
                status, answer, headers = mock.handle(self.path, self.headers.get("X-Integration-Token"), body, length,
                                                      fault)
                self.reply(status, answer, headers)

            def reply(self, status, answer, headers=None):
                raw = answer if isinstance(answer, bytes) else json.dumps(answer).encode("utf-8")
                self.send_response(status)
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = _Server((host, port), Handler)
        scheme = "http"
        if cert:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
            scheme = "https"
        self.url = "%s://%s:%d" % (scheme, host, self.server.server_address[1])
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def messages(self, binding="core.printers/dev"):
        return [m for (b, _), m in sorted(self.accepted.items(), key=lambda kv: kv[1]["occurred_at"]) if b == binding]

    def handle(self, path, token, body, length, fault=None):
        status, answer, headers = self._handle(path, token, body, length, fault)
        binding = path[len(PREFIX):] if path.startswith(PREFIX) else path
        count = len(answer.get("results", [])) if isinstance(answer, dict) else 0
        self.requests.append((status, binding, count))
        return status, answer, headers

    def _handle(self, path, token, body, length, fault):
        binding = path[len(PREFIX):] if path.startswith(PREFIX) else None
        if binding is None or binding not in self.bindings:
            return 404, {"error": "unknown integration instance"}, {}
        if not token:
            return 401, {"error": "missing token"}, {}
        if not hmac.compare_digest(token.encode("utf-8"), self.bindings[binding].encode("utf-8")):
            return 403, {"error": "wrong token"}, {}
        if fault == "503":
            return 503, {"error": "maintenance"}, {"Retry-After": "300"}
        if fault == "429":
            return 429, {"error": "too many requests"}, {"Retry-After": "2"}
        if fault == "500":
            return 500, {"error": "internal error"}, {}
        if fault == "redirect":
            return 307, {"error": "moved"}, {"Location": "https://192.0.2.20" + path}
        if fault == "garbage":
            return 200, b"<html>proxy error</html>", {}
        if length > self.max_bytes:
            return 413, {"error": "request too large"}, {}
        try:
            request = json.loads(body.decode("utf-8"))
        except ValueError:
            return 400, {"error": "not JSON"}, {}
        problems = schema.errors(request, REQUEST)
        if problems:
            return 400, {"error": "not the envelope: " + problems[0]}, {}
        function = binding.split("/")[0]
        version, schema_file = FUNCTIONS[function]
        major, minor = request["version"].split(".")
        ours = version.split(".")
        if major != ours[0] or int(minor) > int(ours[1]):
            return 400, {"error": "contract version %s is not supported (%s)" % (request["version"], version)}, {}
        data_schema = schema.load(schema_file)
        results = []
        with self.lock:
            for msg in request["messages"]:
                result = {"id": msg["id"]}
                if fault in ("transient", "permanent", "uncertain"):
                    result.update(outcome=fault, reason="injected %s" % fault)
                    if fault == "transient":
                        result["retry_after"] = 1
                elif fault == "wrong-id":
                    result.update(id=msg["id"] + "-other", outcome="accepted")
                else:
                    problems = schema.errors(msg["data"], data_schema)
                    if problems:
                        result.update(outcome="permanent", reason=problems[0][:200])
                    elif _future(msg["occurred_at"]):
                        result.update(outcome="permanent", reason="occurred_at is in the future")
                    elif (binding, msg["id"]) in self.accepted:
                        result.update(outcome="duplicate")
                    else:
                        self.accepted[(binding, msg["id"])] = msg
                        result.update(outcome="accepted")
                        self._record(binding, msg)
                results.append(result)
        if fault == "short":
            results = results[:-1]
        if fault == "no-version":
            return 200, {"results": results}, {}
        if fault == "other-version":
            return 200, {"version": "%d.0" % (int(ours[0]) + 1), "results": results}, {}
        return 200, {"version": version, "results": results}, {}

    def _record(self, binding, msg):
        if self.received_file:
            with open(self.received_file, "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"binding": binding, "message": msg}, sort_keys=True) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8443)
    parser.add_argument("--cert")
    parser.add_argument("--key")
    parser.add_argument("--binding", action="append", default=[],
                        help="FUNCTION/INSTANCE=TOKEN_FILE (default: core.printers/dev with a synthetic token)")
    parser.add_argument("--received")
    args = parser.parse_args(argv)
    bindings = {}
    for item in args.binding:
        name, _, token_file = item.partition("=")
        with open(token_file, encoding="utf-8") as handle:
            bindings[name] = handle.read().strip()
    mock = SosMock(bindings or None, args.host, args.port, args.cert, args.key, received=args.received)
    print("School OS mock on %s, bound: %s" % (mock.url, ", ".join(sorted(mock.bindings))), flush=True)
    try:
        mock.server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
