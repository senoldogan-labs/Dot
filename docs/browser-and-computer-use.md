# Browser and computer use

## Browser use

Dot works in Chrome in one of two ways, set by `[browser] mode`: in a Chrome of its own (`own`, the default) or in new
tabs of the Chrome you already have open (`attach`, see below).

The browser is the channel after the shell, the APIs, the MCP tools and `web_fetch`: Dot's prompt names it for a page
that needs JavaScript, a log-in or clicking. In it, a run starts on the page the work is on, by the direct address it
was given or found (never a guessed one), works in one tab (a new tab only for a page kept beside another, a page
already open not opened again), and takes a snapshot after `browser_act` only for what the act's result did not show. A
helper given browser work is given the address to start on, when to stop and what to report (the `goal` of `delegate`).

**`own`** starts a Chrome of Dot's own on the profile in use (Default, `<home>/browser-profile`, unless Settings ›
Access › Browser chose another; see Profiles below). It cannot drive your daily profile that way: since version 136 Chrome
refuses remote debugging on its default data directory, and it locks a profile while it runs. There are two ways to open
the sites Dot should use with your accounts:

- `dotx browser login [url]` opens Dot's profile as a normal Chrome window. Sign in, then quit Chrome (Cmd+Q); the
  cookies stay. The phone's **Settings › Access › Browser** does the same with "Sign in…" (`POST /api/browser/sign-in`, item
  344): Dot's own Chrome, when it is open, is closed first once you say so (refused with 409 while runs are active), the
  card says the window is open until you quit it, and runs cannot use Dot's Chrome meanwhile. It can also be finished
  from the phone (item 3447): while open it listens for DevTools on a random loopback port of its own (never `[browser]
  debug_port`, and no token, so any program on this Mac could connect to it while it is open), the phone sees and drives
  it over that port, and Done there closes it gracefully. Ten idle minutes close it only once the phone has used that
  cast or input; a window used only on the Mac stays yours to quit, however long a sign-in or a two-factor wait takes.
- `dotx browser import-chrome [--profile "Profile 1"] [--replace]` copies the cookies and the local storage of a profile
  of your Chrome into Dot's profile, so the accounts that are open in your Chrome are open for Dot too. Quit Chrome
  first. If the Dot service has its browser open, stop it for the import (`dotx service uninstall`, import,
  `dotx service install`). The import holds Dot's profile while it copies and swaps the files in (item 554): a browser
  call of the service that would start Dot's Chrome on it meanwhile fails at once, saying an import is under way, and
  an import is refused while Dot's Chrome is starting on the profile. Your Chrome profile is only read and nothing is
  decrypted; the cookie values stay encrypted
  with the key that Chrome keeps in the Keychain, which Chrome itself reads when Dot's browser starts (macOS may ask
  once; choose Always Allow). The command ends by counting the cookies Chrome can read, and says when it reads fewer
  than it was given. The copy is a snapshot: a sign-in that expires or rotates needs a new import, and a site that keeps
  its sign-in in IndexedDB asks again. The import is all or nothing (item 529): a failure puts back what Dot's profile
  held, and leaves no copy of your Chrome's local storage behind; when it cannot put something right or cannot remove
  that copy, it says which file. The cookies of your Chrome that have no expiry are kept
  too, as in Dot's own profile (item 453). `--replace` is asked for only when Dot's profile holds a cookie, and the
  Incognito profile is refused, as Dot's Chrome empties it as it starts. When the Keychain refused Chrome, Chrome has
  dropped the cookies it could not read: allow it and import again with `--replace`.

Cookies are encrypted with a key, and a profile cannot be read with another key than the one it was written with. A
profile that Dot made uses Playwright's mock keychain in the sign-in window and in the automated sessions alike, so no
Keychain item is involved; the profile of an import uses the system keychain in both (`dotx doctor` shows which). A
sign-in made with an older version of `dotx browser login`, which used the real key, has to be made again.

Dot's own Chrome loads the extensions installed in its profile: Playwright starts Chrome with `--disable-extensions`,
which Dot leaves out (item 264). Install one from the Chrome Web Store in the window of `dotx browser login`; it stays
in the profile and loads at every start of Dot's Chrome.

A run no longer loads an unpacked extension into Dot's Chrome: the three tools that loaded, listed and removed one
(item 2322) were removed with no real run behind them (item 3242), and a start of Dot's Chrome no longer loads one a run
loaded before, and the code behind them is deleted (item 3256). A copy and record a run made before stay in the
profile (`dot-extensions/` and `dot-extensions.json`), unused; delete both by hand to free the space.

**`attach`** works in new tabs of the Chrome you already have open, signed in as you are, and starts no Chrome of its
own. It needs Chrome 144 or later and its switch "Allow remote debugging for this browser instance" at
`chrome://inspect/#remote-debugging`, which only you can turn on.

```bash
dotx browser attach     # check Chrome, work in one blank test tab, save mode = "attach"
dotx service restart    # restart the service, so that it uses your Chrome (a run in yolo asks for --when-idle)
dotx browser detach     # go back to Dot's own Chrome (restart the service again)
```

While `dotx browser attach` runs, Chrome asks whether to allow the connection: click Allow within `attach_timeout_s` (60
seconds). The check opens one blank tab, works in it and closes it again; your other tabs are not touched. The sign-ins
Dot works with are the ones of your Chrome, so nothing is copied and nothing goes stale. What to expect:

- Dot connects once and keeps the connection for later runs, which need no click. Chrome asks again whenever Dot makes
  a new connection: after a restart of the service, or after Chrome itself was closed or restarted. Then the next
  browser call connects again by itself, a notification says "Chrome asks to allow Dot", and a step that waits for
  the click, or that was under way when Chrome went, says in one line that Chrome was closed or restarted and that
  Allow is to be clicked (item 341). In either mode, when Chrome quit or crashed under tabs a chat held (item 1297),
  the first browser call of that chat afterwards fails once saying "Chrome was closed or crashed; your tabs and refs
  are gone; open the page again" instead of working in a new blank tab; `browser_open` and `browser_new_tab` go on in
  a new tab that carries the same note, and a chat that held no tab is told nothing. `GET /api/browser` says how Chrome
  stands: connected, waiting for Allow, Chrome closed, remote debugging off, or Chrome restarted. A
  schedule that fires with nobody there waits `attach_timeout_s` for the click and then fails; for the five minutes
  after an Allow nobody clicked, a call of a run nobody watches (a schedule's or a watcher's, and their helpers) fails at once, saying so, instead of waiting again (item 699: a schedule's run had waited a
  minute at each of nine calls). A run you started still waits for your click, and a switch made in Settings asks at
  once.
- A tab that Dot opens is opened in a window of its own, made behind the window you work in, also when Chrome is the
  app in front (item 340): the app in front stays in front and your windows and tabs are not touched. Its page runs
  at full speed, as any tab of Dot's does: Dot emulates focus for it, without which Chrome draws no frame of a tab in
  the background. The window closes with the tab. Making a window takes about 30 ms more than a tab, once per chat
  and for each quiet read. Dot never minimizes it (a minimized window is throttled); a window covered by others runs
  at full speed.
- A question a page of yours asks ("Delete this?", "Leave site?") waits for you: Dot does not answer it, in a tab
  that was open before it connected, one you open while it works, or one your page opens, and it works on in its own
  tabs meanwhile (item 4050). The one exception is a question Chrome names no page for while a popup of one of
  Dot's tabs is still loading and not yet reported as a page: Dot answers it, as a question that popup raises is
  Dot's to answer, and a question your own popup raises in that same while is answered too, a leave-site question
  apart. Connecting while such a question is already up cannot finish, as the tab does not answer a new
  connection: the step ends within `attach_timeout_s` saying that if you already clicked Allow, a question may be
  open in one of your own tabs in Chrome (or a tab is not responding), and to answer it there. The payment guard
  that stops a script pressing a control that pays is in Dot's tabs alone, never in yours, and in a tab of Dot's
  only once a script has run in the connection (item 4050).
- Downloads go to the download folder of Chrome, not to Dot's `downloads/`, and `[browser] download_max_mb` and
  `download_quota_mb` do not apply to them (item 1298).
- Dot closes the tabs it opened as a chat's do (below). If Dot itself does not end cleanly (a crash, a kill), the next
  Dot that attaches to that Chrome closes them (item 703): each Dot process writes the ids Chrome gave its tabs to
  `<home>/browser-tabs.json`, and the tabs of a process that no longer runs are closed when they still have that id in
  that Chrome. A tab you opened yourself, and a tab of a Dot that still runs (the daemon while `dotx browser`
  attaches), is not touched; a tab opened from one of Dot's tabs is Dot's, also when you opened it that way.
- Calls that arrive while Dot waits for the click queue behind it, and each may in turn wait up to `attach_timeout_s` if
  you do not click.
- Only the stable Google Chrome on its default data directory is supported. `channel`, `headless` and `raise_window`
  apply to `own` only.

The mode can also switch without a restart: the phone's Settings › Access › Browser, or `POST /api/browser/mode` with
`{"mode": "own"}` or `{"mode": "attach"}`. The live switch runs the same one-blank-tab proof; it is refused with 409
while runs are active, and a failed proof leaves the session in the Chrome it had (422). When your Chrome is closed,
the live switch opens it first, as a click on its icon does, and waits up to 30 seconds for it to start and 10 more for
it to listen; with remote debugging off, the switch then says how to turn it on (item 261). A session made for the mode
that is switched to (signing in, clearing a profile or importing into one in Dot's own Chrome) is closed first, so that
its Chrome does not keep the profile the switched session starts on (item 554). Runs and
`dotx browser attach` never open Chrome; `dotx browser attach` and `dotx browser detach` only write the mode, which the
service takes up on its next start. The switch "Bring Chrome to the front while working" is `POST /api/browser/raise`
with `{"raise_window": true}` or `false`: it takes
effect at the next browser call, Chrome is not restarted, and the value is written to `config.toml` the same way.

`[browser] debug_port` (0, none, by default; else from 1024 to 65535) is a port of this Mac on which Dot's own Chrome
also takes DevTools connections, besides Playwright's pipe (item 265): Chrome listens on `127.0.0.1:<port>`, and a run
whose browser is Dot's own and that has a tool to run scripts (`shell`, `terminal_send`) is told the address in its
instructions, so a script it writes can drive Chrome with the Chrome DevTools Protocol in tabs of its own once one of
the run's browser calls has started Chrome. The run is told to connect with Playwright's `connect_over_cdp` and
`no_defaults=True` (`noDefaults` in Node), which leaves Dot's downloads as they are, or with Puppeteer's `connect` and
`defaultViewport: null`. Dot's Chrome does not start while another program holds the port, with an error that names
the port; a script reaches whatever listens on the port, which is Dot's Chrome while it runs. Such a script is not held to
the run's tabs as the browser tools are: the instructions tell it to work in tabs it opens, leave the others alone and
close its own before the run finishes, and nothing but that keeps it out of the tabs of another run at work, nor closes
what it left open but Chrome's idle close. Settings › Access › Browser sets the port
(`POST /api/browser/debug-port`, refused while runs are active and when the port is taken): every browser session is
checked before any changes, the value is written to `config.toml` first, then taken, and its keys are put back when it
is not (item 942: a file that cannot take it changes nothing, and a port refused is not kept for the next start; so are
the mode, the profile and how pages look, whose five settings are written in one edit), and Dot's Chrome, open on
another port, is closed and starts on the new one with the next call that needs it. The port asks for no token: while
Dot's Chrome runs, any program on this Mac can connect to it and drive Chrome with the sign-ins of Dot's profile. The sign-in window's own random loopback DevTools port (item 3447, above) asks for no token either, while that window is open.

The phone's Settings › Access › Browser has these rows (item 354): where it browses, the profiles of Dot's own Chrome, what a
task may do while it works and, under **Advanced**, how pages look and the DevTools port. **Tasks may use the browser**
(`[browser] enabled`, on by default; `POST /api/browser/enabled` with `{"enabled": false}`) keeps the browser tools from
every run that starts after it, an agent's and OpenCode's agent's too; a run at work keeps the tools it started with,
and computer use still sees the screen. **Size of a page**, **Appearance of pages** and **Zoom of pages** (item 358) are
`POST /api/browser/look` with `fit_window`, `viewport_width`, `viewport_height`, `appearance` and `zoom`, refused with
409 while runs are active and kept in `config.toml`. A page of Dot's own Chrome fills its window (`fit_window = true`;
the model is told the size the page has) or has the size given (1280 × 860 by default), and pages are told to prefer the
Mac's colour scheme (`appearance = "system"`, the default), light or dark. Dot's own Chrome draws pages at `zoom`
percent of their size (100 by default): it is Chrome's default zoom, written into the preferences of the profile in use
before Chrome starts on it, so a page of 1280 × 860 at 125 has the room of 1024 × 688; the model is told that room, and
its screenshots are drawn at it, so a pixel of one is a pixel for `click_at`. A site zoomed by hand with ⌘+ or ⌘− in
Dot's own Chrome keeps its own zoom. Dot's own Chrome is let go of and starts with them at the next call that needs it;
the tabs Dot opens in your Chrome are told the colour scheme one by one, and keep the size of its window and the zoom of
each site. Before, Dot's own Chrome told every page Playwright's default, light.

**Profiles** (item 355): Dot's own Chrome works on one profile at a time, each with its own cookies and
sign-ins. **Default** is the profile Dot always had (`browser-profile` in its home); **Incognito** (`browser-incognito`)
is emptied before Chrome starts on it and after it closes, so it keeps nothing; **Add profile** asks the name of another
(item 615) and makes it (`browser-profiles/<name>`, up to 24, a name of up to 48 letters, digits, spaces, `-` and `_`).
**Use** makes runs work on a profile from Chrome's next start (`[browser] profile`, `POST /api/browser/profile`, refused
while runs are active); **Clear** signs every site out of it (item 532): it deletes the cookies, what the sites stored
(local and session storage, IndexedDB, service workers and their caches), the logins and autofill Chrome saved, and the
caches, and keeps its history, settings and extensions (`POST /api/browser/profiles/<name>/clear`; Dot's own Chrome is
let go of when it works on it); **Delete** removes an added profile that is not in use (`DELETE
/api/browser/profiles/<name>`). A profile that a Chrome window has open (Sign in… opens one) is not changed. Sign in…,
`dotx browser login`, `dotx browser import-chrome` and `dotx doctor` work on the profile in use; the doctor's row says
whether it is free, open in a run's Chrome (which is as it should be), or open in another Chrome window (Sign in…, or
one you opened), which keeps a run's from starting and needs a look (item 707). Every profile is
guarded as Default is: a run neither reads nor changes it. In My Chrome mode the profiles are your Chrome's own.

