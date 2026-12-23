"""What a browser may play where Dot serves it. The web interface is gone (item 3853), so no page of Dot's own plays
media: the policy of an answer of the API loads nothing, media included (no ``media-src``, so ``default-src 'none'``
holds). A page a run showed plays only what it made itself (item 1992, the owner approved the line on 2026-11-27):
``media-src data: blob:`` and no other source, so no site's address plays."""

from dotagent.server.guard import PAGE_HEADERS, SECURITY_HEADERS


def _directives(headers: tuple[tuple[str, str], ...]) -> dict[str, str]:
    policy: str = dict(headers)["Content-Security-Policy"]
    return {
        name: value.strip()
        for name, _, value in (part.strip().partition(" ") for part in policy.split(";") if part.strip())
    }


def test_the_api_policy_plays_no_media_and_a_shown_page_plays_only_what_it_made() -> None:
    api: dict[str, str] = _directives(SECURITY_HEADERS)
    assert "media-src" not in api
    assert api["default-src"] == "'none'"
    assert "*" not in dict(SECURITY_HEADERS)["Content-Security-Policy"]
    shown: dict[str, str] = _directives(PAGE_HEADERS)
    assert shown["media-src"] == "data: blob:"
    assert shown["default-src"] == "'none'"
    assert "*" not in dict(PAGE_HEADERS)["Content-Security-Policy"]
