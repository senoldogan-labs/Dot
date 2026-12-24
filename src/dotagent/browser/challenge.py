"""A Cloudflare challenge: the page a site shows before it lets a browser in (item 4071).

It answers 403 or 503 with ``cf-mitigated: challenge``, and its title says so in the browser's language. Turnstile
draws its checkbox in a frame of :data:`CHALLENGE_HOST` inside a closed shadow root, which no script of the page sees.
``browser_captcha`` presses it, and leaves a challenge that does not pass to the owner
(:mod:`dotagent.browser.handoff`).
"""

from urllib.parse import urlsplit

CHALLENGE_HOST: str = "challenges.cloudflare.com"
_STATUSES: frozenset[int] = frozenset({403, 503})
# What a challenge page's title holds: in English, and as a Turkish Chrome shows it.
_TITLES: tuple[str, ...] = (
    "just a moment",
    "performing security verification",
    "verify you are human",
    "bir dakika lütfen",
)


def challenge_answer(status: int, mitigated: str | None) -> bool:
    """Whether a page's answer is a challenge: ``status`` 403 or 503, with the header ``cf-mitigated: challenge``."""
    return status in _STATUSES and (mitigated or "").strip().lower() == "challenge"


def challenge_title(title: str) -> bool:
    """Whether ``title`` is that of a page that is still checking the browser."""
    lowered: str = title.casefold()
    return any(words in lowered for words in _TITLES)


def challenge_frame(url: str) -> bool:
    """Whether a frame on ``url`` is Cloudflare's own: the widget of Turnstile or of a challenge page."""
    return urlsplit(url).hostname == CHALLENGE_HOST