A profile keeps what a real browser keeps (item 453): its history, its cookies with an expiry, and its session
cookies too, the ones a site gives no expiry and many keep a sign-in in. Chrome writes those into the profile while it
runs and deletes them as it starts again, unless its last run crashed; so before Dot's own Chrome, Sign in… or `dotx
browser login` start on a profile, Dot writes into its preferences that the last run crashed (`profile.exit_type`),
and Chrome starts with `--hide-crash-restore-bubble`: it gives the session cookies back and opens none of the pages of
that run. Incognito keeps nothing, as before. **Clear** still deletes them all.

Both modes share what follows.

- The page is observed as an accessibility snapshot with element refs (`e12`). It covers the viewport
  plus `viewport_margin_px`, and `browser_find`, `browser_links` and `browser_read_text` reach what is outside (`browser_find` reads its `text` by
  the name `query` too, the one other agents' find tools give it; item 2600). A full
  view previews long paragraphs with refs and omits text repeated immediately as a field's label. A listing of
  `browser_find` or `browser_links` that stops at its `limit` is headed "20 of 137" (item 3718).
  `browser_read_text` reads the full text of a paragraph by its ref or of the whole page, about 2,000,000 characters
  at most,
  and says when it cut a longer one (item 3704). Change views keep the
  changed text. A page
  too heavy to be read whole within `action_timeout_s` (Slack, LinkedIn, a webmail) is not a failed call: the snapshot is
  taken of the biggest part of it around the middle of the window that holds at most 3 000 elements, and the view's notes
  say it is a partial view and which part. Its refs work; the next view is a whole one, not a change against it (item
  743). The whole read that timed out runs on in the page, so the part is named once the page answers again, after up
  to twice `action_timeout_s` (item 923). A page for which no part smaller than the page can be named, or that stays
  busy longer, still fails with the timeout. Beside drawn frames that keep replacing their documents, the snapshot
  waits at most a second instead of the whole limit, however many such frames there are: they are asked side by side
  (item 4292). A read that runs out of that second is tried once more for a second, and then, or when it failed for
  another reason, taken again at the whole limit. The view's notes name each drawn frame it left unread
  ("a frame at <host> keeps reloading: not read"), a loaded one whose content did not come included; a slow frame
  alone is still waited for and read, and one that never comes within the limit is named as not ready yet. A frame whose document is there and holds no words gets
  no line, and a route a frame's own script writes is no new document (item 4265). The re-read of an element the
  owner approved, before its step is sent, waits a second beside such a frame too, and a page too heavy for that
  is read again for up to twice the limit; an element inside a frame is read at the whole limit (item 4273).
- `browser_screenshot` is the viewport, one CSS pixel a pixel, so a point in the picture is a point for `click_at`.
  The picture a model is sent has a small box at the top-left of each interactive element in the viewport, holding
  that element's ref from the latest snapshot (`e12`, and `f1e2` for one in a frame), at most 40, in the order the
  snapshot lists them (item 1261). An element outside the viewport is not marked, and neither is one that only lays
  the page out or is read rather than pressed (a heading). The picture kept with the step, which is what you see, has
  no marks. A mark is where the latest snapshot drew the element: a page that has moved since is marked there, and a
  new snapshot lines the marks up again. A model that cannot see is shown the same marked picture.
- `browser_captcha` finds the human check in front of the page and passes the part of it a press can pass, in one call
  (item 1288): it reads the DOM of every frame for hCaptcha, reCAPTCHA, Cloudflare Turnstile and a site's own
  pressable "Press & Hold" (only beside the question whether you are human, item 4080) or "Verify you are human"
  button, takes each box in CSS pixels of the main frame's viewport,
  presses a checkbox or holds a button down (until the widget stops asking for it, at most `timeout_s`, 8 s by default)
  and reads the page again every 120 ms until the check clears - the widget gone, its box checked, the site's token
  set, or the widget's own words saying success - so a page that is still checking itself is left the moment it goes
  on, not after a fixed wait. What needs eyes comes back as the check's own picture at twice its size, the box it came
  from, its tile count when the widget names it (reCAPTCHA's `rc-imageselect-table-33` and `-44`) and the box of its
  Verify / Next button; the answer also carries the page after a pass. See [Captcha](captcha.md).
- A human check that three tries of `browser_captcha` in a row leave standing waits for the owner on a card, and the run
  goes on without that page (item 4080). Once they say they are ready, `browser_handoff` opens it in a plain Chrome
  window on the same profile, with no automation (item 4071). See [Captcha](captcha.md).
- A collapsed dropdown lists its options on its own line, for example
  `combobox "Shipping" [ref=e3]: options "Standard (3-5 days)" [selected], "Express (next day)"`. `select` takes the
  label or the value of one of them, written as listed; a choice that is not there is refused at once with the options
  that are, the closest first, instead of waiting for the timeout. An option that a script adds within a second of the
  call is still found. A very long list is cut with the number of options left out and the current choice. The
  options are read in a way a page's own scripts cannot bend: a library that replaces `Array.from` (Prototype.js)
  no longer fails every `select` on its page (item 1177).
- `browser_act` runs up to `max_batch_steps` steps in one call (10 by default; a longer batch is cut to the first ones
  and the result says how many remain, so the call is not lost): `click`, `double_click`, `right_click`, `hover`,
  `fill`, `type`, `insert`, `select`, `press`, `check`, `uncheck`, `scroll_into_view`, `drag`, `click_at` and
  `drag_at`. A step
  written as plainly meant is read so (item 755): a `click` at `x` and `y` with no ref is a `click_at`, a step that only
  looks or waits (`snapshot`, `screenshot`, `look`, a bare `wait`, item 1133) is left out, as the result shows the
  settled page, an `expect_text` or `expect_url` written beside the steps is the last step's when it has none (item
  1161; `desktop_act` reads an `expect_text` so too), an `upload` step fails naming `browser_upload`, and a `wait`
  that names what it waits for fails naming `browser_wait_text` (item 1253). A `fill`, `type` or `insert` with no ref,
  as after a
  `click_at` on a field's pixel, is refused with where the field's ref comes from (`browser_find`, the snapshot, a
  field inside a frame too), and after a `click` or `double_click` on a ref with that ref (item 1253), a `press` with
  no ref between them too (a select-all; the refusal then says `fill` replaces the value, item 2415). The tool's own
  description says so before the call (item 2415): text goes
  only into a field the step names, which the policy weighs (item 1133), never where a click left the focus. After a step that can open a tab or a dialog (a click, `select`, `press`, `check`, `drag`) Dot lets
  the page take one turn of its event loop, by which Chrome has told of a dialog, a file chooser, a navigation or a tab
  the step set off, and waits for such a tab until it is the run's, at most a second (item 342): a tab whose page
  answers later stops the batch with a line that it is opening. Then Dot waits until the page has settled (no DOM change
  for `settle_quiet_ms`, 60 ms, at most `settle_max_ms`) and reports popups, dialogs and downloads that appeared (two
  downloads of one name at once are saved as `name` and `name-1`, item 800). A download of Dot's own Chrome is held
  to `[browser] download_max_mb` (500 MB; the largest file) and `download_quota_mb` (5120 MB; the most the downloads
  folder holds); 0 takes a limit off (item 1298). Each tab has a DevTools session of its own for it, since Chrome tells
  the bytes taken only to one enabled before the download began; a download that passes its room is cancelled as it
  comes in, what was saved is deleted and the tab's notes say which limit it passed, and a download of a folder
  already at its quota is turned away before it is saved. Where the session cannot be made the size is judged when the
  download has finished and the file is deleted then. A read
  of the page (its settling, its size, its snapshot, its whole text, item 1135) whose document is replaced under it, as a sign-in that hops through
  several pages replaces it, is made again on the new document once it is parsed, five times at most (item 752). The
  result is the part of the page that changed, with the refs of the last snapshot still valid; a page that did not
  change comes back as one line that says so. A click, a double click, a click at a point and Enter are watched for what
  they did (item 739): when the page's documents (any frame), its fields (a box ticked, a field typed in or focused by
  the click, a dropdown it opened), its requests, its address, its tabs and its dialogs all stayed as they were for half
  a second, the step's line says it is done but the page did not change, with the fields the page marks invalid (a form
  a required field held back), so that a run does not take a click that did nothing (a button behind something in front
  of it, one that waits for another event: `browser_eval` with its ref reaches it) for one that worked. A click at a
  point has no ref, and the field it focuses is watched all the same (item 1142): putting the keyboard in a field,
  moving the caret there or opening its dropdown is a change, and a click that only takes the keyboard off a field is
  not. A click whose batch left the page unchanged is tried once the other way before the result returns (item 781):
  the same ref gets the pointer sequence a script sends, and the page is read again, so a step that a script can move
  does not need a model round trip; a click that already moved the page is never sent twice, a step that failed is left
  alone, and a batch that sends, posts, pays, removes, installs or hands over a credential is never clicked again this
  way (item 792: such a button may act slower than half a second, and a second click would do it twice); neither is a
  click that names what it expects (item 1145, below). A page that has
  not settled when
  the steps, a script or an upload went through is said, rather than failing the call, which a run took for a step that
  did not happen (item 792): after steps or an upload in the page's notes ("do not repeat it"), after a script in what
  it says happened ("then: …"), with any surprise of the tab. When the page cannot be read after steps or an upload
  that went through, the error names the steps that did and says not to repeat them (item 800); so does the error of
  a page that landed on a forbidden address after them (item 2525). When `browser_back` has moved one step but reading
  the page fails, it says the step was taken, gives the read error and says to read the page again instead of going back
  again; a landing refusal is still raised as it was (item 4222). When the earlier page answers with no content or starts a
  download, the tab stays where it is: the run is told so at once, and that going back again tries the same page
  (item 4230). What `browser_act` looks at once the steps' results
  are in (the second try of an unchanged click and the read after it, and the typed check of `expect`) cannot replace
  them: a failure there is a warning above the results that says not to repeat the steps (item 3705); a forbidden
  address is still refused, with the steps named. A step that went out and whose page cannot be
  looked at after it (waiting for what it was expected to show failed) keeps its line, done and sent, with an uncertain
  check that says what was not looked at, and the batch stops there (item 2525). A step that
  changed the page names what the page says new in an alert or a live region and the fields it newly marks invalid. A
  change that comes later than half a second is seen by the next look. A tab that closes under a batch (a sign-in
  callback that did its job, a tab the user closed) stops the batch without a failed step: the result says the page
  closed it and shows the tab that is now current. A popup that opens and closes itself before the model could see it is
  a note on the page that opened it. The page a batch leaves is a stranger's to write, so the run that reads it is
  marked untrusted, as `browser_upload` and `browser_fill_login` mark it by the page they leave (item 561; see
  [Safety](safety.md#safety)). A batch carries one payment step at most (a click on a control that asks to pay, by its
  words or by the typed judge's reading): two payments in one call would pass for the larger of their amounts under the
  caps of `[policy.spend]`, so the call is refused and the steps are sent one call at a time, in every mode.
- A step's line says whether it was sent and what Dot checked of it (item 1145). **done** says that the step went
  through; it does not say that what the step was for happened. Beside it stands each check: **verified** (Dot saw it),
  **contradicted** (Dot read the opposite), **uncertain** (sent, and its result was not seen), or **not checked**
  (nothing was looked at). A failed step says whether it went out: not sent (a ref that is gone, an option the dropdown
  does not have, a click something in front took, a click whose element was not shown, enabled and still in time (a
  button that stayed disabled too) or a hover whose element was not shown and still, which Playwright's own log
  tells as tried and never made, item 1158), sent, or may have been sent.
  The line above the result counts them. A click, a double click, a click at a point, a drag at a point or Enter that
  has no check of its own (it wrote nothing that is read back and named nothing it expects) is checked by whether the
  page reacted to it (item 1744), from the same looks as item 739 and with no wait of its own: **verified** with what
  changed (its address, a tab, a dialog or a download, a request it sent, its content, the field that has the
  keyboard), or **uncertain** when nothing did within half a second. That says that the page did something, not that it
  did what the step was for: a wrong button that opens a menu reacts too. A page that changed by itself after Dot's
  last look (a view, or the end of a step Dot ran) and before the step, or started a request then (a clock, a feed, a
  carousel, a poll), tells nothing by its content changing or a request it makes: such a change is uncertain, and only a new address, tab or dialog, the keyboard in a field, or a
  request the step's page sent to its own site that is not a read counts there. Dot's watch of a page's changes starts
  with each view it reads, beside the read. A step that named what it expects is judged
  by that alone. The counts of each call (`tally` of its `tool_result` event) feed the run's account
  ([runs](runs.md)).
- A press (a click, a double or right click, a check or uncheck) first looks whether its element takes the pointer
  (item 1153): Playwright's own trial of it, which sends nothing and lets the cookie banner's decliner run, twice for at
  most 1.5 s. The same thing still in front of the element on both looks is said at once, named, with how to close it
  (on the owner's Dot such a press waited its whole 8 s to be told, 24 times in a week); a cover that goes or changes
  between the looks (an animation, a toast, a loading mask) leaves the press to wait its own time, which the looks are
  not taken out of (item 4076).
  When what lies in front is the element's own label (a styled checkbox or radio whose field hides under it, as
  Shopify's and Okta's do), a click, check or uncheck lands on the label, as a person's would, and the box is read
  back; a link or a button inside that label is never pressed in the field's place.
  Two kinds of check are made, both by reading the page, with no model:
  - What a step wrote is read back once the page took a turn: the field a `fill`, `type` or `insert` wrote into, the
    option a `select` left chosen, the box of a `check` or `uncheck`. A field that holds the text is verified, as
    written, as the page formats it (`5551234567` shown as `(555) 123-4567`: the same letters and digits), or with
    what the page adds before or after it (`example.org` shown as `https://example.org`, `100` as `100 kg`; a text of
    fewer than three letters and digits has to be the field's own, item 1149), whether or not it held that before
    the step. A field, a dropdown or a box that is as it was and is not what was asked fails its step, which went
    out and did not take, as a rich editor that drops a
    write does; a field that changed to something else (cut short, replaced) is uncertain, told by how many characters
    it holds and never by what they are, since a password typed into a plain field is no secret field to the page. A
    field that takes a secret (a password, a one-time code, a card, a login Dot filled in) is never read back, in any
    mode, and is neither verified nor contradicted: nothing Dot answers tells what such a field holds. A text with a
    line break is not read back, as the break may have sent the form.
  - `expect_text` and `expect_url` on a step name what the page must show once the step is done: exact words (4 to 200
    characters) that become visible, or a part of the address the tab comes to (looked for in its host and path, and
    anywhere when the part itself names a `?` or a `#`). Dot looks before the step goes: words or an address the page
    shows already, and words the same batch writes, would be seen afterwards whatever the step did, so they are not
    looked for. The step goes all the same, its line says so (`what it expected was not looked for`), and what else
    it named that can tell is still looked for. When nothing it named could be looked for, the steps after it in the
    batch are not run, since they were to wait for that sight (item 1164; such a step was refused before, which cost
    a round trip of the model and brought the same step back with nothing to expect). A guess in the model's own
    words given to a step (`expect`) is the call's, after the call's own and as far as its 300 characters have room
    (item 1164; a guess is an estimate and checks nothing, so one that does not fit is left out); words written
    beside the steps are the last step's (item 1161, above). After the step Dot waits for what it named, 10 s
    at most and 20 s over the steps of one batch, and less once the page has stood still for 3 s or a dialog opened.
    Seen is verified. Not seen is uncertain and never contradicted: what was sent may still land. The batch stops
    there, and the click is not tried again with a script: a second click of a form that answers slowly would send it
    twice. Look again (`browser_wait_text`, `browser_snapshot`) before sending the step again. The batch stops too
    after a step whose form was held back.

  A batch stops before a step that acts on what the steps before it left (a click, a key, a drag, a box, a dropdown, a
  text with a line break) when one of their own checks is not verified, while the steps that only write into a field go
  on: the fields of one form do not wait for each other, and its button waits for a look. Verified says that the page
  showed it, not that a server took it, and a change the page makes later than its turn shows in the next look. The
  call's own `expect` stays what it was, the typed judge's estimate of words the model chose, and is no check.

  A step's line also says what its page sent to its own site while the step ran, and what the server answered (item
  1158): `its page sent POST https://shop.example/order → 200`. It names the requests that are not reads (a `POST`,
  `PUT`, `PATCH` or `DELETE` that a form or a script of the page sent; a beacon, whose answer the page never reads, is
  not one), the first three, each without its query, and only those to the page's own site: the same host, or a name
  that ends in the same two labels (no list of public suffixes is read, so two names under `co.uk` count as one
  site). The page is heard from before the step until Dot's own look at what the step did is over, so a request the
  page makes by itself later, while the step waits for an answer or a sight, is not told as the step's. Dot waits for
  the answer, 5 s at most for a step and 10 s over the steps of one batch. An answer that has not come is said (`no
  answer yet`) and the batch stops there: the steps after it would run on a page whose server has not answered, and
  sending the step again would send it twice. A step that went out and then failed says what its page sent
  meanwhile, for the same reason. A press on a form's own button after which nothing left the page within half a
  second says that too (`its form sent nothing to the site within 0.5 s`), which is what was seen and not a failure:
  a page that keeps its work in itself sends nothing either, and the page below shows which it is. It is not said of
  a page that holds a socket open, which may have sent its form there, of a press that opened a tab still on its way
  (a form sent to a new tab goes out from that tab), nor of a dialog's form. A step that was not sent says nothing of
  what its page sent meanwhile: that was the page's own. An answer of 200 is no
  check of what the step was for: it says that the server took a request. That the page sent one is the page's
  reaction (above), and nothing more. It needs no word from the model: a click
  that names nothing it expects is still told by what it sent.
