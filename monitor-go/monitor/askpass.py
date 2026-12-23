#!/usr/bin/python3 -I
"""Deliver one SSH password from a short-lived private runtime file."""

import os
import sys

if __name__ == "__main__":
    if len(sys.argv) != 2 or "password" not in sys.argv[1].lower():
        sys.exit(1)
    with open(os.environ["MONITOR_INPUT"], "rb") as f:
        os.unlink(f.name)
        sys.stdout.buffer.write(f.read(4096) + b"\n")
