# Removing the web interface and the desktop app: the plan

Item 3228, step 1: a plan only. Nothing is deleted by this page, and nothing below starts until the lead
confirms the plan and the phone parity gaps it names are closed.

Measured at `be19636` (2026-12-17). The parity evidence is item 3122's inventory, `docs/phone-only.md` in
pull request #2359, checked at `387a5d8`; its file and line anchors go stale as `main` moves, so each slice
re-checks its own rows before it deletes anything. The Dot Pair app (`pair/`, 13 files) stays: it is the one
window Dot keeps on the Mac, for pairing and grants.

## The date

Target: **2027-01-15, or the day after the last parity gap below closes, whichever is later.** The date is a
floor, not a deadline: a gap that is still open on 2027-01-15 moves the removal, it does not get deleted
around. Each slice is its own item number (asked from the lead, never taken directly) and its own pull
request of at most about 400 lines; a slice that is pure file removal may be larger, and says so in its
pull request.

## What is still missing on the phone

From item 3122's inventory, the gaps that block removal, in the order they must close:

1. **Cold start, pairing and recovery (P0).** Installing Dot, issuing a pairing code or QR, listing and
   revoking paired phones, and recovering a daemon that will not start are Mac-local today
   (`src/dotagent/server/phone_routes.py`, `routes_phone.py`). Item 3123 moves issuance, list and revoke
   into the Pair app; the phone must name local disconnect as local, not as revocation. A signed
   install, upgrade, rollback and recovery path that does not need the desktop window must exist and be
   exercised on a clean Mac before the desktop installer goes.
2. **Mac grants guidance (P0).** The phone cannot grant Accessibility or Screen Recording. Item 3124 puts
   the guidance in the Pair app and gives the phone narrow read-only status with a recheck. Grant
   continuity across a signed upgrade is checked on a real Mac; existing grants are never promised to
   carry over.
3. **Stop everything (P0).** The phone can show or release an engaged stop but has no native engage
   action; per-run Stop is not Stop All. An independent owner-local stop path stays until the phone can
   engage it.
