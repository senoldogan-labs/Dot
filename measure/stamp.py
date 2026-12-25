"""Puts the seconds since the start before each line."""

import sys
import time

began: float = time.monotonic()
for line in sys.stdin:
    sys.stdout.write(f"{time.monotonic() - began:7.1f} {line}")
