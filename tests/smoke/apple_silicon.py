"""What Dot does only on an Apple silicon Mac: the voice of Talk to Dot has no build for an Intel one
(``cadence-voice`` in pyproject.toml), and the daemon says so there. The gate's macOS jobs run on Intel Macs (item
4070); Linux and the night's run on Apple silicon run these tests. The mark stands on a test that opens a voice
session, never on a whole file that holds others: what a spoken request may do is checked on every Mac."""

import platform
import sys

import pytest

needs_the_voice: pytest.MarkDecorator = pytest.mark.skipif(
    sys.platform == "darwin" and platform.machine() != "arm64", reason="Talk to Dot needs a Mac with Apple silicon"
)
