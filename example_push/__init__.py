"""example-push: the reference external adapter of the School OS adapter template.

It reads per-account page counters from a (synthetic) print accounting server's HTTP API and pushes them to School
OS's core.printers function over HTTPS. Python 3.8+, standard library only. The modules:

  config     the settings from the environment (example-push.env.example)
  vendor     the vendor's API client: the part a new adapter replaces
  messages   a vendor reading -> a message of the School OS function
  store      the durable state: spool, failed items, hold, status, the run lock
  protocol   the School OS HTTPS protocol: one request, its outcomes
  delivery   sending the spool: acknowledgements, retries with backoff, Retry-After
  log        journald-friendly output; never a secret
  cli        the commands (a run, --flush, --status, --check, --dry-run)
"""

# A checkout is no release: the release package carries its version on this line (tools/package.py).
VERSION = "0.0.0"
NAME = "example-push"
# The School OS function this adapter speaks and the contract version it sends (protocol/README.md).
FUNCTION = "core.printers"
FUNCTION_VERSION = "1.0"
