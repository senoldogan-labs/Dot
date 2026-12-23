"""The pages a run shows the user in the conversation (``show_page``): a chart, a table, a diagram, a 3D view or a
mockup, written in HTML. What a page may load, and the CSS variables through which it takes on the conversation's
theme; the tool (``dotagent.tools.pages``), the daemon that serves the pages (``dotagent.server.routes_pages``) and the
phone that shows them (``ios/Next/Design/ShownPageStyle.swift``) all follow what is here."""

# The event of a run that showed a page: ``{"page_id", "title"}``.
PAGE_EVENT: str = "page_shown"
# Where the daemon serves a page a run showed, ``/pages/<id>``: the guard sandboxes it, and the browser may open it
# (item 601).
PAGES_PREFIX: str = "/pages/"
# The longest page kept, in characters: a chart that loads its library from a CDN takes a few thousand, an image of its
# own inlined as data a few hundred thousand.
PAGE_MAX_CHARS: int = 500_000
PAGE_TITLE_MAX_CHARS: int = 120
# The only hosts a page's scripts, styles, fonts and requests may reach: the CDNs that serve the libraries of charts,
# diagrams and 3D views. A page reaches nothing else, the daemon included.
LIBRARY_HOSTS: tuple[str, ...] = ("cdn.jsdelivr.net", "unpkg.com", "cdnjs.cloudflare.com", "esm.sh")
# The CSS variables a page is given, each with the value it has until the conversation's theme comes: Dot's neutral
# look, light and dark. The frame sends the values of the theme on screen, and sends them again when it changes.
THEME_VARIABLES: tuple[tuple[str, str], ...] = (
    ("--background", "light-dark(#f8f7f4, #1b1a18)"),
    ("--foreground", "light-dark(#1c1b19, #ecebe6)"),
    ("--muted", "light-dark(#f3f2ee, #2a2927)"),
    ("--muted-foreground", "light-dark(#696864, #a19f98)"),
    ("--card", "light-dark(#fdfcfa, #22211f)"),
    ("--border", "light-dark(rgb(28 27 25 / 16%), rgb(236 234 229 / 18%))"),
    ("--accent", "light-dark(#2b2a27, #e6e4de)"),
    ("--accent-foreground", "light-dark(#fbfaf7, #1b1a18)"),
    ("--destructive", "light-dark(#b8322f, #ff8f88)"),
    ("--warning", "light-dark(#8a5400, #ecb458)"),
    ("--success", "light-dark(#1b7349, #62cf98)"),
    # The chart palette (item 2116), as the UI's themes.css declares it (a test holds the two the same).
    ("--chart-1", "light-dark(#2a78d6, #5195e5)"),
    ("--chart-2", "light-dark(#c4511f, #e46c38)"),
    ("--chart-3", "light-dark(#0f8c70, #1dac79)"),
    ("--chart-4", "light-dark(#a86f00, #c98500)"),
    ("--chart-5", "light-dark(#c2457a, #d96a9a)"),
    ("--chart-6", "light-dark(#008300, #22b022)"),
    ("--chart-7", "light-dark(#6250d6, #9085e9)"),
    ("--chart-8", "light-dark(#d03b3b, #e66767)"),
    ("--chart-seq-1", "light-dark(#cde2fb, #184f95)"),
    ("--chart-seq-2", "light-dark(#86b6ef, #256abf)"),
    ("--chart-seq-3", "light-dark(#3987e5, #3987e5)"),
    ("--chart-seq-4", "light-dark(#1c5cab, #86b6ef)"),
    ("--chart-seq-5", "light-dark(#0d366b, #cde2fb)"),
    ("--chart-div-neg", "light-dark(#d03b3b, #e66767)"),
    ("--chart-div-mid", "light-dark(#e6e4de, #3a3936)"),
    ("--chart-div-pos", "light-dark(#2a78d6, #5195e5)"),
    ("--chart-pos", "light-dark(#1b7349, #62cf98)"),
    ("--chart-neg", "light-dark(#b8322f, #ff8f88)"),
    ("--radius", "12px"),
    ("--font-sans", 'system-ui, -apple-system, "Segoe UI", sans-serif'),
    ("--font-mono", 'ui-monospace, "SF Mono", Menlo, monospace'),
)
# The type, spacing and corners a page takes from the conversation besides its colours (item 2672), so that its
# headings, tables and boxes are drawn as the chat's own are: the nine sizes with their line-heights, the three
# weights, the spacing rhythm and the corners of the interface. The frame sends the values this browser draws with
# (pageframe.js reads them from the page element), which follow Settings' type scale and a phone's own text; these are
# the UI's until it does (app.css's :root, whose spacing and corner values a test holds them to). `--radius` itself is
# in THEME_VARIABLES above, where the tool's list of a page's variables has it; the rest of the radii are here.
LAYOUT_VARIABLES: tuple[tuple[str, str], ...] = (
    ("--text-3xs", "10px"),
    ("--leading-3xs", "14px"),
    ("--text-2xs", "11px"),
    ("--leading-2xs", "14px"),
    ("--text-xs", "12px"),
    ("--leading-xs", "16px"),
    ("--text-sm", "13px"),
    ("--leading-sm", "18px"),
    ("--text-ui", "14px"),
    ("--leading-ui", "20px"),
    ("--text-md", "14px"),
    ("--leading-md", "22px"),
    ("--text-lg", "16px"),
    ("--leading-lg", "24px"),
    ("--text-xl", "18px"),
    ("--leading-xl", "26px"),
    ("--text-2xl", "24px"),
    ("--leading-2xl", "30px"),
    ("--weight-text", "400"),
    ("--weight-label", "500"),
    ("--weight-title", "600"),
    ("--tracking-title", "-0.01em"),
    ("--tracking-caps", "0.04em"),
    ("--space-half", "2px"),
    ("--space-1", "4px"),
    ("--space-2", "8px"),
    ("--space-3", "12px"),
    ("--space-4", "16px"),
    ("--space-5", "20px"),
    ("--space-6", "24px"),
    ("--pad-card", "16px"),
    ("--radius-xs", "6px"),
    ("--radius-sm", "8px"),
    ("--radius-control", "8px"),
    ("--radius-lg", "16px"),
    ("--radius-section", "24px"),
)


def page_address(host: str, port: int, page_id: str) -> str:
    """The address of the page ``page_id`` on the daemon at ``host`` and ``port`` (item 601): what ``dotx run`` prints
    and what show_page gives the run, whose browser may open it."""
    bracketed: str = f"[{host}]" if ":" in host else host
    return f"http://{bracketed}:{port}{PAGES_PREFIX}{page_id}"
