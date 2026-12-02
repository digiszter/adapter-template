#!/usr/bin/env python3
"""example-push: the reference external adapter of the School OS adapter template (README.md). The program is the
example_push package next to this file; this is its entry point for the units and for sos-adapter's check."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from example_push.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