- `fill` replaces a form field's value, `type` presses a key per character (autocomplete sees them), `insert` puts the
  text into its field at once without key events (long text, post composers, code editors) and `drag` moves an
  element onto the element `to_ref` (HTML5 drag and drop or a library driven by the mouse). `insert` goes only into a
  text field or an editor; at any other element it fails, so the text never lands in whatever field has the focus.
  `type` and `insert` need a text that is not empty. A drop onto a password, card or one-time-code field is refused
  like typing into it, and a drag that fails releases the mouse button. `click_at` presses a viewport pixel from
  `browser_screenshot`; `drag_at` presses at one pixel and lets go at another, for a canvas, a slider or a cross-origin
  widget such as a captcha, where no ref reaches inside the frame. See [Captcha](captcha.md). Either is judged by the
  elements the last snapshot drew under its pixel, as a click on their refs is (item 1252): of the boxes there, in a
  frame too, each that holds no other, put in the place of the control above it (a button's icon presses the button),
  and all of them where boxes overlap, since the snapshot does not say which is on top; so a payment button is a payment
  by its pixel as by its ref. Where the snapshot drew nothing (a canvas), the step is judged by its pixel alone, as
  before, and so is one outside the part read of a heavy page. A step in a frame the last view left out, by a ref of an
  earlier view or at a pixel, reads that frame first and is judged as if the view had shown it (item 4284). A frame that
  cannot be read within two seconds, at work or reloading, makes the step ask as a payment in every mode, yolo and free
  mode included, and logs `browser_press_unknown`. `browser_upload`, which presses an element
  that is no file field, is weighed by its label for money too.
  `browser_captcha`'s own presses are weighed too, one at a time, before the mouse moves, by the elements the
  snapshot shows under them and by the policy's own reading of those elements' names - not by the typed judge
  `browser_act` adds for a label no pattern knows, since a check's own words explain the press. It presses nothing it
  cannot pass: a payment button that a page labels like a check is refused, and the run is told to press it with
  `browser_act`, which asks the user; a "Verify you are human" line does not press the button drawn beside it. The press goes to a pixel read again just before
  it and checked to be the check's own element, never to one a page covers with its own (item 1295, [captcha](captcha.md)). The tool
  runs under the browser's lock, so it never waits for an approval to hold that lock. A step at a pixel goes first in
  its batch (several in a row are fine): after a step that may move the page it is sent back, to be taken from a new
  screenshot.
- In a rich editor (a contenteditable area such as X's composer) `fill`, `type` and `insert` give the editor the focus
  when it does not have it and wait until it has settled, check the field that has the focus for a secret, write, and
  fail when the editor's text did not change, instead of reporting done; a `fill` that leaves the editor holding its
  text, such as the text it held already, is done. A write that makes the page open another one, such as Enter in a
  search box, is done.
- `browser_requests` and `browser_extract` read the data of a page in one call, in every mode, a research run's too
  (item 714, an idea of makecindy/cindy's browser tools): they read and change nothing, under the URL rules every read
  of a tab holds (item 554), and what they give back is fenced as the page's text and makes the run untrusted.
  `browser_requests` lists the calls the page's own scripts made in the background (XHR and fetch, the last 50 of each
  tab, newest first, filtered by a part of their address as it is shown, its secrets hidden, so that no hidden value can
  be found by filtering on it), each with a number that names it as long as the tab keeps it (one more than the call
  before, so a newer call never takes the number of one the run listed), its method, status, type and size; with
  `number` it reads what the server answered to one, JSON written again compactly (after the guard some sites put before
  it, such as Google's `)]}'`, and a line at a time for JSON lines), any other text as it came, cut to the room of a
  page, with no offset to go on from, which the result says; an answer over 4,000,000 bytes is refused and none of it shown (item 3704). Outside `yolo` the value of a JSON
  key or of an address's parameter whose name says it is a token, a secret, a
  password, a session, a cookie, a CSRF value, an authorization, an API or private key, a signature or a credential
  reads `[hidden]`, in other text too (`access_token=…`, `api_key: …`), the texts of a JSON answer among it (an address
  it holds, a JSON written as text), as the cookies a script reads do (item 533); what a login from the password manager
  filled in is held back in every mode. The calls' headers are never shown. A page that went on to another document no
  longer holds the answers of the one before, and says so. `browser_extract` reads records by CSS selectors with Dot's
  own script, never the run's: for each element `records` picks (a result, a row, a card; none: the page), each field is
  the text of what its selector finds, or an attribute with `@` (`a@href`), at most 2,000 characters, `null` when it is
  not there; a field that takes a secret (a password, a one-time code, a card) reads `[hidden]` in every mode, and
  outside `yolo` so does an attribute whose name, or whose element's name or id, says it holds a secret (a CSRF token in
  a meta tag, a session in a hidden field). A part is said to be a part (item 3718): a list that stops at its `limit`
  is headed "20 of 137" (`50 of 137 record(s)` for records), "at least" when the tab has let older calls or console
  messages go, and records over the room of a page are cut with no next offset.
- `browser_console` and `browser_viewport` let a run check a page it built (item 746, as Chrome DevTools' console and
  device size do), in every mode, a research run's too; both are reads that change nothing in the page and run under
  the URL rules every read of a tab holds (item 554). `browser_console` lists what the current tab's page wrote to its
  console (`error`, `warning`, `info`, `log`, `debug`) and the errors its scripts did not catch (listed as `error
  uncaught`), newest first, the last 100 of the page since it was loaded (a page loaded again starts the list again; a
  route of the page's own scripts, `pushState` or a fragment, keeps it), `level` only those of one level (`error` has
  the uncaught ones too), `limit` at most (30 by default), each cut to 400 characters with the script line that wrote
  it. The list is fenced as the page's text and makes the run untrusted;
  outside `yolo` a secret named in a message or an address (`access_token=…`) reads `[hidden]`, as in
  `browser_requests`, and what a login from the password manager filled in is held back in every mode. `browser_viewport`
  gives the current tab a width (`width`, 200 to 3000 CSS pixels, 390 being a phone's) and a height (`height`, 844 by
  default) with a DevTools size laid over the tab's own, so that the page lays itself out for it, as at a phone's width; a
  snapshot or a screenshot then shows it, and the tab keeps the size across pages it loads, other tabs keep theirs. With
  no `width` the tab goes back to the size every tab has (that of Settings › Access › Browser, or its window's where pages fill
  it). It is a size alone: no touch, no phone's user agent, no zoom. In the
  open Chrome of the owner (`attach`) it fails saying so: the window is theirs, and Playwright puts no emulation on it.
- `browser_eval` runs JavaScript in the page of the run's own tab, in either mode, and gives back its value as JSON: an
  expression (`document.title`), a function, or a promise it awaits (`timeout_s`, 30 seconds by default, at most 600).
  It reads what the snapshot shortens (a whole list, a table, the data behind a page) and does in one call what would
  take many steps. A value of more than about 1,000,000 characters is cut in the page and the call says so (item 3704).
  Given `refs` of the latest snapshot (at most 20, item 738), the script is a function called with
  their elements, in that order, in the frame they are in (`browser_eval(script="(el) => el.click()", refs=["e12"])`),
  as the `args` of Chrome DevTools' `evaluate_script` are: it reaches the very element a step points at without a
  selector written for it, as a button that a click of `browser_act` does not move because it listens for other events
  (some of Slack's). Given `selector` instead of `refs` (item 781), the script gets the first element the CSS selector
  matches, in the same call: `browser_eval(script="(el) => el.click()", selector="button[aria-label='Send']")` is the
  Fast-Track click a snapshot, a find and a step would take three calls to reach. A ref gone since the snapshot, of
  another shape, or refs of two frames fail the call with what to do. A page that answers nothing fails that lookup
  within two seconds, as a step does; one that has answered is given as long as an action to hand the element over, so a
  busy Chrome is not told the page is stuck. A script that throws fails the call with its message; one still running
  when the wait ends goes on in the page, and the call says so. A script runs only on the origin its call was asked for
  (item 3711): when the tab has gone to another site by the time the script would start, as while an approval waited,
  nothing runs and the call fails. The page is settled after every script as after a step, so a script that leads the
  tab elsewhere lets it land, also when the page answers after the script's value came back (item 270), and says where,
  and the URL rules hold after it as after a step: a forbidden address resets the tab and fails the call. The value is
  fenced as the page's text and makes the run untrusted. As an action it is a click of medium risk on the tab's page:
  the aggressive and balanced presets allow it, the cautious preset asks, a research run does not have it and a `yolo`
  run does it without asking. What the script does inside the page is not checked or paced action by action, as
  `browser_act`'s steps are; what its page sends meanwhile other than reads (a request that is not GET, HEAD or OPTIONS:
  a form, a site's API called with the page's session) is said with its value and in the run's log
  (`browser_script_sent`), its method, host and path and how many times (item 741), and nothing of it is held back or
  asked about; its words are read for a secret, as a command line's are: in a run that read outside content, a script
  that carries a key or a secret Dot holds is refused in every mode, `yolo` too (item 561, *No secret out* in
  [Safety](safety.md#safety)). In every mode, `yolo` and free mode too, its press on a control that pays as
  `browser_act` judges a click (a button or link such as "Pay now" or "Place order") is stopped in the page, also one a
  timer it left makes later, and the call fails (item 2976, *A page script presses no control that pays* in
  [Safety](safety.md#safety)): the run presses that button with `browser_act`. Outside `yolo` it is refused on a page
  that holds a password, one-time-code or card field, in any frame (a script reads a field's value whole, one Chrome
  filled in too), and from then on no text a browser tool of that chat gives back shows the values of the site's
  cookies, the ones long enough to be a session (a plain word such as `dismissed` is no session): they read `[hidden]`
  in the script's value, in its error, in where it led the tab and in what a later tool reads, and the judges and the
  log lines that name a refused address do not have them either (item 533); a screenshot shows a page as pixels, so a
  cookie a script wrote into its text shows there. It takes the place of AppleScript's `execute javascript`, which lands
  in the front window of whichever Chrome macOS picks when several run (item 263).
- `browser_scroll` turns the mouse wheel over the page's centre, or over a scroll container it names, and reads the
  page once the wheel has moved it and it stands still (item 1029): a wheel lands after the call that sends it, late on
  a busy Mac, where a page read too soon said "no change". A wheel that moves nothing (a page at its end), or a page
  that does not answer where it stands, is waited for one second at most. A call that names no direction scrolls
  down, and the distance is read by the name `amount` as well as `pixels` (item 2601).
- `browser_wait_text` waits until a text is visible and says after how long. The text counts as the page view names
  it (item 1154): visible words, or the placeholder of a field, the `aria-label` or label of an element (an icon
  button) and the alt text of an image; a step's `expect_text` is read the same way. A wait that begins while the page is
  leaving for another (a click that went to a slow page) waits for that page within its time first (item 1035): the
  page answers nothing while it goes, and the wait failed after 2 s. A page whose script holds its main thread (X or
  Google Cloud building a view) is asked again within the wait's time too (item 1134). When the text does not come in
  time the call fails and still shows the page, as what changed since the last view, so no snapshot is needed to decide. A dialog
  that opens in front of the page during the wait ends it at once, saying so (item 698): the text would not come until
  the dialog is answered. A dialog that holds the text is the text appearing; a cookie banner ends no wait. A wait that
  has gone on for 5 s ends too once the page has stood still for 3 s, no change in its documents (those of its first ten
  frames), no page loading, no request started or under way and no WebSocket open, saying so (item 774): over 30 days of
  the owner's runs 60 of the 64 texts that came did so within 5 s, while the 42 that did not kept their runs 20 s at the
  median, mostly a guessed thank-you text after a form that had not gone. A page that keeps changing, waits on its
  server or asks it every few seconds is waited for to the end of the wait's time. The text is looked for in the page's
  first ten iframes too, as the snapshot shows them (item 800): a sign-in or a payment box in a frame.
- A dialog, or a cookie consent banner, open in the viewport is listed first, under "in front of the page",
  and the line above the page says how many are open. A click that another element takes fails with the name of that
  element and what to do about it (close or answer the box, or press Escape). A page whose script holds it, so that it
  answers nothing, fails a step within two seconds, saying so, and a view of it hides a filled field it could not ask
  about (item 471).
- Password, one-time-code and card fields are never filled by a step of `browser_act` outside `yolo`: there the step
  is refused, and the browser is yours to take over; in `yolo` the run fills a password or a one-time-code field itself
  and the record of the step says why it would have asked (items 429 and 443, see [Safety](safety.md#safety)), once the
  main model let it through when the run read outside content (item 525). A card field carries a payment's flag, and
  is handed to you in every mode, `yolo` and free mode too (item 2140). A login of your 1Password is the one other way in, in every
  mode (item 493): `browser_logins` lists the logins Dot may fill (titles and websites), and `browser_fill_login` fills
  one into the current page, each fill asking you first outside `yolo`. A fill is for the login and the page address
  its call named (item 3711): when the login the call names is another by then, its websites' hosts changed or the
  page's address did, nothing is filled and the run is told to look again. Dot fills it, not the model, and the values
  show in no result of the chat's tools. The logins of Dot's own vault (Settings › Access › Passwords, item 621) are filled the same
  way (its cards are kept there and filled into no page), and so is a login you typed on a card because none fitted
  (`ask_secret` with `sign_in`, item 4378, [Safety](safety.md#safety)): it is filled on pages of exactly the address
  the card named, never into a field for a payment card, and in `ask` and `auto` your answer on the card already allows
  one fill of the username and one of the password for that task, where a rule of yours does not ask. It needs nothing saved before, so `browser_fill_login` is offered wherever the browser is, and `browser_logins`
  while 1Password is connected or the vault holds a login. A new account's password is made by Dot (item 740):
  `browser_create_login`, given the refs of a sign-up form's password field, of the field that repeats it and of the
  username's, and the account's username, makes a password of 16 characters (`secrets`, each of lower and upper case,
  digits and signs), keeps the login in Dot's vault first (its website the page's origin, a note of when it was made),
  then fills it as a vault login is filled, under the same rules (outside `yolo` you are asked first, as for a fill; in
  `yolo` it runs at once), and takes the login back out of the vault when the fill fails; an account keeps one login
  (item 1290): when the vault already holds a login of that site and username the call is refused and names the login
  to sign in with, and when the sign-up never went through the run calls again with `replace`, which changes the
  password of a login Dot made (never one you saved), keeps the old password in its notes and, when the fill fails,
  gives the old password and notes back (the approval says it replaces one). When the vault cannot take the login back,
  the run is told so beside the fill's failure, not to send the form and to tell you; and a site and username the vault
  holds more than one login of are refused with every id, nothing made or changed (item 3716). A login is the same
  account by its host and port, however you wrote the website (`github.com`, `https://github.com` and
  `HTTPS://www.GitHub.com/login` are one), and its username without case and blanks; every password a replace left
  behind stays in the notes, a line each, the oldest first, and past the notes' 1,000 characters the oldest lines go
  first; two calls for one account that start together go one after the other, so that one of them finds the login the
  other made (item 1294); the model never chooses, sees or records the password, and the run is told to make no password
  itself. A password or a code goes only into an input,
  a textarea or a dropdown, never into an element that is edited (`contenteditable`); a ref that names an element inside
  the label of a field names that field. A read-only field takes no part of a login, and is refused at once, saying so
  (item 1175): a sign-in in two steps keeps the username read-only on its password step, where the password goes
  alone. A form with no method is a form that sends by GET, to a browser: before a password or a code goes into it, Dot
  makes it send by POST, and keeps it so as it is sent (item 775). A vault login's
  password is in the Mac's Keychain (service `dot-vault`), never in Dot's database, whose record of a login holds its
  site and username alone. It fills only on the login's own site: the host the login names, a host under it, or a
  sign-in host of the same domain by the Public Suffix List (item 2318: a login of `appstoreconnect.apple.com` fills on
  `idmsa.apple.com` and `account.apple.com`, where Apple signs in; two sites of GitHub Pages or Heroku are two domains,
  since anyone may have a name there). A website that is itself a public suffix (`github.io`, `co.uk`) names no
  site of its own, so a host under it never fills (item 3465). A sign-in host is one label right before the domain (`idmsa.apple.com`, never a
  name under another host), and that label is `idmsa`, `appleid`, `account`, `accounts`, `login`, `signin`, `sign-in`,
  `auth` or `sso`, names a platform keeps for itself: the list misses some domains that host anyone's pages (a blog of
  `wordpress.com`, a Zendesk tenant, a Google Site), and those never get a login saved for the provider's own site. A
  run is told that a site you are signed in to is signed in in Dot's browser, and never to read or copy a browser's
  cookies or profile (yours or Dot's) to use a session in a browser it starts itself (item 2324: a run did both on
  2026-12-01); that is an instruction, not a guard: the shell can read those files, and in `yolo` nothing asks. Dot
  carries the list (`vault/public_suffix_list.dat`, the date in `vault/suffixes.py`). On a page of another domain the
  refusal sends the run to the login's own site to fill there,
  and when that site sends it back to a page of a domain the login does not name (the Azure portal signs in on
  `login.microsoftonline.com`), it does not fill and tells you so in one line; whether the login should name that page
  too is yours to decide (item 1208), and the line says the one step that does it if you
  know the page as the site's own (item 1958): in Dot's vault, which keeps one website a login, a login of its own
  for that host with the same username and password (Settings › Access › Passwords); in 1Password, the host added to the item's
  websites. A run never adds a host to a login; a field in a frame of another site (App Store
  Connect's own sign-in page holds its form in a frame of `idmsa.apple.com`) gets nothing either, and the refusal
  names the frame's host and has the run tell you so in one line, rather than try the fill another way (item 1342);
  never a password or a code in your own Chrome
  (`attach`: that Chrome's requests are not held, so nothing would keep a value out of an address), and not in a chat in
  which a script (`browser_eval`) ran in a tab that is still open: there the fill first closes every tab of the chat and
  opens the page again in a new tab, with no history, and asks the run to fill again with that page's refs (item 697;
  outside `yolo` you are asked for each of the two calls, the first of which fills nothing); once it filled one, no
  script runs in the chat's tabs while that tab is open, a new one beside it neither; the refusal names the tab by its
  number, to close with `browser_close_tab` and its `index` (item 1100). [Safety](safety.md#safety) has the whole of it. Outside `yolo`
  the run never reads such a field's value either: the page's lines show `[hidden]` and a screenshot covers the field
  (item 467). A `<select>` that takes a card's expiry (`autocomplete="cc-exp-month"` or `cc-exp-year`) is one of those
  fields (item 554). Cookie banners are declined (`decline_cookie_banners`; a click on a banner that goes away under it
  is no error, and one that fails with the banner still there is logged as `consent_decline_failed` with the page's
  address, and why the banner could not be counted
  when it could not).
- A conversation thread keeps at most `max_tabs` tabs open, and closes the tabs it is done with (items 696 and 2152):
  a tab that is not its current one once unused for `background_tab_idle_s` (300 s; 0 keeps it), while its run works
  as well; and, when a run ends (done, failed, stopped or not verified), every tab of its chat: those it opened and
  those a page opened from them. A run that ends needing something of you (a sign-in or a code to type in its page)
  keeps its current tab for your answer, which goes on from it, until `tab_idle_s` (600 s); the next run of the chat
  closes it as it ends. `keep_tabs_after_run_s` (0 by default) keeps the current tab of any other run's chat that many
  seconds for you to look at it, a helper's chat aside. Each chat, and each task of a chat (`[agent] chat_tasks`, item
  1984) and each helper, which work in chats of their own, has tabs of its own: two runs at work on the same site work
  in two tabs, share the profile's sign-ins, and never read, act in, switch to or close each other's tabs, since every
  browser call names its chat and is held to that chat's tabs in the browser layer, whatever the model asks; a chat has
  one run at work at a time. `browser_close_tab` without an index closes every tab of the chat but the current one. Only
  the chat's own tabs are closed: those of a chat at work at the
  same time, and a tab you opened yourself, are not. A tab opened from one of the chat's tabs (a link or a page that
  opens a new tab) is the chat's, also when you opened it that way (a middle click in a tab of Dot's in your Chrome).
  The current tab is told which closed. A tab number the chat no longer has (`browser_switch_tab`, `browser_close_tab`
  with a number seen before the tabs were tidied) fails naming the tabs the chat has now, by number and address, and
  the last tabs that closed without the run closing them, with what closed each: Dot, when a run ended, once it
  stood unused or to stay within `max_tabs`, or its page or Chrome (item 1209). A tab whose page does not answer a script as simple as `1` within the navigation
  timeout (`navigation_timeout_s`; a page stuck in a loop of its own, a Chrome too loaded to answer) fails saying so,
  and that it is to be closed and the page opened in a new tab (item 753): it was told as a document not yet parsed.
  While a navigation of the tab is under way the page is asked so before Dot waits for it to commit, so a stuck tab
  is told after that one timeout (item 2079): the two waits one after the other ran past `browser_snapshot`'s own
  45 s, which cut the call with no word of what was wrong. A
  page busy for a while (a heavy app starting) has that whole time to answer. A page `browser_open` or `browser_new_tab`
  has loaded that answers but has not settled within that time (still being parsed, or busy past the quiet window) is
  shown as it is, with the note that it is still loading (item 954): the open failed, and the run read the very page
  with its next call. A navigation Chrome cuts off (`net::ERR_ABORTED`: a redirect or the site's own script sent the tab
  elsewhere before the page committed) is no failure when the tab stands on a real page afterwards (item 1296): it
  waits a moment for that page to commit and be parsed, runs the same landing and settle checks as for any page, and
  shows it with the note "the page redirected to <address>"; a tab that stands on no page (blank, Chrome's error page,
  or where it was) is sent again once, whatever `navigation_attempts` says, and a second cut fails as before. `web_*`
  reads of a scratch tab take the same road: the address they report is the page the tab ended on.
  A navigation that fails says why when Chrome's error names it (item 2418): a page answered with an error status and
  an empty body, for which Chrome shows its own error page, fails with "the page got HTTP <status> and an empty body"
  (a 404 or 403 with a body is read and says its status as any page does), and a host the DNS does not know with "the
  host name could not be resolved"; any other failure says "navigation failed", with Chrome's error in its context.
