# Removing the web interface: the plan

The owner decided on 2026-12-17 that Dot has no desktop app, and on 2026-12-22 that the removal starts now: the date
this page once gave as a floor (2027-01-15) no longer holds. Dot Pair (`pair/`) is the one window Dot keeps on the Mac,
for pairing, macOS's grants and the sign-ins only the Mac takes, beside the launcher that holds those grants and the
daemon. Everything else is done from the phone.

**The Mac app is gone** (item 3851): the shell and its native window, its installer, its updater, its release and the
checks of it. What it did besides showing the pages:

- First install: from source, with `dotx setup` ([Getting started](index.md#install-from-source)).
- Start at login: the daemon's own job (`dotx service install`), which never needed the app.
- A daemon that does not answer: Dot Pair says why and starts or restarts it.
- The menu bar item, the ⌘⇧Space shortcut and the window: dropped with it. The phone's notifications tell what waits.

Its settings (`[desktop_app]`, `/api/desktop-app`, the phone's section) went with it; a `config.toml` that still has the
table loads. So did what the daemon knew of its window and its installer: `dotx service install --launcher`, the
service job's `PATH` into the `runtime/` folder, `/api/voice/allow` and the app's sources in the pages' policy. The
pages' own code for it goes with the pages (item 3853). A `runtime/` folder that is still there stays closed to a run's
commands, since a copy of the app that is still installed runs what it holds.

**The web interface goes next** (item 3853), once the gaps below are closed (item 3852). Each is built on the phone or
in Dot Pair, left to the command line, or dropped by a decision written on its item. Measured at `be19636`
(2026-12-17); each slice checks its own rows again before it deletes anything.

## What closes first

- **What only the web interface does**: [What only the web interface still does](phone-only.md) lists it, most important
  first, with where each goes. The phone gets items 3856, 3857 and 3858, Dot Pair items 3859 and 3881, and item 3883
  rewords every line that still sends the owner to a page.
- **The shared resources**: plugin logo sync reads the web's icons (`ios/Next/scripts/sync_plugin_logos.py`), and the
  account sign-in callbacks use its styles and logos (`src/dotagent/server/callback_page.py`). They move to a home that
  survives the web interface. Shown and saved pages keep their own route (`routes_pages.py`), and old `#/runs` links
  keep decoding.
- **The tests that guard the daemon through a page** move to the API (item 3882).
- **Work the browser still holds** (unsent messages, drafts) is not copied: the release note says to open the web once
  before the update, let it send, and copy the drafts.

## What goes, when its gate closes

### The web interface

- `src/dotagent/server/static/` — 511 files, about 123,500 lines: the page shell, 314 JavaScript sources
  under `js/`, styles, fonts, icons and mascot art. The icons and appearance pieces the phone build
  reads move first; the rest is pure removal.
- The mount: `app.mount("/", ServedPages(pages))` and `STATIC_DIR` in `src/dotagent/server/app.py`, and the
  `DOT_WEB_SOURCE` switch. The daemon API, shown pages and sign-in callbacks are separate mounts and stay. So does
  `src/dotagent/server/kept_pages.py`, with which `shared_assets.py` serves the pictures those pages use; only what
  the web interface alone uses goes from it.
- The build: `scripts/build-web.mjs`, the `build:web` script and the web-only dependencies in
  `package.json`, `scripts/check_web_wheel.py` and its gate step, and the bundle manifest the wheel
  check reads. `src/dotagent/themes.py` is re-homed or removed with the appearance move.
- Tests: `tests/js/` goes with the modules it tests. The browser-marked smoke tests (about
  300 files carry the mark) are split by what they actually drive: a test that drives the web interface
  goes; a test that drives a daemon behaviour through a page is rewritten against the API or the phone
  contract first, in its own slice, never deleted for convenience. The 16 unit and smoke files that read
  `server/static` paths are updated in the slice that moves what they read.

### Continuous integration and the merge gate

Coordinate these with the CI thread through the lead; they are listed here so the gate shrinks in the
same slices that remove what it checks, never before.

- `.github/workflows/browser.yml` (the nightly browser suite, four macOS shards) and
  `.github/browser_times.json` go when the last browser-marked web test goes. Until then it stays the
  deploy record it is today.
- `scripts/browser_affected.py`, `scripts/browser_shards.py` and `scripts/browser_local.py` go with it, and
  `scripts/main_macos_green.py` loses the browser workflow from the deploy check, in the same slice.
- `scripts/ui_ci.py` does not go: it also selects the iPhone and macOS smoke parts. Its browser
  selection shrinks; `smoke-macos.yml` keeps running the offline smoke tests, minus the parts
  that only tested the web interface, and keeps its browser preparation only while
  a remaining smoke test launches a browser.
- The gate's web wheel check goes with `check_web_wheel.py`. Nothing else in the gate names the web
  interface; the unit, smoke, engine and iPhone jobs stay as they are.

### Engine routes only the web uses

Most `/api` routes serve the phone and stay; deleting a route because the web page that called it is gone
would break the phone. The removal candidates, each verified per route against the phone sources and the
command line in its own slice before it goes:

- The page mount itself (`/` and the static assets).
- The web appearance surface (`routes_themes.py`).
- Everything else — runs, threads, a chat's gallery of files (`gallery.py`), agents, teams, schedules, memories, keys,
  providers, channels, the plugin gallery and the scout's proposals (`routes_gallery.py`), vault, files, pages, saved, phone pairing and metrics, watch, voice — is phone or daemon surface and
  stays. A route with no caller after the web interface goes is found by the per-slice check, named on
  its item, and removed there; this plan does not guess the list in advance.

### Documentation

- `docs/dot-ui.md` (461 lines) goes with the web interface; the guide, phone, daemon, operations,
  platforms, overview, configuration, extending, safety and browser-and-computer-use pages lose their
  web passages in the slice that removes the surface they describe, and
  `docs/development.md` loses the web build and browser-test sections when those go. The `mkdocs.yml`
  navigation follows in the same slices. `docs/phone-only.md` is the list of
  what is left and goes with the last of it.

## Slice order

1. The Mac app: `desktop/`, its workflows and scripts, the gate's job, its documentation; then its settings in the
   daemon and on the phone (item 3851).
2. What closes first (above), each its own item.
3. The shared resources move: appearance, icons, callback styles. The web interface still runs; nothing it
   serves changes.
4. The web interface: the mount, `static/`, the build, `tests/js/`, the web-only routes above, and `docs/dot-ui.md`
   (item 3853). Slices that only remove may exceed 400 lines and say so.
5. The gate and the night shrink: `browser.yml` and the browser scripts, the deploy check that named them, the
   `ui_ci.py` selections, and the documentation sweep. This is last, because until the suites it runs are gone, the
   night is still the record that main is healthy.

If a gap cannot close, the plan is revised on this page with the reason, rather than the removal proceeding around it.
