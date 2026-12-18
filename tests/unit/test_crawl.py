"""The pure parts of the crawler and of typed extraction: scopes, links, the frontier, the shell rule, robots rules,
the extraction tool and the check of its answer."""

from dotagent.web import crawl as web_crawl
from dotagent.web.crawl import (
    Scope,
    in_scope,
    looks_like_shell,
    normalized,
    page_links,
    plan_frontier,
    robots_rules,
    scope_of,
)
from dotagent.web.extract import FieldSpec, checked_extraction, extraction_tool

SITE: str = "https://docs.example.com"
HTML: str = """<!doctype html><html><head><base href="/guide/"></head><body>
<a href="intro.html">Intro</a> <a href="/guide/setup.html#top">Setup</a> <a href="intro.html">Again</a>
<a href="https://other.example.org/x">Other</a> <a href="mailto:a@b.c">Mail</a> <a href="javascript:void(0)">JS</a>
<a href="/blog/post">Blog</a></body></html>"""


def test_links_are_absolute_without_fragments_and_each_once() -> None:
    assert page_links(HTML, f"{SITE}/guide/") == (
        f"{SITE}/guide/intro.html",
        f"{SITE}/guide/setup.html",
        "https://other.example.org/x",
        f"{SITE}/blog/post",
    )
    assert normalized("HTTPS://Docs.Example.com") == "https://docs.example.com/"


def test_a_scope_is_the_folder_or_the_host_and_the_frontier_stays_in_it() -> None:
    prefix: Scope = scope_of("prefix", f"{SITE}/guide/intro.html")
    assert prefix.url == f"{SITE}/guide/"
    assert scope_of("prefix", f"{SITE}/guide/").url == f"{SITE}/guide/"
    host: Scope = scope_of("host", f"{SITE}/guide/intro.html")
    assert host.url == f"{SITE}/"
    links = page_links(HTML, f"{SITE}/guide/")
    assert plan_frontier(links, prefix, ()) == (f"{SITE}/guide/intro.html", f"{SITE}/guide/setup.html")
    assert plan_frontier(links, host, (f"{SITE}/guide/intro.html",)) == (
        f"{SITE}/guide/setup.html",
        f"{SITE}/blog/post",
    )
    assert not in_scope("http://docs.example.com/guide/x", prefix)


def test_a_thin_page_with_the_scripts_of_an_app_is_a_shell() -> None:
    shell: bytes = b"<html><script></script><script></script><script></script><div id=app></div></html>"
    assert looks_like_shell(shell, 10)
    assert not looks_like_shell(shell, 5000)
    assert not looks_like_shell(b"<html><script></script><p>short</p></html>", 10)


def test_robots_rules_are_read_and_an_empty_file_allows_everything() -> None:
    rules = robots_rules("User-agent: *\nDisallow: /private/\n")
    assert rules.can_fetch("Dot", f"{SITE}/guide/")
    assert not rules.can_fetch("Dot", f"{SITE}/private/x")
    assert robots_rules("").can_fetch("Dot", f"{SITE}/private/x")


FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec(name="price", description="The price with its currency."),
    FieldSpec(name="weight", description="The weight in grams."),
)
TEXT: str = "The Lamp costs 24,90 EUR and weighs about 800 g."


def test_the_extraction_tool_requires_every_field_as_a_value_and_a_quote() -> None:
    tool = extraction_tool(FIELDS)
    assert tool.parameters["required"] == ["price", "weight"]
    price = tool.parameters["properties"]["price"]  # type: ignore[index]
    assert price["required"] == ["value", "quote"]  # type: ignore[index]


def test_a_quote_that_is_in_the_source_verifies_the_value_and_one_that_is_not_does_not() -> None:
    extraction = checked_extraction(
        "page",
        TEXT,
        FIELDS,
        {
            "price": {"value": "24,90 EUR", "quote": "costs  24,90 eur"},
            "weight": {"value": "900 g", "quote": "weighs 900 g"},
        },
    )
    assert extraction.fields["price"].verified
    assert extraction.fields["price"].value == "24,90 EUR"
    assert not extraction.fields["weight"].verified
    empty = checked_extraction("page", TEXT, FIELDS[:1], {"price": {"value": "", "quote": ""}})
    assert (empty.fields["price"].value, empty.fields["price"].verified) == ("", False)