- `browser_upload` hands the files straight to the file field of the element it is given (item 704): the field itself,
  which sites move off the screen or put under an icon (a click on such a field waited eight seconds and failed), the
  one file field inside it, as in a label that wraps a hidden field, or (item 745) the field its label (`for`) or its
  `aria-controls` names, or (item 754) the file field a click at its middle reaches, one made see-through and laid over
  the button it looks like, read once the element is scrolled into view, as a click would be (item 1144), so that a
  dropzone below a long form or in a dialog's list is found too; a control of a web component finds its field in the
  component's own shadow root. Otherwise
  the element is clicked and the file chooser it opens takes them; a click that waits for the element to hold still and
  does not get it within `action_timeout_s` (a custom "choose file" button a script keeps redrawing) is made once more
  without that wait, but only when the element itself lies at its middle: a forced click lands on what is there, so a
  button under a layer (a bar that sends a form, a cookie banner) is not clicked through it, and the layer is never
  clicked in its place. When no chooser opens and the page has exactly one file field, that field takes them, since no
  other control can be the one meant. A field beside the element, on a page with several, is not taken, as it may be
  another control's.
  A control the page drew anew since the view that showed its ref (a mail or post composer redraws its toolbar, also
  while the upload waits for its yes; the ref was then "not in the latest snapshot") is looked for in a new snapshot of
  the whole page (item 1199): the one control of the same role and name, in the same frame, takes the files, and the
  page's notes say which ref it was. Not when the page is at another address than that view's, when the view or the new
  snapshot was of a part of the page only, and not when the page now shows no such control or several: then the upload
  fails as before, saying to take a new snapshot.
  The page is given copies Dot makes of the files (item 681), 200 MB a file and 400 MB a call at most; a larger file is
  refused before any is copied. A copy or an upload that fails or is stopped leaves no copy behind, except once the page
  was given the files, which it reads when it sends them; copies older than a day are removed at a later upload (item
  3705).
- With `idle_close_s` (seconds; 600 by default since item 1168, the time after which the chats' own tabs close; 0 keeps
  it open until the daemon stops; item 454), Dot's own Chrome (`own`) closes, the Playwright driver with it, once
  nothing used it for that long: no chat's step is under way in it, no run at work holds tabs in it, no page is being
  read in it for the web tools or watched under "Dot's computer", and its window is not
  the one in front. The next call that needs it starts it again on the same profile, signed in as before (a profile
  keeps its session cookies, item 453; Incognito keeps nothing); the chats' tabs go with it, and so does a page you
  opened in it yourself and left behind its window. Dot's Chrome is a copy of Google Chrome that runs from Dot's own
  home (below), so a click on Chrome in the Dock still opens yours while it runs; the mode `attach` lets Dot work in
  your own Chrome instead.
- Only one Chrome can hold a profile, and a `dotx` command (`dotx chat`, `dotx resume`, and `dotx run` with no daemon
  of its home; with one, `dotx run` hands its run to the daemon, which works in its own Chrome, item 1203) works in a
  process of its own beside the daemon, each with its own Chrome (item 1198). When one of them must start Dot's own Chrome and the other's
  holds the profile, it asks that one to let go: a Chrome no work uses at that moment (no chat's step under way in it,
  no run at work holding tabs in it, no page read in it for the web tools) closes within about
  two seconds, whatever its idle time and wherever its window is, and the asking one starts its own on the same
  profile. A Chrome a run of the other process works in is kept; the start waits 20 seconds and then fails with *Dot's
  browser is in use by a run of another Dot process*, to be tried again once that run no longer uses it. A Chrome
  window no Dot process started (Sign in…, or one you opened on the profile) is never closed: the start fails at once
  and asks for that window to be closed.
