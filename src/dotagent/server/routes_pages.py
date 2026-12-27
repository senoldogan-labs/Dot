"""The pages that runs showed (``show_page``), served at ``/pages/<id>`` for the phone to show in the chat.

The daemon serves a page as the run wrote it, after a style of its own, and the guard sandboxes it (``PAGE_HEADERS``):
its origin is opaque, so its scripts reach nothing of Dot's. The style gives the page the CSS variables of
:data:`THEME_VARIABLES`; the phone writes its own look over them, in ``#dot-theme``, from a script world the page
cannot reach (``ShownPageStyle.swift``). A tap on a link of the page, or on an element with ``data-answer`` (item 658),
is read there too (``PageTap.swift``, item 3923): the page itself has no way to talk to Dot.
"""

import re
from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from dotagent.agent.pages import LAYOUT_VARIABLES, PAGES_PREFIX, THEME_VARIABLES
from dotagent.server.context import ServerContext
from dotagent.store.models import ShownPage

# What the page is drawn with before its own styles: Dot's colours, type, spacing and corners for light and dark, on
# the background of the conversation, in the conversation's column (item 2672). The page sits in the conversation, so no
# scrollbar of its own shows, and its headings, tables, code and boxes are the chat's. Its pictures and drawings shrink
# with the column; code wider than the column scrolls in its own box, never the page sideways. A table is a block of
# its own for the same reason: a table's min-content width can pass the column, and then the table scrolls, not the
# page.
_RULES: str = """
*,*::before,*::after{box-sizing:border-box}
html{background:var(--background);color:var(--foreground);font-family:var(--font-sans);font-size:var(--text-md);
line-height:var(--leading-md);-webkit-text-size-adjust:100%;scrollbar-width:none}
html::-webkit-scrollbar{display:none}
body{margin:0;padding:var(--space-4);font-weight:var(--weight-text);-webkit-font-smoothing:antialiased;text-wrap:pretty;
overflow-wrap:break-word}
h1,h2,h3,h4{margin:0 0 var(--space-2);font-weight:var(--weight-title);letter-spacing:var(--tracking-title);
text-wrap:balance}
h1{font-size:var(--text-2xl);line-height:var(--leading-2xl)}
h2{font-size:var(--text-xl);line-height:var(--leading-xl)}
h3{font-size:var(--text-lg);line-height:var(--leading-lg)}
h4{font-size:var(--text-md);line-height:var(--leading-md)}
p,ul,ol,dl,blockquote,figure,pre,table{margin:0 0 var(--space-3)}
p:last-child,ul:last-child,ol:last-child,dl:last-child,blockquote:last-child,figure:last-child,pre:last-child,
table:last-child{margin-block-end:0}
small{font-size:var(--text-xs);line-height:var(--leading-xs)}
strong,b{font-weight:var(--weight-label)}
a{color:var(--accent);text-decoration:underline;text-underline-offset:2px}
code,kbd,samp{font-family:var(--font-mono);font-size:var(--text-sm)}
pre{overflow-x:auto;overflow-wrap:normal;padding:var(--space-3);border-radius:var(--radius-sm);background:var(--muted);
font-size:var(--text-sm);line-height:var(--leading-sm)}
pre code{font-size:inherit}
figure{margin:0 0 var(--space-3)}
figcaption{margin-top:var(--space-1);color:var(--muted-foreground);font-size:var(--text-xs);line-height:var(--leading-xs)}
img,svg,video,canvas{max-width:100%;height:auto}
table{display:block;max-width:100%;overflow-x:auto;width:100%;border-collapse:collapse;font-size:var(--text-sm);
line-height:var(--leading-sm);font-variant-numeric:tabular-nums}
table:where([data-dot-spread]){display:table}
caption{caption-side:top;padding:0 0 var(--space-2);color:var(--muted-foreground);font-size:var(--text-xs);
text-align:start}
th,td{padding:var(--space-2) var(--space-3);border-bottom:1px solid var(--border);text-align:start;vertical-align:top;
overflow-wrap:break-word}
th{color:var(--muted-foreground);font-size:var(--text-xs);line-height:var(--leading-xs);font-weight:var(--weight-label)}
tbody tr:last-child td{border-bottom:0}
hr{border:0;border-top:1px solid var(--border);margin:var(--space-4) 0}
blockquote{margin:0 0 var(--space-3);padding-left:var(--space-3);border-left:3px solid var(--border);
color:var(--muted-foreground)}
ul,ol{padding-left:var(--space-5)}
li+li{margin-top:var(--space-1)}
dt{font-weight:var(--weight-label)}
dd{margin:0 0 var(--space-2)}
input,button,select,textarea{font:inherit}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
::selection{background:var(--accent);color:var(--accent-foreground)}
.card{background:var(--card);border:1px solid var(--border);border-radius:var(--radius-section);
padding:var(--space-4)}
"""
# A plan or a ranked list (item 2458, the owner's reference of 2026-12-02): the line that matters in a blue callout,
# and numbered steps on a thin line, each a bold title over a short detail with its links.
_PLAN_RULES: str = """
.callout{margin:var(--space-4) 0;padding:var(--space-3) var(--space-4);border-left:3px solid var(--chart-1);
border-radius:var(--radius);background:color-mix(in srgb,var(--chart-1) 10%,transparent)}
.callout>strong:first-child{display:block;margin-bottom:var(--space-half)}
ol.steps{list-style:none;counter-reset:step;margin:var(--space-4) 0;padding:0}
ol.steps>li{counter-increment:step;position:relative;padding:0 0 var(--space-4) 40px;color:var(--muted-foreground)}
ol.steps>li::before{content:counter(step);position:absolute;left:0;top:0;width:24px;height:24px;
box-sizing:border-box;border:1px solid var(--border);border-radius:50%;display:grid;place-items:center;
font-size:var(--text-xs);font-weight:var(--weight-label);color:var(--foreground)}
ol.steps>li:not(:last-child)::after{content:"";position:absolute;left:12px;top:30px;bottom:6px;width:1px;
background:var(--border)}
ol.steps>li>strong:first-child{display:block;margin-bottom:var(--space-half);color:var(--foreground);
font-size:var(--text-lg);line-height:var(--leading-lg);font-weight:var(--weight-label)}
:is(.callout,ol.steps) a{color:inherit;text-underline-offset:2px}
@media (max-width:480px){body{padding:var(--space-3)}
h1{font-size:var(--text-xl);line-height:var(--leading-xl)}
th,td{padding:var(--space-2)}}
"""
_VARIABLES: str = "".join(f"{name}:{value};" for name, value in (*THEME_VARIABLES, *LAYOUT_VARIABLES))
_DEFAULT_STYLE: str = f":root{{color-scheme:light dark;{_VARIABLES}}}{_RULES}{_PLAN_RULES}"

_HEAD: str = (
    '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
    f'<style>{_DEFAULT_STYLE}</style><style id="dot-theme"></style>'
)
_TITLE: re.Pattern[str] = re.compile(r"<title[\s>]", re.IGNORECASE)


def served_page(title: str, html: str) -> str:
    """The document served for a page: Dot's style, the page's title unless it has one, then the page as the run
    wrote it. The HTML parser takes a doctype, ``<html>`` or ``<head>`` of the page that comes after the style as
    it takes any one repeated: it drops the doctype and the ``<head>`` tag, gives ``<html>``'s attributes to the root,
    and reads on."""
    named: str = "" if _TITLE.search(html) else f"<title>{escape(title)}</title>"
    return f"{_HEAD}{named}{html}"


def pages_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter()

    @router.get(f"{PAGES_PREFIX}{{page_id}}", response_class=HTMLResponse)
    async def page(page_id: str) -> HTMLResponse:
        """A page a run showed, to whoever names its id; the guard sandboxes it. 404 for an id that names none."""
        shown: ShownPage = await ctx.runtime.store.get_shown_page(page_id)
        return HTMLResponse(served_page(shown.title, shown.html))

    return router