def test_an_answer_that_is_not_a_value_and_a_quote_keeps_its_value_unverified() -> None:
    extraction = checked_extraction(
        "page",
        TEXT,
        [*FIELDS, FieldSpec(name="stock", description="How many are left.")],
        {"price": {"value": "x"}, "weight": "900 g", "stock": 3},
    )
    fields = extraction.fields
    assert [
        (fields[name].value, fields[name].quote, fields[name].verified) for name in ("price", "weight", "stock")
    ] == [
        ("x", "", False),
        ("900 g", "", False),
        ("3", "", False),
    ]
    as_text = checked_extraction(
        "page", TEXT, FIELDS[:1], {"price": '{"value": "24,90 EUR", "quote": "costs 24,90 eur"}'}
    )
    assert (as_text.fields["price"].value, as_text.fields["price"].verified) == ("24,90 EUR", True)
    missing = checked_extraction("page", TEXT, FIELDS, {"price": {"value": "24,90 EUR", "quote": "costs 24,90 eur"}})
    assert (missing.fields["weight"].value, missing.fields["weight"].verified) == ("", False)


def test_robots_report_and_placed_reads_keep_readable_hosts_and_start_redirects() -> None:
    rules = robots_rules("User-agent: *\nDisallow: /private/\n")
    report = web_crawl._robots_report(
        {"docs.example.com": rules, "noread.example.com": None},
        (f"{SITE}/private/a", f"{SITE}/private/b", f"{SITE}/private/a"),
    )
    assert report.hosts == ("docs.example.com",)
    assert report.disallowed == (f"{SITE}/private/a", f"{SITE}/private/b")
    prefix: Scope = scope_of("prefix", f"{SITE}/guide/")
    moved_page = web_crawl.CrawledPage(
        url=f"{SITE}/welcome",
        depth=0,
        status=200,
        kind="html",
        title="Welcome",
        description="",
        text="hello",
        links=(),
        rendered=False,
        truncated=False,
        problem="",
    )
    assert web_crawl._place_read(moved_page, 0, prefix) == (moved_page, prefix, "")
    skipped, kept_scope, note = web_crawl._place_read(moved_page, 1, prefix)
    assert isinstance(skipped, web_crawl.SkippedPage) and "redirect led to it" in skipped.reason
    assert (kept_scope, note) == (prefix, "")


def test_read_helpers_decide_rendering_decode_text_and_assemble_pages() -> None:
    shell: bytes = b"<html><script></script><script></script><script></script><p>hi</p></html>"
    assert web_crawl._needs_render("html", "always", b"<p>full</p>", 5000)
    assert not web_crawl._needs_render("pdf", "always", shell, 10)
    assert web_crawl._needs_render("html", "auto", shell, 10)
    assert not web_crawl._needs_render("html", "never", shell, 10)
    doc = web_crawl.FetchedDocument(
        url=f"{SITE}/notes.txt",
        status=200,
        media_type="text/plain",
        charset="utf-8",
        body=b"plain text body",
        truncated=False,
        redirected_from=(),
    )
    extracted = web_crawl._extract_text(doc)
    assert extracted.kind == "text"
    assert extracted.page.text == "plain text body"
    assert extracted.links == ()
    kept = web_crawl._crawled_page(doc, 1, extracted, "", "no browser", 10)
    assert (kept.text, kept.rendered, kept.truncated, kept.problem) == ("plain text", False, True, "no browser")
    shown = web_crawl._crawled_page(doc, 1, extracted, "rendered text", "", 10)
    assert (shown.text, shown.rendered, shown.truncated, shown.problem) == ("rendered t", True, True, "")