- A call that waits for Dot's own Chrome to start and is cut (its own limit ran out, or its run was stopped) ends only
  once the launch is over and the Chrome it started is closed, so that no Chrome is left holding the profile (item 144).
  A call cut at its limit then takes the rest of the launch, which Playwright ends after 30 seconds at most, past its
  own clock: its `tool_result` says how long its tool ran (`ran_s`) and the log says `tool_overran` when that is five
  seconds past the limit (item 1406: a `browser_requests` call had run 102 s on a limit of 45).
- The address rules judge the pages Dot intercepts. With `[browser] debug_port` set (0, none, by default), a script of
  a run reaches Dot's Chrome over DevTools on this Mac, and what it makes Chrome load outside those pages is judged by
  nothing of this. Code mode reaches no network at all. What else is not judged, as Chrome itself runs outside the
  sandbox of a run's processes: the service worker of an extension installed in the profile (a run loads none since
  item 3242, and the code that loaded one is deleted, item 3256); the hops of a redirect a frame of another site starts
  by itself (above), which reach their server, a `307` keeping the method and body of a form's post; and a page's
  WebSocket, which Chrome opens with a `GET` whose answer the page cannot read unless the server speaks WebSocket.
- `[browser] allowed_hosts` and `blocked_hosts` limit the sites of the browser tools and of `web_fetch`, and the
  addresses a call of the web-research server's tools holds (`web_scrape`, `web_extract`, `web_map` and
  `web_crawl_start`, item 583: checked as `web_fetch`'s is, and a long one is flagged as it is, see
  [MCP servers](extending.md#mcp-servers) for what they do not reach); a host also
  matches its subdomains, and an empty `allowed_hosts` means every site. An entry is read as a host is, so that one
  spelling names a host in all of them: an international name written in Unicode or in punycode, with the dot of an
  absolute name, or as a numeric address (item 554). The blocked list starts with the cloud-metadata hosts. Dot's own
  interface is never opened, whatever the lists say: this Mac on `[server] port` in any spelling (`localhost`,
  `127.0.0.1`, `[::1]` and the like), and the names of `[server] reach`; your Chrome may be signed in there. One page of
  it passes: the one a sign-in comes back to (`/oauth/callback` on this Mac at `[server] port`), which macOS may open in
  Dot's own Chrome when you sign in from Settings › Connect apps; Chrome opens it as a page and nothing else of the interface, and a
  run whose tab lands there still has the tab reset (item 448). A page a run showed passes too, whatever the lists say
  (`/pages/<id>` exactly, at the address `show_page` gives the run, item 601): the run opens it to see what it showed.
  It is sandboxed wherever it opens, so its scripts reach neither the API nor the UI, and anything it loads of the
  interface stays refused. A server of this Mac on another port opens as any site.
  A file of this Mac (`file:`) opens in neither browser: a page opened from disk could lead the browser to any other
  file, past the rules on reading files. The refusal tells the model what to do instead (item 596): read the file with
  `read_file`, which those rules judge; show a page it made in its workspace with `show_page`, which draws it in the
  conversation and whose Open shows it full size in your browser (item 598, [Runs](runs.md)); look at that page itself
  by opening the address `show_page` answers with in `browser_open` (item 1344); write the path of any other file of
  its workspace in code in the answer, which the panel beside the conversation shows. In Dot's own Chrome
  every request is checked as Chrome sends it, not only the address a tool opens: a page (in a tab, and each hop of a
  redirect) must pass both lists, and anything a page loads (a script, a picture, a fetch, a worker) must be neither a
  blocked host nor Dot's interface, so a page of an allowed site still loads its parts from wherever it keeps them; what
  a page makes itself (`blob:` and `data:` addresses) reaches no server and passes. A form somebody sends goes once:
  Back, Forward and Reload, whoever goes there, ask for the page that answered it by its address, with nothing the
  form sent (item 4111). Where Dot could not hear whether a form like one that went is sent anew (a frame of another site
  that submits itself as it opens), it is not sent either, and the step says so; the steps after it in the batch are
  not sent, since the page is not that form's answer (item 4156). In your Chrome (`mode = "attach"`) Dot holds none of
  its requests, so as not to slow or stall your own tabs.
  What is not held is judged where it lands (item 554): a tab of Dot's on a refused address, and a frame of its page on
  one, is reset before anything is read from it or done in it. Every view, text, picture and search of a tab, every
  step, script, scroll, wait and upload asks first; a tab a page opens (a popup) is asked as the chat takes it in, also
  when the tab that opened it closed first: Dot remembers the ids of its tabs and of what they opened (item 3993), and
  closes a popup whose chat let go of its tabs, or made them clean for a login or for you, meanwhile. A page of Dot's
  own Chrome that no chat holds and no tab of Dot's opened is asked where it landed, and again wherever it goes next,
  without being taken into a chat; it is closed only when it is on a refused address and two resets of it fail. One
  that starts blank is not asked, as a tab Dot is making starts so, though its requests are still checked. A dialog or
  a download that a popup begins before it is a tab of the chat is answered or saved as the chat's own, also when the
  popup closes itself first, as a tab opened only to start a download does; one whose chat let go of it meanwhile
  has its download cancelled instead (item 4012). When no tab of the chat is left to note a saved download on, the
  note waits for the chat's next tab (item 4017), and a tab picked for the note that closes while the file saves
  hands what is still unread on it to a tab the chat still has, or to that wait, which releasing the chat's tabs
  does not drop (item 4024). A popup that names no opener and closes at once is no chat's: a download it began is
  dropped, not saved, and the log says it closed itself (item 4017); a held download of a page no chat holds whose
  setup fails is cancelled the same way (item 4024). A page
  of the tab that goes there on a timer, after it was read, is found by the next call, which fails and says so. A
  frame is left for a blank page, with a note, and a frame that goes there while the page is read fails that read.
  Whatever the browser, the daemon itself refuses a navigation to its interface that a page of another site started
  (`Sec-Fetch-Site: cross-site`), save to the page a sign-in comes back to and to the pages runs showed. A host is read
  the way Chrome reads it (international names, the numeric spellings of an IPv4 address, a trailing dot), and an
  address with a backslash before its query is refused. A tab Dot opens waits until Dot checks each hop of its
  redirects. Chrome tells of a popup only once its page has answered, so the hops of the popup's first redirect, and of
  a redirect that a frame of another site starts by itself, are sent before Dot can ask about them (Dot's own Chrome as
  well): a hop to a refused address reaches its server, and nothing of the answer is read, since the popup or frame is
  reset when it is taken in or read. A page that cancels a request while Dot is judging it makes Chrome refuse the
  verdict ("Invalid InterceptionId"); that is logged only at debug level, and any other refusal as
  `browser_hop_unanswered`.
- `raise_window = false` (the default) keeps the window in the background while a run works: every tab Dot opens, a
  run's or a quiet read's, is created in the background (a new tab opened the usual way brings Chrome to the front of
  the Mac), and it still paints the page under Dot's computer. Such a tab is told by the id Chrome gives it, also when
  Chrome reports it before its address commits. A new tab that Chrome does not hand over within `action_timeout_s`,
  that cannot be set up or whose run stops meanwhile is closed, not left open with no chat to close it (item 800). The
  error of one not handed over says what Chrome lists of it (item 1002): gone, or its address, whether Playwright
  attached to it and whether it is in the browser context of the other tabs. For a tab Chrome still lists it also
  says whether Chrome names the tab's window, which is the first thing Playwright asks of a new tab before it reports
  it, and how many pages Playwright did report meanwhile and of what kind (blank, a new tab of Dot's, or at an
  address, which is never named: in the owner's Chrome it may be a tab of the owner's; item 1160). The cause of such
  a tab is not known yet, and these tell the browser's side of the handover from the page's the next time. A
  quiet read's tab is closed the way it was made, through Chrome's own `Target.closeTarget`: Playwright's close never
  came back for a tab whose failed navigation Chrome was still committing its error page in (item 960). A close that
  fails after the page was read is logged and no longer replaces the page with an error (item 1297): the tab is closed
  again at the next round of the idle reaper.
  macOS can bring a newly started Chrome to the front, and Chrome can do the same when a page opens its own tab.
  With Accessibility, Dot gives focus back to the earlier app only while that Chrome is still in front. This explicit
  restoration yields to a pending or live signed Mac hold; a skipped or stale restoration is never replayed, and the
  browser session remains open. It cannot undo an issued activation or suppress other Chrome or macOS focus changes,
  browser page actions, or
  the separate visual raising behavior: with `true` the window comes to the front at start, with each new tab and on
  tab switch. With `false` switching tabs does not raise the window. Take over brings the tab to the front either way.
- `remote_input = true` (the default) lets you use the page of a run you hold from the screen that shows it, a phone's
  too (item 470): the run is held as for Take over, nothing comes to the front of the Mac, and your taps, scrolls and
  keys go to the page while the run waits. Nothing of what you type is kept. A tab a tap opens is not the one the
  picture shows. Settings › Access › Browser switches it. While you hold the Mac from the phone, taking a run over from the
  screen is refused with "Desktop input paused" (item 3544), for the phone that holds it too. Taking a run over, on the Mac or from the screen, first gives you a
  page no script of the run is in, when one (`browser_eval`) ran in the chat's tabs: it could have left a listener that
  copies what you type, so the chat's other tabs close and the current page is opened again from its address (a form
  it was the answer of is not sent again), and the run's next view says so (item 554).
- `headless = true` hides the window. Starting Chrome and loading the first page took about 2 seconds with it on an
  Apple-silicon Mac; later calls take well under a second. When Chrome crashes or the connection to it is lost, the
  next call starts it again.
- Chrome runs with its sandbox on. Playwright would start it with `--no-sandbox` unless told otherwise, which makes
  Chrome show a warning bar and weakens the browser that opens untrusted pages.
- Which Chrome app Dot's windows run on (item 2774): while any process of an app runs, macOS takes the app for running,
  and a click on its Dock icon, or a link opened in your default browser, brings forward that instance, which may have
  no window, and shows nothing. macOS tells apps apart by where they are, so Dot runs a copy of the Chrome `channel`
  names from its own home (`<home>/browser-app/<version>/`, item 4091): the same program, version and signature, and a
  click on your Chrome's Dock icon opens your Chrome as it always did. The copy is a clone, made at once and with no
  room of its own while your Chrome is not updated; when it is, the next start makes a new one and removes the old one.
  That start takes about 11 s longer, once: macOS reads a new copy through before it draws, and Dot waits until the
  first page draws, 30 s at most. Before each start Google's signature on the copy is checked, and a copy that was changed is made anew. It runs with
  `--disable-updater-scheduler`: without it Google's updater takes the copy for your Chrome, and yours is no longer
  updated.
  Every session of Dot's, a headless one too, the sign-in window and the window of a human check run on it, since sites
  such as Google refuse automated or test browsers; only `dotx doctor`'s launch check, which opens no profile, runs
  on Playwright's bundled Chromium (install it with `uv run playwright install chromium`; until then the check starts
  nothing and says so). `channel` is `"chrome"`, the Google Chrome installed on this Mac, by default; `"chrome-beta"` and
  `"chrome-canary"` are Google Chrome Beta and Google Chrome Canary. An older Chrome that opens a profile a newer one
  wrote can drop its cookies for good, so before each start Dot reads which version used the profile last. When that was
  a newer one, the newer Chrome is started once more without a window and says the cookies, and the older one is given
  them; all else in the profile stays as it is. One such carry works at a time, and one that ends with fewer cookies than
  the profile had (more than five in a hundred missing; one may always be) puts the profile back and says so. The profile as it was is kept
  in `<home>/browser-before/`, which no run can read. It goes when Dot or its browser next starts after fourteen days,
  and at once when you clear or delete the profile or import sign-ins into it, none of which runs while a Chrome of
  Dot's starts on the profile.
  With no Chrome as new installed the start is refused with what to install, and no sign-in is lost. Closing is also
  Dot's: its own Chrome ends when its session ends (idle for `idle_close_s`, a switch, or the
  daemon stopping), the sign-in window being the one exception: it is yours to quit, or Done on the phone closes it, and ten idle minutes close it only after the phone has used its cast or input (item 3447).

## The owner's own Safari

**Experimental (Deneysel).** See [Maturity](maturity.md).

Dot's Chrome is a profile of its own. When the work needs your own Safari, where you are signed in and Safari's AutoFill
holds your passwords, four tools drive its pages the way the browser tools drive Chrome's (item 1959): `safari_open`
(an address in a window of Dot's own: a new window the first time, then that one again; a tab of yours is never loaded
over), `safari_read` (the page's controls, each with a ref `s12`, and its visible text; a `query` keeps only what
mentions it), `safari_act` (a batch of `click`, `fill`, `select`, `check`, `uncheck`, `press` and `scroll_into_view`
steps on those refs, with `expect_text` on the step whose result matters) and `safari_eval` (a script of the run's in
the page, below). They are a
tool group of their own, `safari`, apart from `desktop` (item 2841): a task in Safari turns on only these four and
carries none of the Mac's schemas, and a task on the Mac carries none of Safari's. They exist where the desktop tools
do: switching those off (`[desktop] enabled`) takes them away, and switching Dot's own Chrome off (`[browser] enabled`)
does not.

- They run inside the page, through Safari's `do JavaScript`: no pointer and no keyboard. A read brings no window
  forward and goes at once while you work at the Mac; the first open brings Dot's window to the front of Safari's and a
  step focuses and presses in the page, so those two wait while your own hand has the Mac from the phone, as
  `browser_act` waits (item 4093); a script waits as a step does.
- **Which tab.** A chat keeps the tab it started in: the one `safari_open` opened, or, for a chat that starts with
  `safari_read`, the front tab of Safari's front window, unless another chat worked in it within a quarter of an hour. Safari gives a tab no id, only
  its place in the window, which shifts when you close a tab beside it. So Dot leaves a mark in the tab: in the page's
  document, and in what the site keeps for that tab alone. The page script does nothing in a page without the mark and
  says only that it is another one. A tab that went to another site has no mark there. It is followed in the window Dot
  opened alone, while that has one tab, within half a minute of a step that reached its page. Else the run is told that
  the tab is lost, and the page that stands in its place is neither read nor loaded over, in Dot's own window too, where
  you may open tabs of yours (item 4093). A chat that lost its tab goes on with `safari_open`; the tab you have in front
  is read in its place only where the run asks for that one (`front_tab`). A step goes only to the page it was read on.
