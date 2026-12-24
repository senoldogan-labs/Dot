"""Which Chrome Dot's browser runs on (item 2774).

While any process of an app bundle runs, macOS takes that app for running: a click on its Dock icon, or a link opened in
the default browser, then brings forward the windowless instance and shows nothing. So Dot keeps its processes out of
the owner's own Google Chrome app:

- the browser Dot's sessions run on is a real Chrome (sites such as Google refuse automated or test browsers), and
  ``[browser] channel`` says which: ``chrome`` (the default, the same Google Chrome the owner uses), ``chrome-beta`` or
  ``chrome-canary``. Dot runs a copy of it from its own home, which macOS takes for another app (item 4091,
  :mod:`dotagent.browser.own_app`);
- a throwaway browser with no profile (``dotx doctor``'s launch check) runs on Playwright's bundled Chromium
  (:func:`throwaway_channel`), where it is installed.

Dot's own sessions, headless ones too, stay on the channel: Playwright's Chromium is older than the owner's stable
Chrome, and an older Chromium that opens a profile a newer Chrome last wrote drops its cookies, for good (measured on
2026-12-07: a cookie stable Chrome 158 saved was gone in Chromium 151, and still gone when Chrome 158 opened the profile
again).
"""

from pathlib import Path

# The channels whose Chrome is an app in /Applications, with the name of the app and of its program.
_APPS: dict[str, str] = {
    "chrome": "Google Chrome",
    "chrome-beta": "Google Chrome Beta",
    "chrome-canary": "Google Chrome Canary",
}

CHROME_CHANNELS: tuple[str, ...] = tuple(_APPS)
APPLICATIONS: Path = Path("/Applications")
DEFAULT_CHANNEL: str = "chrome"
# Playwright's channel for its bundled full Chromium.
BUNDLED_CHANNEL: str = "chromium"


def is_real_chrome(channel: str) -> bool:
    """Whether ``channel`` is a Chrome app of the owner's (not Playwright's bundled Chromium, nor another browser)."""
    return channel in _APPS


def chrome_app(channel: str) -> Path:
    """The app of the Chrome ``channel`` names, ``/Applications/Google Chrome.app`` for ``chrome``."""
    return APPLICATIONS / f"{_APPS.get(channel, _APPS[DEFAULT_CHANNEL])}.app"


def chrome_binary(channel: str) -> Path:
    """The program inside :func:`chrome_app`, which the sign-in window starts."""
    name: str = _APPS.get(channel, _APPS[DEFAULT_CHANNEL])
    return chrome_app(channel) / "Contents" / "MacOS" / name


def throwaway_channel(channel: str, bundled_installed: bool) -> str:
    """The channel a throwaway browser with no profile of Dot's launches on: Playwright's bundled Chromium (the
    ``chromium`` channel) for a Chrome app's channel when it is installed (``uv run playwright install chromium``), so
    that no process of the owner's Chrome app starts; ``channel`` otherwise."""
    if bundled_installed and is_real_chrome(channel):
        return BUNDLED_CHANNEL
    return channel