4. **Daily journeys (P1).** The all-handoffs team screen has no dedicated phone counterpart; hooks have
   no phone list or editor; the Problems/repair screen has no phone destination; queue steering differs
   (the phone's send-now stops the current task where the Mac steers it); bot and group profile editing
   is partial (name and look, advanced fields carried through); scheduled-task and plugin forms are
   partial. Each of these is either built on the phone, kept as a deliberate local path in the Pair app
   or the command line, or dropped by an explicit owner decision recorded on its item. Silence is not a
   decision.
5. **Browser state (P1).** The web interface holds unsent work: an indexed outbox of pending messages,
   approvals, answers, stops and queue edits, plus drafts with their picks and files, and rewind
   receipts. Before the web route closes, each pending item is reconciled by identity and outcome, with
   an owner-controlled drain, retention or discard. Nothing is replayed blindly, no credential is copied,
   and an unknown outcome is never treated as unsent. Preferences (79 local and 5 session key families in
   item 3122's count) are reselected on the phone or offered for review, not silently imported.
6. **Shared resources (P1).** Phone theme generation (`ios/Next/scripts/theme_palettes.mjs`) has its own seeds and
   colour helpers in `ios/Next/scripts/themes/` since item 3404, so only the web parity test in
   `tests/js/phonethemes.test.js` goes with the interface; the share extension uses the generated palette, plugin logo
   sync reads web icons (`ios/Next/scripts/sync_plugin_logos.py`), and account sign-in callbacks use
   static styles and logos (`src/dotagent/server/callback_page.py`). These move to a home that survives
   the web interface before the interface is deleted. Shown and saved pages keep their own route
   (`routes_pages.py`), and old `#/runs` links keep decoding.

## What goes, when its gate closes

### The web interface

- `src/dotagent/server/static/` — 511 files, about 123,500 lines: the page shell, 314 JavaScript sources
  under `js/`, styles, fonts, icons and mascot art. The icons and appearance pieces the phone build
  reads move first (gap 6); the rest is pure removal.
- The mount and its keeper: `app.mount("/", ServedPages(pages))` and `STATIC_DIR` in
  `src/dotagent/server/app.py`, `src/dotagent/server/kept_pages.py`, and the `DOT_WEB_SOURCE` switch.
  The daemon API, shown pages and sign-in callbacks are separate mounts and stay.
- The build: `scripts/build-web.mjs`, the `build:web` script and the web-only dependencies in
  `package.json`, `scripts/check_web_wheel.py` and its gate step, and the bundle manifest the wheel
  check reads. `src/dotagent/themes.py` is re-homed or removed with the appearance move.
- Tests: `tests/js/` (136 files) goes with the modules it tests. The browser-marked smoke tests (about
  300 files carry the mark) are split by what they actually drive: a test that drives the web interface
  goes; a test that drives a daemon behaviour through a page is rewritten against the API or the phone
  contract first, in its own slice, never deleted for convenience. The 16 unit and smoke files that read
  `server/static` paths are updated in the slice that moves what they read.

### The desktop app

- `desktop/` — 66 files, about 25,400 lines: the Tauri shell (`src-tauri/`, including the embedded
  installer and updater), the native workspace (`Sources/DotWorkspace/`), its tests, and `desktop/ui/`
  (the installer and down pages).
- What must be re-homed before that deletion, because the phone cannot do it: first install and provider
  setup, the signed updater with rollback, start-at-login, and the down/reconnect guidance. The Pair app
  or the daemon takes each one, proven on a clean Mac, or the slice waits. Tray state, the global
  new-chat hotkey and window geometry are Mac-window features with phone substitutes or no counterpart;
  they retire with the window by owner decision, not by accident.
- The desktop-marked tests (8 files) and `desktop/Tests/` go with it; a test of daemon behaviour that
  happens to sit there moves first.

### Continuous integration and the merge gate

Coordinate these with the CI thread through the lead; they are listed here so the gate shrinks in the
same slices that remove what it checks, never before.

- `.github/workflows/browser.yml` (the nightly browser suite, four macOS shards) and
  `.github/browser_times.json` go when the last browser-marked web test goes. Until then it stays the
  deploy record it is today.
- `scripts/browser_affected.py`, `scripts/browser_shards.py` and `scripts/browser_local.py` go with it;
  `scripts/merge_pr.py` loses its browser-test requirement and its desktop path rule, and
  `scripts/main_macos_green.py` loses the browser workflow from the deploy check, in the same slice.
- `.github/workflows/desktop.yml`, `.github/workflows/desktop-artifacts.yml`,
  `scripts/desktop_artifact.sh` and `scripts/desktop_latest.py` go with `desktop/`; the gate's desktop
  decision (`gate.yml`, the `desktop` output) goes in the same slice.
- `scripts/ui_ci.py` does not go: it also selects the iPhone and macOS smoke parts. Its browser and
  desktop selections shrink; `smoke-macos.yml` keeps running the offline smoke tests, minus the parts
  that only tested the web interface or the desktop window, and keeps its browser preparation only while
  a remaining smoke test launches a browser.
- The gate's web wheel check goes with `check_web_wheel.py`. Nothing else in the gate names the web
  interface; the unit, smoke, engine and iPhone jobs stay as they are.

### Engine routes only the web uses

Most `/api` routes serve the phone and stay; deleting a route because the web page that called it is gone
would break the phone. The removal candidates, each verified per route against the phone sources and the
command line in its own slice before it goes:

- The page mount itself (`/` and the static assets) and the controls gallery behind `/controls`
  (`routes_gallery.py`, `gallery.py`), which the phone reaches only in debug builds.
- The web appearance surface (`routes_themes.py`) once theme generation no longer reads it (gap 6).
- Hooks (`routes_hooks.py`) and repair (`routes_repair.py`) only if gap 4 decides those workflows retire
  rather than move; if they move to the phone, the routes stay and gain phone callers.
- `routes_desktop_app.py` (login item and menu settings) shrinks to whatever the Pair app still needs;
  the phone already reads part of it, so it is trimmed, not deleted whole.
- Everything else — runs, threads, agents, teams, schedules, memories, keys, providers, channels,
  vault, files, pages, saved, phone pairing and metrics, watch, voice — is phone or daemon surface and
  stays. A route with no caller after the web interface goes is found by the per-slice check, named on
  its item, and removed there; this plan does not guess the list in advance.

### Documentation

- `docs/dot-ui.md` (461 lines) goes with the web interface; the guide, phone, daemon, operations,
  platforms, overview, configuration, extending, safety and browser-and-computer-use pages lose their
  web and desktop-window passages in the slice that removes the surface they describe, and
  `docs/development.md` loses the web build and browser-test sections when those go. The `mkdocs.yml`
  navigation follows in the same slices. Item 3122's `docs/phone-only.md` becomes the record of how the
  gaps closed and is retired last, once nothing links to it.

## Slice order

1. This plan (item 3228). No deletions.
2. Gap slices, each its own item: 3123 pairing in the Pair app, 3124 grants guidance, then Stop All, the
   daily-journey decisions of gap 4, and the browser-state drain of gap 5. These are phone and Pair work,
   at most about 400 lines each.
3. Move the shared resources (gap 6): appearance, icons, callback styles. The web interface still runs;
   nothing it serves changes.
4. Re-home the desktop duties: install, update and rollback, start-at-login, down guidance, each proven
   on a clean Mac with the desktop window closed.
5. Retire the web interface: the mount, `static/`, the build, `tests/js/`, the web-only routes above,
   and `docs/dot-ui.md`. Pure-removal slices may exceed 400 lines and say so.
6. Retire the desktop app: `desktop/`, its workflows and artifact scripts, the gate's desktop decision.
7. Shrink the gate and the night: `browser.yml` and the browser scripts, the merge and deploy checks
   that named them, the `ui_ci.py` selections, and the documentation sweep. This is last because until
   the suites it runs are gone, the night is still the record that main is healthy.

Steps 5 to 7 do not start before 2027-01-15 and do not start at all while a gap above is open. If a gap
cannot close, the plan is revised on this page with the reason, rather than the removal proceeding around
it.