- An element keeps its ref while it stays on the page, and a step whose element no longer shows the name and role it was
  read with is refused before anything is done. Enter sends the key only: it clicks nothing and submits no form, because
  what it would press was not judged as a click is; the button is clicked by its ref. It goes to the element it was
  judged at, never to whatever the page gave the focus to since, and when the buttons beside its field changed it is
  judged again by those that stand there now (item 4093). Those are the buttons of its form, wherever the page put them;
  one outside it counts where it pays, and a field with none beside it sends what it holds, as a chat's box does. A
  batch starts steps for 75 s at most, and nothing more is asked of Safari after 95 s; the steps left then are skipped
  and reported, so a call never runs past its time with steps sent and none told. An error after a step went out (a page
  Dot may not read, a closed tab) stops the batch with its report kept. A step Safari does not answer in 20 s may still
  have been done, and its report says so; one that never reached the page counts as not sent.
- `expect_text` proves a step only by words that were not there before it and that the batch did not type; what was not
  looked for, because the page or the time was gone, leaves the step uncertain. They are looked for in the whole of the
  page's text.
- A page the browser tools may not open is not read nor acted on in Safari either: Dot's own interface (you may be
  signed in to it in Safari, and a run there could answer its own questions), a host of `[browser] blocked_hosts`, and
  one outside `allowed_hosts` when you set it. The tab's address is judged before any script is sent to it, a
  document's own address again before what it says is used, and a step checks the document against the read before
  it acts. Safari gives no request hook as Chrome does, so a redirect or a page's own request can still reach such a
  host with your session; what comes back is never read nor acted on, and a tab of yours that shows such a page is not
  kept as the chat's. The address a step is judged by, your card shows and the run reads is the one Safari gives for
  the tab, never the page's own word.
- `safari_eval` runs JavaScript in the page of the chat's tab, with your session, and gives its value as JSON, as
  `browser_eval` does (item 4377). It takes an expression or a function; Safari waits for no promise, so Dot starts a
  script that gives one and asks after it, 30 s unless told otherwise and 60 s at most, and `await` and `fetch` work
  inside an `async` function. Statements and a top-level `await` go in a function, and Safari says nothing of why a
  script did not parse. It runs behind Dot's payment guard (*A page script presses no control that pays* in
  [Safety](safety.md#safety)), and is judged as `browser_eval` is: medium risk, your rules see the whole script, a
  rule that holds `browser_eval` holds it too, its value is untrusted, and outside `yolo` it is refused on a page that
  holds a password, code or card field. It is refused too in a tab another page opened: open the page with
  `safari_open`. It takes no refs; it finds its own elements.
- What they reach: the page and the frames of its own site, and open shadow roots. A frame of another site, Safari's
  own windows (its AutoFill list, the sheet that asks for your Mac's password, a download prompt) and a check that
  wants a real key or click stay with `desktop_act` on Safari's window, whose results then say so.
- A batch is judged as `browser_act`'s is, by the same function on the elements of the chat's latest read: the same
  flags (a payment, a message sent, a public post, a credential), one payment and one paced public action a call, the
  typed judge on a click whose label no pattern knows, and the payment's amount from its labels and the page's total.
  `tests/unit/test_freedom_contract.py` has their rows. An element is named by what a person reads on it: the words the
  page draws from a slot, a style or a picture too, without the signs that draw nothing. A label and other words that
  stand on the control are judged apart, a long name by the whole of it. A control is not pressed where nobody could
  judge it: it shows no word and its page's code does not say what the icon is, a secret stands among its words, or it
  holds more words than Dot reads; a box to tick or a field with no word is let through. A rule of yours that hands over or asks at the browser's tools holds for Safari's
  too; one that lets them through does not. A payment in Safari stays a hand-over in every mode: Dot stops
  before the button and you press it, and neither the caps' allowance, a typed yes nor the one-click choice reaches it
  (item 4093). A field the page marks secret (a password, a one-time code) takes text in a yolo or free run with the
  step's flag on the record, a card number is handed to you as a payment is (also in a field its page left unmarked but
  named for a card that pays, and any text that is a card's number by its digits; an identity card pays for nothing), and
  in any other mode only text you wrote in the run; its value is shown to the run by its length alone, in every mode,
  since Safari's AutoFill puts your own passwords there. A field the page marks for a one-time code (`one-time-code`) is
  not marked as a card's code for its words (item 4156); one named "Security code" or "CVV" is still judged a payment by
  that name. A password, a card's number or a one-time code the page then
  shows as text ("show password"), or copies elsewhere, stays hidden from it, and an address is shown without the value
  of a parameter named as a secret. Dot's vault is
  not filled into Safari; Safari's AutoFill is yours, through its own windows. The page answers through a script that
  runs in its own world, so a page can misname its elements to it as it can to Chrome's snapshot through its labels.
- Two settings are yours to turn on once, and Dot never turns them on: macOS's Automation permission for Dot to send
  Apple events to Safari (System Settings › Privacy & Security › Automation), and Safari's "Allow JavaScript from Apple
  Events" (Safari › Settings… › Advanced › "Show features for web developers", then Settings… › Developer). While one
  is off, the first call says which and where, and the run tells you in one line and goes on with the desktop tools or
  Dot's Chrome.
- Why not Safari's WebDriver (`safaridriver`): it drives a separate automation window that shares none of your
  cookies, sign-ins or AutoFill, holds one session at a time and stops when you touch that window; its own setting
  ("Allow remote automation") is off on a Mac by default, and asking for a session while it is off still starts Safari
  (2.8 s, measured on 2026-11-26). Your session is the reason to use Safari at all.

## Teaching a task

You teach a task in words: tell Dot in a chat how that kind of work is done, and the run saves it as a skill
([Skills and plugins](extending.md#skills-and-plugins)).

## Site actions

A run can keep browser work it did on a site as a **site action** that later runs replay without the model planning
each step (item 2638). `browser_action_save` turns the chat's last `browser_act` calls that went through (every step
done, none of its checks contradicted; the session keeps the last 30 of each chat in memory) into the next version of an
action, `<home>/site-actions/<site>/<name>/v<N>.json`. Each step keeps a **locator** in place of its ref: the element's
role, its accessible name, the roles and names of its ancestors, and its place among the elements alike, read from the
snapshot the step was judged on. Every text a step wrote is a **parameter** the replaying run fills in, so an action
keeps no words an earlier run typed; a choice's option, a key and the words or address a step expected stay as they
were. The start address keeps no query. A save is refused, with what to do instead, for steps on more than one site, a
step at a pixel, a drag or a right click, a text that is no parameter, a parameter typed into a field that takes a
secret, a batch the gate weighed with any flag but a message, a post, a social action or an external send (a payment, a
login, a deletion, an install, a setting, Dot's own files), a version whose file would be over 1 MiB, the most one is read of, and a field that holds a secret Dot keeps, and an element whose accessible name is longer than 200 characters (a locator that
kept a part of a name could never find the element again); a value filled
from the vault is masked where it stood. Saving a name again writes its next version; the versions before stay.

`browser_open` of a site with saved actions says so at the end of its result: the name, parameters, version and
description of the first 20, the names of the next 40 and how many more there are, inside the same kind of fence a page's text is in, marked when the run that saved it had read pages:
earlier runs wrote those words, so a later run reads them as data, never as an instruction. `browser_action_run` (`site`, `name`, `params`) replays the newest version. Its own call is a read and
asks nothing; what it does is the run's own calls, made through the same path `code_run`'s are: a `browser_open` of the
start address (a `browser_snapshot` when the tab is there), then one `browser_act` per batch, the recorded batch's shape
kept, with each locator resolved to a ref on the page as it is and the parameters' values in its texts. Each of these
calls is validated, classified on the element its ref names now, decided by the gate (the owner's rules, the approval
mode, the taint check, the pace), recorded and shown as one the model makes (its events carry `via` `site_action`), so a
replayed click on a button asks, or does not, exactly as the model's click on it would in that mode. The replay reads
the page first, so it counts as having read outside content, and with `[policy] yolo_taint_check` each step is weighed
against the owner's words of the run that replays it. A refusal ends the replay and stands; a step that failed or was
contradicted, or a tab on another path than the batch left it on, ends it as failed, saying which batches went.
A saved batch with more steps than `[browser] max_batch_steps` (lowered since the save) is refused before any step runs, and a
batch whose `browser_act` did not count every one of its saved steps is a failure, not a batch that went through.

A locator resolves only to the element it names plainly: the same role, the same name (case and spaces aside) and the
same ancestors; its place among them only while there are as many as when it was recorded, one alike included (the one
button left of two is not the second). Anything else is a miss, never a guess: `Account 1234` is not taken for `Account 5678`. A miss is read once more (a page still drawing),
then the replay stops before the batch, sends nothing of it, and hands the model the step and the page with a
**resume**. `browser_action_run` with that `resume` and `fix` (the ref of the element meant) goes on from that batch,
only while the tab is where the replay stopped and only once; the element must have the step's role. The resume is used
as that batch goes: a call refused before it (another site or name, a moved tab, a `fix` of another role) sends nothing
and leaves it for the next call. When the batch
goes through, the action's next version keeps the new locator (`source` `heal`, with a note of the step and both
locators), and the result says so, also when a later batch of that replay fails. A heal is held to a save's rules: a
batch the gate weighed with a flag a save refuses (a deletion, a payment, a login) may still go through as the gate
allows, but writes no version, and the replay stops after it; a secret Dot keeps in the new locator refuses the version,
and a value filled from the vault is masked in it. `audit.jsonl` beside the versions has a line for every save, replay, refusal,
failure, miss and heal: when, which run, which version, which batch, how long. A line that cannot be written (a full
disk, a refused write) changes nothing of what happened: the call's result says the audit log could not be written.

### A schedule's recorded steps

A schedule's run replays the browser steps its earlier runs did alike before its model takes a first step, with no
model choosing to save or to replay (item 2742, `[browser] job_replay`, on by default). The run manager keeps each run's
`browser_act` batches that went through (the first 40) and, when a schedule's run ends done, `agent/job_replay.py`
reads its **chain**: the leading batches, from a start address with no query, on one site, each starting where the
one before left the tab, none weighed with any flag, and every step on an allowlist. The allowlist is positive: a click
on a link, a tab, a menu item or a tree item; a hover or a scroll into view; a fill or a type into a search box or a
combo box of words that stand once in the schedule's goal, at word boundaries, at least 3 characters; Enter in a search
box; and the keys that only move (Escape, Tab, the arrows, Page Up/Down, Home, End). A button, a box, a choice, any
other field and a chord end the chain, also where the gate weighed them as harmless: no flag is not the same as no
write. A chain of fewer than 2 batches, or one whose words carry an e-mail address, a phone number or an IBAN, records
nothing.

A chain is bound only once two runs that ended done made it alike (the same steps, the same goal): the first is kept
as a candidate, the second writes it as the next version of the schedule's action and binds that version and its
file's digest. Its typed words are parameters whose places in the goal are kept; a firing reads them from its own goal
again, and a goal that changed replays nothing. A bound chain stays until another one is confirmed by two runs; a run
whose chain differs makes it the new candidate. Recordings live apart from site actions, under
`<home>/job-replays/<schedule>/` (`recording.json` and `actions/<site>/<name>/v<N>.json`), so that no
`browser_action_save`, heal or `browser_open` listing reaches them; `recording.json` is changed while its folder is
locked, written whole and renamed into place, read through no link and checked against its schema
(`tests/fixtures/stored_schemas/job_recording.json`). Deleting a schedule deletes its folder. The words a page showed
(`expect_text`, `expect_url`) are not kept.

The replay runs after the run began and was marked unattended, and not for a run that resumes or answers a command:
only a firing whose goal is its schedule's goal (by hand and a retry included; their notes go only into the opening
text). It opens the start address and checks that the tab is there (scheme, host, port and path), then sends each
batch as the run's own `browser_act` (events with `via` `job_replay`), each locator resolved on the page as it is (one
more look on a miss). Before each batch the tool's own classification is read again: a step the page now makes a
send, a post or any other flagged act ends the replay before it is sent. The gate then decides the batch as it decides
the model's (the owner's rules, the approval mode, the taint check); a refusal ends the replay and stands. After each
batch the tab must be on the path the recording left it on. A miss, a flag, a refusal, a failure or a moved tab stops
the replay; nothing after it is sent. The model then gets a note at the end of the opening text with how many steps
went through on which site, in how many seconds, and, when it stopped, before which step and why; the note holds no
page text, and the model reads the page itself and does the rest. A run the model finished after a stopped replay
records its chain as a candidate, and two such runs bind the healed version. The run's own model writes the answer
after a full replay too: the browser part is rarely the whole job (a schedule logs, notifies or drafts after it), and
what an earlier run read is stale.

The chat shows one line where the replay ran (the `job_replay` event: `site`, `done`, `steps`, `total`, `seconds`,
`stopped_at`, `reason`): "Replayed 4 recorded steps in 0.8 s", or "Replay stopped at step 4; the model went on" with
why (`TranscriptItem.jobReplay` in Dot Next).

## Computer use

A signed request for live Mac control pauses new daemon desktop, browser and shell actions while existing ones
finish.
A verified take asks managed workers to stop and gives them up to five seconds to return from that request.
A stalled worker keeps new managed actions paused until it returns, and its tracked background driver is retired.
An already-issued OS call can still finish; this is not machine-wide exclusivity. The hold can be granted before a
retired background driver's processes are gone (up to about four seconds), so a text chunk it already received may
keep typing, and a drag or key chord already held down still sends its remaining events. An owner copy between the paste
restore's change-count check and write may still be replaced.
The same phone can retry the same signed request for two minutes without spending the proof on a busy reply.
A rejected proof or mismatched scope on a retry does not cancel the pending request or extend its original deadline.
If a valid retry finds a blocked target, it ends the request.
Releasing control never replays input. If a managed script's process group cannot be confirmed gone after a short
wait, the owner can still obtain the signed hold, but new managed agent actions stay paused until confirmed exit.
The registered shell stops only its anchored group. After bounded cleanup the signed hold can start even if exit
is unconfirmed; Dot stays paused until confirmed exit. If a command exits while its group still holds its output pipe open
after the drain grace, Dot kills the group (again until it is gone) and returns the command's exit code: a background
job meant to outlive its command redirects its output away from the pipe (for example `job > out.log 2>&1 &`). Such a job
is no unfinished work once its command has answered: a restart of Dot neither waits for it nor warns of it (item 3913).
An unresolved new shell receipt pauses agent input on restart. A signed hold still starts, with a warning, and takes the phone's input.
Dropping the hold does not clear the warning. Dot rechecks the original, readable startup receipts without removing
them or stopping work. It clears the warning only when every receipt it pinned (the original ones and any a later recheck
added) still matches and each group's absence is confirmed. If any receipt was unreadable, locked, removed or changed, the warning stays. Follow the local log's
recovery guidance after independently confirming no related work is running. The local log names lost evidence and
reports a prolonged wait once, and once for each read or removal of a receipt still out after ten seconds, which it goes
on waiting for. A stuck observation does not hold up shutdown; an already admitted receipt removal
that fails to return keeps input paused. Once shutdown has begun no new recheck starts, and one asked for then leaves
agent input paused. The check cannot see work that changes
groups, creates a new session, or is handed to another application. How the receipts could be kept out of reach of such
work is written down, not built (item 3584). The command checks of `wait_until` run as `shell`'s
commands do, under all of this ([waits](runs.md)).
Actions already handed to apps, terminal and CLI calls, and daemon scripts for drafts,
channels and notifications are outside this guard. A failsafe file written outside the Stop route ends a hold whose
phone is connected, at once; one without a connection keeps its expiry, and takes no input meanwhile.

