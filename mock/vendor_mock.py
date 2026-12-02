#!/usr/bin/env python3
"""A mock of the synthetic vendor's API (example_push/vendor.py documents it), serving mock/data/vendor.json.

  mock/vendor_mock.py [--port 8081] [--key KEY | --key-file FILE] [--live] [--data FILE]

--live: every measurement is the current minute and every account's counters grow by the minutes since the data's
time, so each run of the adapter finds a new measurement. The tests drive it in-process (VendorMock) and switch on the
faults they need: `down` (HTTP 500), `garbage` (not JSON), `wrong` (JSON of another shape), `slow` (answers after
`delay` seconds), `redirect`, `fail_device` (one device's counters answer 500)."""

import argparse
import copy
import datetime
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data", "vendor.json")


class _Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class VendorMock:
    def __init__(self, key="synthetic-vendor-key", data=DATA, live=False, host="127.0.0.1", port=0):
        with open(data, encoding="utf-8") as handle:
            self.data = json.load(handle)
        self.key = key
        self.live = live
        self.fault = None
        self.fail_device = None
        self.delay = 0
        self.requests = []
        mock = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                mock.requests.append(self.path)
                status, body, headers = mock.answer(self.path, self.headers.get("X-Api-Key"))
                if mock.delay:
                    time.sleep(mock.delay)
                raw = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = _Server((host, port), Handler)
        self.url = "http://%s:%d" % (host, self.server.server_address[1])
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def counters(self, device):
        reading = copy.deepcopy(self.data["counters"][device])
        reading["device"] = device
        if self.live:
            base = datetime.datetime.fromisoformat(reading["measured_at"])
            now = datetime.datetime.now().astimezone().replace(second=0, microsecond=0)
            grow = max(0, int((now - base).total_seconds() // 60))
            reading["measured_at"] = now.isoformat()
            for account in reading["accounts"]:
                account["printed"]["mono"] += grow
        return reading

    def answer(self, path, key):
        if key != self.key:
            return 401, {"error": "unknown API key"}, {}
        if self.fault == "down":
            return 500, {"error": "internal error"}, {}
        if self.fault == "garbage":
            return 200, b"<html>maintenance</html>", {}
        if self.fault == "redirect":
            return 302, {}, {"Location": "http://192.0.2.10/elsewhere"}
        if self.fault == "wrong":
            return 200, {"items": []}, {}
        if path == "/api/v1/devices":
            return 200, {"devices": self.data["devices"]}, {}
        prefix, suffix = "/api/v1/devices/", "/counters"
        if path.startswith(prefix) and path.endswith(suffix):
            device = path[len(prefix):-len(suffix)]
            if device == self.fail_device:
                return 500, {"error": "device not reachable"}, {}
            if device in self.data["counters"]:
                return 200, self.counters(device), {}
        return 404, {"error": "not found"}, {}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8081)
    parser.add_argument("--key", default="synthetic-vendor-key")
    parser.add_argument("--key-file")
    parser.add_argument("--data", default=DATA)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args(argv)
    key = open(args.key_file).read().strip() if args.key_file else args.key
    mock = VendorMock(key, args.data, args.live, args.host, args.port)
    print("vendor mock on %s (live: %s)" % (mock.url, args.live), flush=True)
    try:
        mock.server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
