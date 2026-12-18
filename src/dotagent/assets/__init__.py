"""What Dot carries that is no one surface's: the connected apps' logos (``plugin_logos``, item 3432), read by the
directory's listings, the sign-in callback page and the iPhone's asset catalog sync, and served at the address the
web interface has always used for them. They lived under the interface's files until the phone became the surface:
nothing that outlives it may read them from there."""

from pathlib import Path

# The folder of the logos: one SVG a service, named as the directory's listings name it, and their LICENSE.
PLUGIN_LOGOS_DIR: Path = Path(__file__).resolve().parent / "plugin_logos"
# The address the logos answer at, as the web interface has always asked for them (``marks.js``).
PLUGIN_LOGOS_PATH: str = "/icons/plugins"