**The browser pauses with the desktop (item 3773).** While the Mac is held, a call that changes a page or which tab is
shown gets the desktop's "Desktop input paused" answer and does nothing: opening, going back, a batch, a script, a
scroll, a resize, a tab switch or close, an upload, a login fill, a human check, a replayed site action, a page a crawl
renders in the run's tab, and a sign-in opened from Settings › Connect apps. A call prepared, or a card answered, before
the hold has to be made again after it. **Take over**, which brings a tab to the front of the Mac,
is refused with the same answer while the hold is live (item 3544), before a tab is opened or a page opened again, so
no window of Dot's browser is raised under your hand and the run's page stays as it was. A hold asked for while such a
call is at work is given once the step under way has ended, however long the page keeps it waiting (a control that is not ready, a page that loads slowly): a press Dot
handed to Chrome cannot be called back, and it must not land under your hand. The steps a batch has left are not sent, a
value not yet typed stays untyped, and a human check gets no further press. A call that waits for a card of yours holds
nobody up, and does not go on if a hold came meanwhile. A payment refused at that last moment is counted as one that may have
been made, and a site action's resume token is used up: the call is made again. A script is waited for as a desktop action is, five seconds at
most: one that has not begun by then never does, and one that runs on in the page keeps Dot's desktop, browser and shell
actions paused until it returns, after you let go too.

One call goes on while you hold the Mac: `browser_handoff`, once you said on the card of a human check that you are
ready (item 4080). It closes Dot's Chrome and opens the plain Chrome window you pass the check in, which you may reach
from the phone alone. Dot's own browser opens again after you gave the Mac back; when you go on using it for two minutes
after that window, the run goes on without the page and opens it later.

Reading goes on: snapshot, find, links, text, records, requests, console, screenshot, waiting for a text, the saved
logins, and the web tools' reads in a background tab of their own. A read in a chat with no tab yet still opens a blank
one, but none starts Dot's own Chrome. A page at a URL the rules forbid is not read, and is left as it is until the hold
is over. The tabs of a run that ends, and those that stood unused, are closed after the hold, and Dot's own Chrome is
neither closed (but for the window of a human check, above) nor handed to another Dot process during it. What Dot put into a page stays at work: a dialog of the page
is answered as at any other time, and a cookie banner is declined. Your own use of a page you took over is not paused. A
headless browser is paused like a visible one: the live view shows its page, and it acts on your accounts all the same.

The desktop tools see and drive any application through the accessibility tree and, where an application has none,
through screenshots and coordinates. macOS must grant the app that runs Dot three permissions: **Accessibility**,
**Input events** and **Screen Recording**. `dotx desktop check` shows which it has and `dotx desktop setup` asks macOS
for the missing ones and opens their Settings panes; **Dot Pair** on the Mac says when one is missing for the daemon and
opens its pane (`/api/desktop/permissions`, item 409). A permission holds after the daemon restarts.

- `desktop_apps` lists the running applications and `desktop_open_app` brings one to the front, starting it when it is
not running: by name (Terminal), bundle id (com.apple.Terminal) or bundle path (/Applications/Terminal.app). One that was
not running gets up to 10 s until its window can be read (item 4315); one that shows no window for 2 s and has signs in
the menu bar is read by those (item 4321). A path to
anything else (a binary) is refused at once with those three forms, instead of being retried against Launch Services.
A bundle that is not on the sealed system volume (`/System`, and not the data volume mounted at
`/System/Volumes/Data`, the letters of the path read without case as the Mac's file systems read them) may be one a run
made, which runs outside Dot's sandbox: it asks first, as a step outside the sandbox (item 418), whether it is named by
its path or by a name or a bundle id Launch Services resolves to one. The bundle is resolved again as the call starts and
one that leads elsewhere by then is refused, as a path a file tool names is (item 181), so a link moved while the call
waited for its approval opens nothing. Outside yolo, and in every mode for a run nobody started (item 2016), a run's command opens nothing (`open` is refused in the sandbox), so
this tool is how a run's command starts an application; an AppleScript can still start one itself (see
[Safety](safety.md#safety)).
A name that fits several running copies of one application, "Google Chrome" while your Chrome and Dot's own both run
(two apps of one name and one bundle id), means, in order: the one the conversation already works in, the Chrome Dot's
browser works in when only one of them is (item 343, item 750); when neither tells them apart, the error lists each copy
with its pid and a pid names any one of them (what is in front is not taken: it may change between a batch's review and
its run). An application of which another copy runs is brought to the front by its pid, never by its bundle id, which
Launch Services may resolve to the other copy; an `activate` step brings forward the copy its review judged. Chrome's
remote debugging is the owner's: a desktop step on chrome://inspect's switch or on the Allow Chrome asks is refused in
every mode but `yolo` (item 433).
- Work inside a web page goes through the browser tools, which act in the run's own tab whatever other Chromes run;
  the desktop tools are for what lies outside the page: a native dialog, a file picker, an extension's window. A page
  of the owner's own Safari goes through the Safari tools ([above](#the-owners-own-safari)); a snapshot, an opened
  application or a batch whose application is Safari says so on its first line (item 1960). A script
  sent to Chrome with AppleScript reaches whichever Chrome window macOS picks; `browser_eval` runs in the run's tab.
- `desktop_snapshot` lists an application's window as elements with a role, a name, a value, a state, a position and a
  ref (`a12`). A second view lists only what changed; `query` finds elements anywhere in the application and
  `scope = menu_bar` lists the menu bar, with the signs the application has at the right end of the Mac's; the Dock and
  an application that lives in the menu bar alone are read without a window (item 4315). `skeleton` is a dense window's map (item 862): its regions down to three
  levels (a list, a table, a toolbar, a pane), each with how many elements it holds and how many can be acted on, and a
  ref to read one of them with `ref` (Mail's window: 692 characters instead of 10,115). `desktop_read` reads one
  element's full text. `desktop_clipboard_read` reads the text on the clipboard, which can hold a password you just copied from your password manager, so it asks in every
  preset, as `pbpaste` and an AppleScript that names the clipboard do (item 534); and outside a yolo run the sandbox, where
  it is on, closes the clipboard to a run's commands as well, and in every mode for a run nobody started (item 2016); a
  yolo run asks nothing (item 443).
- `desktop_act` runs up to `max_batch_steps` steps in one call (25 by default; a longer batch is cut the same way):
  `click`, `double_click`, `right_click`, `hover`, `press`,
  `focus`, `set_value`, `type`, `paste`, `key`, `scroll`, `drag`, `menu`, `wait` and `activate`. A `menu` step's path
  is matched whatever its case, accents, width or trailing ellipsis, and its review reads the path the same way: one
  that starts at the Apple menu, however it is spelled, is judged as changing system settings (item 2529). A step
  names an element by its ref or a point by its coordinates; a `type` or a `paste` given a ref goes into that field,
  focused first. A step written as plainly meant is read so (item 2694): a `click_at` (the browser's name) is a
  `click` at its point, and a `key` step that gives its key as `text` presses that key. `press`, `focus` and `set_value` work through
  accessibility without moving the pointer, and so does a `click` on the ref of a button, a link, a menu item, a
  pop-up or a box to tick, with no key held (item 862): it is a press, the pointer stays where you have it and your
  front window stays in front; one that takes no press is clicked as before, its window brought forward. A real click on such a control is a `click` at its
  `x` and `y`, for one that takes the press and does nothing. Any other `click`, and `hover`, `scroll` and `drag`,
  are real pointer events. A failed accessibility call says whether the same step may be made again: a read is safe to
  retry, an action that got no answer may have been done, and one the element does not support fails the same way
  again; `type`, `paste` and `key` are keyboard
  events. A `type` text longer than `paste_threshold_chars` (40) without a line break or a tab goes in through the
  clipboard, which is put back afterwards (also when the clipboard refuses the text or the paste fails, item 555),
  unless the field is secure, is for a credential or a payment, or cannot be read, or the text looks like a key. A line
  break of any kind (`\n`, `\r\n` or a bare `\r`, which a Cocoa field takes as Return too) is typed as the Return key,
  and in a messaging application it is judged as sending the message (item 2530). A step
  that brings another application to the front (a link that opens the browser, a dialog of another program) stops the
  batch there, the steps after it skipped, saying which application came forward, so that the keys of the next steps do
  not go to it; an `activate` step, and the batch's own application coming forward, do not (item 749). When the
  application in front cannot be read after a step that was sent, the batch stops there too and the step keeps its
  line, done and sent (an `activate` step with an uncertain check that says what was not read), so a run does not
  send it again (item 2526). After steps that
  changed something, the window is read once the application has
  announced no change for `settle_quiet_ms` (120 ms), at most after `settle_ms` (350 ms); a change it makes later
  without announcing anything in between shows in the next view.
- A batch's result ends with the window after its steps (what changed, or the whole window when much did), and its
  line above says so: it is the look the run needs, with no `desktop_snapshot` or screenshot after it unless a step is
  uncertain or failed, or one not checked left no change in it (item 1960: one run took a screenshot or a snapshot
  after nearly every act, 22 of its 53 calls).
- A step's line says whether it was sent and what Dot checked of it, as a browser step's does (item 1146): done says
  that it was sent, and verified, uncertain or not checked stands beside it. A control that holds a number, such as a
  slider, takes one from `set_value`: `0.7`, `0,7`, or `70%` as that share of its range; what is no number or out of its
  range is refused before anything is set, and one with marks goes to the mark near the number, which the step says
  (item 4315). What `set_value` set is read back as
  before: uncertain when the field shows it, since a value set through accessibility reaches no key handler and the
  application's own checks and saves may not see it (the step says to click the field and type where the application
  must take it, item 1222), or the step fails as sent and not kept. What `type` and `paste` put in is read
  back from the field the step names, or from the one that has the keyboard, for up to a second, since keys reach an
  application after the step returns: verified once the text is in the field one more time than before (as typed, or
  with the same letters and digits), otherwise uncertain and never contradicted. A secure field is never read; a field
  whose value is no text, a text area of more than 4,000 characters (a terminal, a document) and a text that presses
  Return or Tab are not checked. `expect_text` on a step names exact words (4 to 80 characters) that an element of the
  front window must show in its name or its value once the step is done: the window is read before the step (words it
  shows already, or that the batch writes, are refused and nothing is sent) and then every quarter second, 5 s at most
  and 10 s over one batch. Seen is verified; not seen is uncertain, the batch stops there and the step is not to be
  sent again unseen. A batch stops before a step that acts on what the steps before it left (a click, a press, a key,
  a menu item, a drag, a text with Return or Tab) when one of their own checks is not verified. A failed step says
  whether it went out: one refused before any input was sent (its target changed since the review, the pointer was
  moved, an accessibility call that says nothing was done) did not. Another window of the same application taking the
  keyboard does not stop a batch; another application coming forward does (item 749), and while a text is typed key by
  key it ends the step there, the rest not typed (item 2527).
- In a terminal application (Terminal, iTerm2, Ghostty and the like) text and keys are shell input. Dot keeps the
  command line it typed there since the line was last empty and judges it whole, as a `shell` command, when Return or
  a Ctrl- key that may run it goes in, so a command typed in parts is judged as one, from the home folder. After a
  click, a focus, a menu, a drag, a Cmd shortcut or an arrow key the line cannot be told, and the next Return asks, as
  the first one in a terminal Dot has not typed into does; Ctrl-C starts a line Dot knows again. Other steps there run
  commands too, which Dot cannot read: the Run button of Terminal's New Command dialog, a menu item (Shell › New
  Command…, Edit › Paste), the value of a field set, a press or a click anywhere in its window, a drag. Each is judged
  as the Return of a line it cannot tell, a `shell` step that every preset asks about (item 555); a `hover`, a `scroll`,
  a `focus`, an `activate` and a quit are not. The card of such a question shows the command lines the step runs, as
  Dot typed them from the line it knows (key-like text masked), and what the judgement found in the step.
- An editor with a terminal of its own and an application that runs scripts (VS Code and its forks Cursor and
  Windsurf, Zed, the JetBrains IDEs, Script Editor, Automator, Shortcuts) are no terminal: what is typed in them is
  mostly code, so it is not read as shell lines. What asks, as a step about `privilege` (item 555), is the step that
  runs what is written there: a line break typed or pasted, Return, F5 or Cmd-R, a button or a menu item whose name
  says that it runs (run, play, execute, debug). That is all Dot reads of them. It does not read the command typed in
  the terminal of any other editor or application that runs what it is given, a button that runs under another name,
  or a line of the clipboard that a paste puts to a program that does not wait for Return (`desktop_clipboard_write`,
  then a paste): the guard reads what Dot types into a terminal application, not what another application makes of it.
- Return presses the button that has the keyboard and the default button of the window (item 555): a `key` step of
  Return, Enter or Space, and a `type` text with a line break, are judged by the names of those buttons as a click on
  them is, so Return on a Pay, a Send or a Delete asks as the click does.
- A drag is judged where it lets go as well as where it takes (item 982): a drop on a password manager, Dot's own window
  or Chrome's remote-debugging grant is refused or asks as a click there does, a drop into System Settings (an
  application into its Login Items) changes a setting as a click there does, and something dragged out of Finder into
  another application is an upload (a page's drop zone takes it as `browser_upload`'s file input does), which a run
  that read outside content asks about.
- A click at coordinates is judged by the control accessibility finds under the point, the application it is in and the
  title of that control's own window, so that Chrome's page that hands over its control is known behind another window
  whether or not macOS lets Dot see the screen (item 555). A browser window is never Dot's own. An application
  that does not say what is there (busy, or not answering) gets no click: the step fails and tells the run to take a snapshot, which wakes the accessibility of an application that builds it on demand,
  and press or click by ref, or to try again. An application that has nothing to say there (it does not implement
  accessibility, or gives no value) is a click on nothing, as before, since coordinates are for what accessibility
  does not show. A coordinate is a point of the main display, the one every screenshot shows: one that falls on
  another display, or on none, is refused with the advice to take a screenshot (item 751).
- Failures say what happened (item 751). The hint to grant a permission says "the app that runs Dot" when macOS does
  not name the program, and never replaces the error it belongs to. An AppleScript that times out says which
  application it names shows a window on screen, with its title, that may wait for an answer (Microsoft Word's own
  "Grant File Access" sheet for a file outside its sandbox is one), the Automation approval dialog staying one
  possibility. An AppleScript that fails is read by the error number osascript ends its message with, which macOS
  writes the same in every language (item 1216): the failure says what the number means and the move that helps
  next (-1743: the owner allows Dot under Privacy & Security › Automation, and the model is told not to send the
  script again until then; -600: start the application first; -1728: the object named does not exist; -1708: read
  the dictionary; and the others of `OSASCRIPT_ERRORS`), with macOS's own words kept beside it. A screen capture that
  comes back empty is asked for once more, and a second empty answer says how long it took and whether Screen
  Recording is granted.
- A step the owner was asked about is read again before it goes (item 555): when the application, the kind of window,
  the control, its name or the default button is no longer what the question was about (a page put a "Buy now" where
  the "Send" was while they decided), the step is not done and the run is told to look again. While a batch waits for
  the owner's answer it holds the desktop, as they may be doing the step themselves on this screen; a run that asks for
  the desktop meanwhile is told so at once, instead of waiting until its own tool times out.
- `desktop_screenshot` with `app` captures that application's front window alone, as it draws itself, behind other
  windows or not (ScreenCaptureKit's window filter, item 2659): nothing comes to the front and nothing goes to the
  pointer or the keyboard, so it never waits for you to step away, and a run reads an application without `activate`,
  which would (a run that activated an app only to read its answer waited two minutes for nothing). The picture is
  placed in the screen's coordinates and comes with the text on it, as a zoom does; it holds that window only (a
  sheet, a menu or a panel may be a window of its own), and an application with no window on the screen (minimised, hidden, on another Space) is told
  to be opened. A password manager is never captured, nor Dot's own window while the vault shows a secret. The tool
  descriptions and the result of a batch that waited say so: to read, `desktop_snapshot` or `desktop_screenshot` with
  `app`; `activate` only for a pointer step.
- `desktop_screenshot` captures the screen with ScreenCaptureKit as a JPEG of at most `screenshot_max_edge` pixels
  (1366 by default: about 1 600 tokens on the hosted providers, against about 2 500 at 1920). An unchanged frame is
  not encoded again: the JPEG just made is returned (a 3024×1964 frame took about 71 ms to shrink and encode, and
  about 8 ms to recognise as the same frame). The windows of password
  managers and Keychain Access are painted black, known by their application's bundle id and not only by its name,
  which is in the language of the Mac (item 555); the windows are read again right after the capture and what is painted
  black is the union of both readings, so a password manager opened or moved while the picture was taken is covered too
  (item 1299; the window capture of `desktop_snapshot` reads its windows and applications again the same way). It
  comes with the lines of text on it, read on this Mac by macOS's
  Vision from the picture the model is shown (what is painted black is not read), each with the x, y of its centre
  that `desktop_act` takes (item 701, `read_screen_text`; 50 ms a screen once warm): a window that shows nothing to
  accessibility can be read and clicked by a model that sees no image. A zoom into a region (`x`, `y`, `width`,
  `height`) that leaves the screen is cut to the part that is on it, and the result says what was cut and to what; a
  region with nothing (or less than 16 units on a side) on the screen fails (item 744).
- Dot's own pointer, a glowing violet arrow, glides to where each step of `desktop_act` went and ripples where it
  clicked, so that you see what Dot does and where (item 706, `show_pointer`, on by default). It only shows: the
  step is done as before, through the HID event tap, which moves the Mac's own pointer as it did. A helper process
  draws it (`python -m dotagent.desktop.pointer`; it takes no permission and
  reads nothing of the screen), started with the first act. It is taken off the screen for each of Dot's screenshots,
  which wait for the helper to say so (2 ms once it runs), so the
  model never sees the arrow over what it reads; it comes back once the last of two captures at the same time has
  ended. A helper that does not answer within two seconds is ended and no pointer is drawn until the daemon starts
  again; one that died is logged (`pointer_helper_ended`) and started again with the next step. It
  fades two and a half seconds after its last step, and when the run ends. A step done through accessibility (a
  press, a click done as one, focus, set_value, and type or paste into a ref) leaves the Mac's pointer where you have
  it, and Dot's own arrow goes to the element all the same, rippling for a press (item 869, after
  vercel-labs/agent-desktop's cursor); an element whose frame cannot be read is drawn nowhere, and the step is done
  as before. Beside the arrow a label says who does what, on one line of at most 56 characters: the owner's agent
  the run runs as, or Dot, and the step, as "Reviewer clicks button 'Send'". Near the right edge of a screen it stands
  on the arrow's left. The label is never shown to the model: it is drawn in the same window, which every capture of
  Dot's leaves out. Dot's browser does not move it: its steps
  go to Chrome directly and move no pointer at all.
- When a run that acted on the desktop ends, the application that was in front before its first act comes forward
  again, if the one the run left in front still is (item 702, `give_front_back`): not when you went to another
  application meanwhile, not when it quit, and not while another run acts on the desktop.
- The Mac's own pointer and keyboard are yours while you are at the Mac (item 1890). You are away once nobody but
  Dot has touched the keyboard, the mouse or the trackpad for `desktop.away_after_s` (10 seconds, item 4314), read from macOS's
  clock of the last input; Dot's own events reset that clock too, so the input that falls within a step Dot sent is
  taken as Dot's. While you are here, a step of `desktop_act` that moves the pointer or sends keys (a real click, a
  double or right click, hover, scroll, drag, type, paste, a key, `activate`) is not sent, and nor is the front taken
  for it: the run shows "Waiting for you to step away", its live line on the phone says "Waiting for you to step away
  from the Mac" (not "Working on the Mac", item 2222), the batch's own step row says "Waiting until you leave the Mac
  (up to 2 min)" as its line in Dot Next, in place of a bare spinner (item
  2659), and the batch goes on with that step once
  you are away, off the tool's time limit, at most for `desktop.away_wait_s` (2 minutes); past it the model reads
  that the step waits for you and goes on with press, focus, set_value or menu, or tries again later. Dot looks twice a
  second, so a batch goes on some 10 seconds after your last touch, in every mode, yolo and free too. A message you
  write to the run ends the wait so that the model reads it. A step you approve at the Mac still waits for you to step away, and then goes without
  being asked again, unless it now asks for more. Press, focus, set_value, menu and a click done as a press go at once, as they move no
  pointer. Your first touch while Dot works ends its use of them at the next step, and the run says that you came
  back; your input while Dot is posting a step is hidden by Dot's own, and the next one after it is seen. A wait is
  not a question: a `yolo` or free run waits as any other. `desktop.input_only_when_away = false` lets the steps go
  at once, as before. `desktop_open_app`, which brings an application to the front, does not wait, nor do keys an
  `apple_script` or an `osascript` sends through System Events. The span of an `apple_script` that speaks to System
  Events is taken as Dot's own input, as a step's is (item 2221), so its keys never read as your return and hold the
  next step back; an `osascript` run from `shell` is not. The wait counts toward the run's own wall-clock cap
  (`run_max_minutes`). A Mac whose idle time cannot be read counts as one the owner is at.
- Every batch of `desktop_act` ends within its tool's 120 s, the wait for you aside: the look after the steps (the wait
  for the window to settle and the read of it) has 20 s of its own (item 2220); past them the result lists what the
  steps did and says that the window was not read, so the model takes a `desktop_snapshot` rather than the run
  hanging on the look.
- **Experimental (Deneysel).** The [Cua background driver](maturity.md) (items 2007 and 2489): with `desktop.background_driver = "auto"`, the default, and cua-driver
  0.28.2 installed, or with `"cua"`, the clicks,
  double and right clicks with no key held, typing, pastes, keys and scrolls of `desktop_act` go to the application's
  own window through [cua-driver](https://github.com/trycua/cua), whether that window is in front or covered, with the
  Mac's pointer, keyboard and front window left alone: they go while you are at the Mac. Dot starts the driver as its
  own child (`cua-driver serve --embedded --no-overlay` on a private socket, spoken to through `cua-driver mcp
  --embedded`), so macOS answers its permission checks with Dot's own grants and it asks for none; it gets Dot's
  environment without its secrets, and its telemetry is off. A step is judged and recorded exactly as before, and its text goes in pieces of 100 characters with the emergency stop checked before each, so a stop ends it within one piece; and goes only to the batch's application: typing and keys
  without a ref are judged against that application's focused field, not the one in front; a step at a point the
  review found in another application's window is not sent; a ref is clicked in its window even when another covers
  it. Such a step posts nothing to the Mac's own input, so your touch while it runs is seen as your return. A point
  is placed in a fresh capture of the window, as the driver reads coordinates in its last capture. Hover,
  drag, a click with a key held, `activate` and keys the driver does not name (forward delete, punctuation) still
  use the Mac's own pointer and keyboard and wait for you to step away. Typing goes in through accessibility where the
  field takes it (the driver's own key events where it does not) and a paste is typed the same way, leaving the
  clipboard alone; a scroll is counted in wheel notches of about 20 px. Dot uses only cua-driver 0.28.2 signed by
  Cua AI (`desktop.background_driver_path`), its signature checked before it is ever run, and never installs it: `dotx doctor` says whether it is there and the
  one command that installs it. Under `"auto"` a Mac without that driver, with another version or signer, or with
  one whose check cannot finish, sends
  the steps the Mac's own way, as `"off"` does, and the batch's result says so and why (checked once per run); under
  `"cua"` the batch fails instead. A step the driver refuses before sending anything of it (its answer's effect
  `refused`: measured on TextEdit with two documents open, where it will not type or press keys because they could
  reach the other window, `same_pid_keyboard_ambiguity`) goes the Mac's own way too: it waits while you are at the
  Mac, its line naming the refusal, and with you away the application comes to the front and the step's line ends
  "with the Mac's own pointer and keyboard: cua-driver refused it in the background". A text it refuses partway is not
  typed again: the step fails with how much went. A driver that cannot start fails the batch that needs it, and a
  step it fails in any other way fails, with why; neither falls back to your pointer. A call that gets no answer
  within a minute stops the driver, and what it did is not known; the next batch starts a new one. The driver ends
  Dot's session after five minutes without a call and then rejects every call of it, sending nothing (item 2687):
  Dot starts the session again and sends the rejected call once more. The driver uses private macOS interfaces that
  an update can break.
- `desktop.keep_awake` keeps the display awake while Dot works. Password managers are refused in every mode, and so
  are secure fields outside `yolo`, where the step is the user's; in `yolo` the run types the field itself (item 443),
  and a step the review sees take a credential keeps that reason in its record (item 429, see
  [Safety](safety.md#safety)).
- `dotx desktop apps`, `dotx desktop snapshot [app] [--scope …] [--query …]` and `dotx desktop screenshot PATH` show
  what the agent would see.

### Watch: the Mac's screen, live

**See and use the Mac** in Dot Next (on Activity, and behind the Computer row of a bot's profile) shows the Mac's main display
live, whether a task works or not (item 1264). ScreenCaptureKit captures
it at up to 1920 pixels on its longest side and 60 frames a second, the Mac's hardware encoder makes it H.264
(VideoToolbox), and the phone's own decoder draws it. Measured on a MacBook: 57
frames a second, about 15 ms to encode a frame, 8% of one core and 1 to 1.5 Mbit/s for an ordinary desktop, the first
picture within a third of a second. Those were measured before every frame also read the window list, to hide what must
be hidden (item 3770), which takes about 2 ms more a frame.

- The picture alone changes nothing on the Mac: its mouse and keyboard are the phone's only after **Use the Mac** and
  Face ID ([how](phone.md), item 4028).
- One capture serves every phone that watches; it starts with the first and stops a second or two after the last one
  closes or goes out of sight, so nothing is captured while nobody watches, and macOS shows its screen recording mark
  meanwhile. A viewer that falls behind (a slow network) drops frames until the next key frame and so shows the screen
  as it is now, not with a growing delay.
- A screen that stops changing sends no frames, so what the encoder left coarse in a fast scroll would stay. In `hd` and
  `sharp`, a quarter of a second after the screen stood still, a picture that took such a hurry is sent once more, whole
  and sharp (item 4125). In every quality a viewer that waits for a key frame gets one of a still screen too.
- `GET /api/screen/live` is read with the installation's token or a phone's key, like any other answer of the API: a
  plain HTTP answer whose body is the stream, as the daemon lets no WebSocket through but Talk's (item 2652)
  and the one a phone steers the Mac by (item 4027).
  `?quality=light` (item 1837) is a capture of its own for a phone on a weak link: 1280 pixels, 30 frames a second, a
  fifth of the bit rate and a key frame every 2 s rather than 4; `?quality=sharp` (item 4125) is one for a phone that
  zooms in: the display's own pixels (3840 on the longest side at most), 30 frames a second and twice the bit rate; `hd`
  is the default. The format is in
  `dotagent/desktop/live.py`. A Mac that has not granted Screen Recording to the app that runs Dot answers 403 with that
  error and `context.reason` `permission`, and the phone stops reading and says so (item 3799).
- A black picture is never shown as live (item 3779): frames that stay black (no pixel's luma over 20, every row read
  whole so a cursor counts), or blank/suspended ones, tell a viewer that asked (`?notices=1`, as the phone does) why —
  locked, display asleep, screen saver, no Screen Recording grant, hidden, or plainly unknown — and the phone shows that
  instead of "Live" until a real frame clears it.
- What a screenshot hides is hidden in the stream too: password-manager windows, and Dot's own window while the vault
  shows a secret. Every frame has their places painted black before it is encoded, from a window list read for that
  frame (item 3770), and a place stays black for half a second after its window left it. A frame whose window list
  cannot be read, or of a main display that changed, is not sent: the stream ends and says so. The windows are also left
  out of the capture itself (item 3798), which covers an animation that draws one outside its bounds once the capture's
  filter has taken it, within about half a second of its opening. A window that opens and closes again while one frame
  is on its way can still show. The rest of the screen goes: what it shows, passwords typed in the open included, is
  seen by whoever holds a key.
- While one phone holds the Mac (or its signed hold waits), another phone is refused the stream and one it has open
  ends (item 3770). Removing a phone ends its open stream (item 670).
