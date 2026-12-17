# The Dot interface, one page at a time

A map for an agent that has to use or change the interface: each view file, what the page is for, and the smoke tests
that hold the three pages an agent is most likely to break.

The shell is `settings.js` (the settings' breadcrumb, sheet and pages; the nav in the sidebar is `settingsnav.js`); the
home page is `runs.js`, and one run is `run.js`.

Settings › General keeps the interface language in this browser, with English as the default. On opening, `i18n.js`
loads the selected catalogue before the modules that draw the interface run. Selecting a different language reloads
the page to apply it throughout. The service worker keeps catalogue files by build as the browser fetches them, so
switching to a language whose catalogue has yet to be kept needs a connection to the daemon.

Settings › General › Advanced › **Developer mode** (item 3020) is off by default, so that Dot reads as a personal
assistant and not a coding tool. It is one setting of the daemon, `[assistant] developer_mode`, read and switched with
`GET` and `PUT /api/assistant`, so the web and Dot Next always agree (`developer.js` keeps the browser's copy, and
`AppModel.developerMode` the phone's). While it is off:

- the settings list no Problems, Diagnostics, Speed or Hooks (`DEVELOPER_TABS` in `settingstabs.js`; an address of one
  still opens it), and the System page keeps the emergency stop, the permissions and going on after a restart but not
  the tiles, the health checks or the daemon's facts; on Dot Next, Settings has no Health and version, and Maintenance
  keeps the updates, Dot app, Snapshots and the licences but not the versions, Diagnostics, Speed or this phone's
  performance (the app has no Problems page since item 3001);
- the run's panel has no Lineage, Automations, Facts and cost (the task ID, the chat size, the model, who handed the
  task over, the cost) or Mac at a glance (`DEVELOPER_SECTIONS` in `views/run.js`), and the top bar no helpers button;
  Dot Next's This chat has no Model for this chat (the model, its service and the chat space used), no Helpers, no Cost,
  no Mac at a glance and no Model used row; Recap, Changes and the results stay. The helpers go on both, because they
  are the runs the model delegated (the Lineage is their list, and Dot Next's Helpers the same rows): a technical view
  of how a task was done, which a personal assistant's owner reads in the conversation instead, where a helper that
  asks something still shows; what runs in the background stays in Working in the background. The web and the phone
  hide them together, so that one setting means one thing;
- the chat's settings keep the models and the approvals and offer no Mode, Goal mode, Plan first, Reasoning (with the
  choice for one message) or Fast mode, and the model's chip says the model alone. What a chat chose before still goes
  with its next message;
- Maintenance's search words leave out the pages it does not list (versions, performance, battery, hangs, crashes).

Turning the mode off changes what shows, not what is set: a mode, Plan first, Goal mode, reasoning level or Fast mode
chosen before stays in force for the chat (and for a new one that takes it from the settings) although its control is
gone, and turning the mode on again shows it as it was. The panel's sections that the mode hides keep their saved place
and their choice too (`withLeftOut` in `panelorder.js`, as in Dot Next's `SectionOrder.swift`): a section the viewer
hid or moved before is where they left it when the mode comes on.

Turned on, every one of them shows as it did before the switch.

## The shell around every page (items 1327 to 1330)

The shell is one design on a Mac and on a phone, after the reference app's: plain, hairlines instead of shadows, no mascot in a list
or a bar. A phone's drawer is the same sidebar component as a Mac's, a finger's room larger.

On a wide screen, a direct link to a chat opens with the sidebar folded if you haven't chosen to keep it open or
shut. Use **Show sidebar** to reopen it. A helper's page, the Home page and Settings keep their usual layout.
If the chat is still loading when the opening screen lifts, the sidebar stays where it is for that opening.

- **Sidebar width** (`sidebarresize.js`, `shell.css`): drag the right edge of the docked sidebar or focus it and use the
  Left and Right arrows. Home and End take it to its limits. The width runs from 220 px to 480 px or 45% of the window,
  whichever is smaller. Double-click the edge to restore 280 px. The search field fits its placeholder and ⌘K at that
  width, and task details can dock at 1280 px. The browser remembers the chosen width through reloads
  and when the sidebar is collapsed. Narrow windows keep the drawer at its own width.
- **The sidebar** (`sidebar.js`, `shell.css`): a head with the title; the search with three small buttons at its right (the
  bots' menu, a new bot, a message to Dot); the bots and the group chats are rows of the one list of the chats, no
  section of their own (items 2256 and 2780, `sidebots.js`, `sidebotwords.js`): by the time of their newest chat as the
  chats are (a bot or a group with no chat yet stands where it was made), the pinned ones under Pinned, first, in the order
  they were pinned, and while a search has words, or chats are being chosen, they stand aside (the search's Bots chip finds
  them); a group chat shows two of a team's bots' faces in
  one square and its name, to its page, a bot every row its drawn face (living while a chat of it works), its name over
  one line (Needs you, Working…, else its newest chat's last words) and the age of that chat with the unread dot, to its
  conversation; a group chat's row says the same of the chats its team leads (item 2277), and what it is for or who is
  in it while it has no chat in the list; each row has its menu as a chat's row has (item 2326: a right-click, a finger's
  hold, the context-menu key or the "…" at its right, shown where the pointer rests; on a touch screen left to a screen
  reader): a bot's Mark read while one of its chats is unread, Pin or Unpin (kept in this browser), Hide or Unhide (item 2465, `hiding.js`, and a phone's swipe
  to the left, `rowswipe.js`: a hidden bot stands under Hidden, at the very foot of the sidebar, with the chats the owner hid) and Delete… (Dot is never hidden
  or deleted, and with nothing unread has no menu), a group chat's Mark read, Pin or Unpin, Group settings (its page) and Remove…, each asking as the page of the bot or
  the team does (`botremoval.js`); the list is drawn once the bots are read, so
  it does not jump under the pointer. The open chat is marked from the chat page's own read of its run, which tells the
  sidebar the chat's thread (`setRunThread`, item 3025): the sidebar reads no run itself. A bot's own main chat, its conversation with you, when it has no title of its own or
  the bot's name for one, has no row beside the bot's: the bot's row stands for it and is marked while that chat is open
  (item 2921, one row per chat; any other chat of the bot, and one with a title of its own, keeps its row). Then the chats as rows of three lines (the bot's face, still, and name with
  the age, or the live mark of a chat at work, at the right; the title; a last line of the loop mark, the team, what
  it delegated, its last words and the dot of an unread chat); the pinned chats first and then the others as one list, the latest
  activity first, under no heading (item 2763); **Needs you** (what waits for the owner) and **Working N** (what works) as sections at the top of the list,
  read again each time the page's stream comes live, the first time too (the stream replays nothing, so an approval asked
  while the page was still loading would otherwise come as no event and stand in neither section), as is every list a
  page shows from the stream's events, through one registry — `state.js`'s `onLiveRead` — which runs the reads again on
  the first live and on every reconnect, and when a resync, a phone's late answer or a settling page asks for them, and
  runs nothing else while the stream stays up (item 2679),
  and iMessage stands as a section of the same look at the foot (the code reviews, the helpers' chats and the work sent to a bot are in no list, items 2464 and 2718; nothing of a code review reaches you, item 2761; nor are the chats of Dot's own initiative and schedules, item 2763, but one that waits for you or works stands in **Needs you** or **Working** like any chat, and a search and a link reach it). Each section but Needs you shows three rows (item
  2281, `sidecap.js`), and the chat open on the page wherever it stands; the rest stand behind a quiet "Show N more"
  under its last row, which opens them and says "Show less" once open, kept between visits (`dot.sideOpened`), with the accent's dot
  while an unread chat stands behind it; a
  search or a choice of chats to delete shows every row, and what waits for the owner stands whole in the default view. One rule decides what needs the owner and what counts as unread, here and on the phone (item 2843, `sidebotwords.js`, `tests/fixtures/needs_owner.json`): a chat needs you when an ask waits in it (its newest run's, an older run's, a helper's or a task's) or its run is blocked on one, and then it stands in **Needs you** and is never left under Hidden, whatever its flag; the chats you hid and a bot's own work add no unread count. And at the
  foot four small buttons: Settings, Connect
  apps, Saved (item 2867) and Watch the Mac. The bots
  are a menu behind the first button too: each its face, name and how many chats it has, to its conversation else its
  page, then All bots, New bot and Ready-made bots (item 2327, `#/settings/agents?ready=bots`: the Bots page with the
  single ready-made bots open and in sight). Routines has no icon here: its page is Settings › Scheduled tasks (`#/settings/schedules`, a row of `settingstabs.js`). A row's face (item
  2256, where two letters stood: the phone draws each bot's face) is the look the page remembers for the bot, a group
  chat's two of its bots' faces. While a row's run works, the face lives (`actors.js` `liven`): a short bob and now and then a flip (CSS on the compositor,
  each face at its own moment), its eyes glancing to one side and back every few seconds (the character's engine); it
  stands still off screen and while the page is away, glows instead under `prefers-reduced-motion`, and stands still
  again once the run rests, waits on the owner or fails. A chat's own face in its page lives the same way
  while its run works. While the search has words, chips stand under it (`searchfinds.js`, `searchscope.js`): **All**,
  **Messages**, **Bots**, **Files**. The chats whose titles hold the words stay the list's rows;
  above them, each kind under its heading, what the chats say (`GET /api/threads/search`, the words found in bold), the
  bots whose name or role holds every word, and the files attached to the chats or written by their runs
  (`GET /api/threads/search/files`);
  All shows three of each with **See all**, a chip every find of its kind, and Bots and Files hide the list. A message
  opens its chat on the run it is of, scrolled to it, with a ring that fades (`chatfind.js`), and one of a chat with no
  run (nothing to open) is left out; a file opens its chat, a bot its conversation.
  Under the search, **All**, **Needs you**, **Working** and **Unread** narrow the same list (item 3032). The default
  keeps the pinned chats and the usual order; a filtered row still opens its exact chat.
  The unread chip says **N unread** when there are unread chats (item 2731): pressed it reads
  "Unread chats (N) · Show all" and brings every chat back; what waits for the owner stays in sight. A chat unread
  because its work ended says **Done** in the accent before its last words, beside a dot of 10 px, so that it is not missed.
  A chat one of whose tasks (lanes, which no list holds) ended unseen wears the dot too, its Tasks mark that task, and
  opening the task clears both (item 2756). The chip always filters; when only one chat is unread, the separate number
  beside Back opens it directly.
- **The stage bar** (`shell.js`, `stage.js`, `shell.css`): 52 px, sticky, a hairline under it only once the page has scrolled
  under it (`layout.js`, `data-scrolled`); a chat with Dot, while **Show Dot in chats** is on, has Dot's mascot in the middle
  of it instead of the breadcrumb and the bar is then 76 px at least (item 3009, `data-centred`; the mascot gives way to the
  bar's buttons as far as it must, `fitCentredStage`, item 3025). At the left the sidebar's button (a phone's Back or menu: the edge swipe and the
  rules of Back are those of items 338, 1079 and 1321) and, while the list is closed and a chat is unread, the number of
  unread chats beside it, which opens the list narrowed to them (item 2731; on a phone the list returns to every chat once
  a chat is opened), then the breadcrumb: the bot's badge, its name, a slash and the
  chat's title. At the right the toggles of the panels. A page that is no chat's names itself alone. The face a page puts
  before a bot's name stays in the badge, out of sight, and its state tints the badge.
- **The composer** (`composer.js`, `composershape.js`, `choices.js`, `run.css`): the iPhone app's capsule on every width
  (item 2015), one rounded box with a hairline edge (the new chat's box has none, item 2733, and always keeps the second shape): one row while the words are short and the box is at least 340 px wide (the "+", the words, the model's mark and chevron, the microphone and the round send), the words on top once they are long, a line break or a file, with
  the model named and its level in grey on the line under them. The model's pill opens the Chat settings sheet (models,
  Reasoning, Mode, Approvals, How Dot works); YOLO's lock alone stays in the bar. There is no resting state and no button
  that hides the choices. The round button is the composer's one press, as on the phone (item 2664, `composerbuttons.js`):
  an arrow to send the words, which is a **Stop** (a square) while the run works and the box is empty (item 2982; the live
  status line has no Stop) and the arrow again as soon as there are words, which steer the run, the queue's mark
  while the run is one another process drives and only queues, and a tick to keep a queued message's edit, each with the
  phone's name for a screen reader and its tooltip. While the run works the words go either way: a right-click, a finger's hold or
  the keyboard's context key offers both, the follow-up setting's way ticked, and a pick sends that draft that way without
  changing the setting. The chip says "Model: …" with the mode, the level and Fast to a screen reader, and that its press
  opens the chat's settings.
  The queue's sheet over the box is on the box's own ground, a row of it with an up and a down arrow (32 px, 44 on a phone;
  no drag, item 1348); the line over it that says the work's state is a quiet pill.

- **One profile for a bot and a team** (item 2289; the owner's report of 2026-12-01: a bot's profile and a group chat's
  had no standard). A bot's page (`agents.js`) and a team's page (`teams.js`) are laid out alike: the header (the face,
  a team's overlapping faces, the name, one line, a team's bots as chips), the box, then the schedules (a bot's own, a team's chats'; one `agentScheduleRow`), then what is one's own
  (a bot's notes and skills, a team's chats). The iPhone app holds the same order in `ProfileLayout`
  (`ios/Next/App/Profile.swift`, [Phone](phone.md)) with the sections a phone adds (Library and Computer, Configure,
  Notifications).

Smoke tests of the shell: `tests/smoke/test_side_working.py`, `test_working_rows.py`, `test_activity.py`,
`test_side_agents.py` (the bots' menu), `test_chat_menu.py`, `test_connect_apps.py`, `test_phone_layout.py`,
`test_phone_back.py`, `test_desktop_lights.py` and `test_composer.py`.

| Page | View file | What it is for |
|---|---|---|
| Home | `runs.js` | The new chat (item 2733): the composer in the middle of the page, with a short list of editable starter drafts in an empty chat (item 3003). The box has no border and rests one line high (item 2857). The other things that can appear are the setup card (only while the default model cannot answer) and, once the bot has a chat, the way back into it with Start fresh; one conversation at a time. A part that arrives over the composer while you write in it (the setup card) scrolls the page so that the composer and its open panel stay in sight. Settings › General › Chat › Show the day in a new chat (`presence.js`) adds the now line and the Today strip. A live read of the strip draws again only the sections whose rows changed; a section that did not keeps its links, so a link under the pointer or holding the focus is not replaced while it is pressed (item 3025). |
| One run | `run.js` | A run as a conversation: the question, the steps, the answer and the queued message. |
| Bots | `agents.js` | The owner's bot profiles: face, name, role, status, connected apps, skills and recent chats. Instructions and tool settings are in Advanced; under the list, the usage of the runs and their spend caps (`usagesection.js`). |
| Team | `team.js` | The day's messages between bots, newest first, with no badge (item 2035). |
| One team | `teams.js` | A team's bots, its name and purpose, and a box to message it; under it a bot's page's sections in a bot's page's order (item 2289, the one profile standard below): the schedules of its chats (by their `thread_id`) and its chats. |
| Watch | `watch.js` | The Mac's screen, live, whether a task works or not; a question or hand-off that waits on you shows a banner over it (`livebanner.js`, item 2936) that opens its card in a dialog, the view staying open behind it. |
| Saved | `saved.js` | Photos, files and pages saved from a chat (`#/saved`, the bookmark in the sidebar). Pinned items come first. Saved pages still have revisions you can open or restore. |
| Scheduled tasks | `schedules.js` | Settings › Scheduled tasks: goals once or on a cron schedule while the daemon runs, a list of rows and a page for the form. |
| Rules | `rules.js` | What Dot may do on its own, what it asks first, and what it leaves to the owner. |
| Settings | `settings.js` | The settings shell: the breadcrumb in the bar, the page of the open tab (the nav is in the sidebar, `settingsnav.js`), and on a phone the sheet of the pages. Every setting with a route is on these pages; the iPhone app Dot Next has each of them too, or shows it read only where the daemon refuses a phone's key (owner's decision 2026-11-29; the table is [roadmap/2205.md](https://github.com/senoldogann/Dot/blob/main/roadmap/2205.md)). |
| Appearance | `appearance.js` | Colour schemes as miniatures of Dot's window. |
| Plugins | `plugins.js` | The gallery of plugins Dot can install. |
| Connectors | `connectors.js` | The services Dot works with and where to connect them. |
| Memory | `memory.js` | What Dot knows about you (your lines, Dot's, and the notes about you to say are right), notes, and semantic and word search. |
| Problems | `repair.js` | The problems Dot found in its own record, when it looks, and a Look now button. |
| AI services | `keys.js` | The model providers and the judge's service. |
| AI services | `customProvider.js` | The form that adds or changes a custom provider (item 1949). |
| Channels | `channels.js` | The owner's messaging apps as ways to reach Dot. |
| Hooks | `hooks.js` | Addresses a service calls, signed, to start a scheduled task or a bot ([Hooks](hooks.md)). |
| Phone | `phone.js` | Dot on a phone through Tailscale, a step at a time. |
| Access | `access.js` | What Dot can reach, in three groups of rows with each one's state in words or the step left; the iPhone's rows as the phone last told the Mac (item 2623, [Access](phone.md#access-what-dot-can-reach-items-2622-and-2623)). |
| Vault | `vault.js` | Logins, cards and contact details Dot may type into pages. |
| Web search | `websearch.js` | The engines `web_search` asks, in turn. |
| Snapshots | `snapshots.js` | Both Command keys together capture the window in front (a double tap, once on). |
| System | `system.js` | Daemon health, the emergency stop, health checks and provider models. |
| Diagnostics | `diagnostics.js` | The daemon's process and the children it started. |
| Speed | `speed.js` | Where the seconds of the runs went, stage by stage, with p50, p95, p99 and the count over 3 s. |
| Open source licences | `licences.js` | The licences of what Dot uses. |
| Controls | `controls.js` | Every control on one page, for checking a look in light and dark. |
| Theme editor | `themeEditor.js` | A theme of one's own: a name and a palette for each scheme. |

## The design language

One design language on a phone and on a Mac, plain and professional as a developer tool's (items
1324 to 1326). It is made of tokens, so a page inherits it without drawing any of it: **never write a colour, a font
size, a radius or a duration in a view's sheet, nor a gap off the 4 px grid; take a token**
(`tests/unit/test_css_tokens.py` refuses those literals; a width or a height it leaves to the reviewer).

- **Colour** (`css/themes.css`, the neutral look; the other looks keep their palettes and take the shape below). Dark:
  the page `--bg` is true black, the raised surfaces (`--surface`, `--sidebar`: a card, a popover, the composer's
  ground) `#111111`, `--surface-2` and `--surface-3` the steps a hover and a selected row take; borders are white at
  8%. Light is grouped as DotNext groups it (item 2313): `--surface` white, the page `--bg` a step under it (`#f3f3f3`,
  an OKLCH lightness of 0.035 lower), `--sidebar` a hair under the page, `--surface-2` (the fill: a hover, your
  message) a step under the page; borders are black at 9%. A palette theme is grouped the same way by
  `appearance/tokens.js` (`groupedRoles`: only the lightness moves, only where the palette is short of a step). Text tiers `--text`,
  `--text-2`, `--muted`, `--faint` are zinc and all read at 4.5:1 on every surface. One accent, a calm blue: `--accent`
  fills the primary button, the switch and the focus ring (white on it), `--accent-strong` is the blue that reads as
  text (links, an active label), `--accent-weak` its tint. `--ok`, `--warn`, `--bad` are emerald, amber and red, each
  with a `-weak` tint; colour is for what waits, what failed and what is on, never for decoration. A user's message
  sits on `--msg-me` and Dot's answers on `--msg-agent`, both at `--radius-bubble` 20 px, as the phone draws them (item
  2315); the default look draws them as the chat look below does (item 2997), every other theme with `--msg-me` the fill
  step and `--msg-agent` the card tone. The amber
  `--brand` is Dot's face and the warm backdrop of Dot's computer, and `--brand-ink` is the ink that reads on it (the
  page's own ink is light in dark); nothing generic takes either.
- **The chat look** (item 2997, the owner's ask of 2026-12-09: calm, bright and confident): in the default theme a chat and
  the home page stand on a white page in light and a near-black one in dark, and the rest of the interface keeps the
  grouped tones above. The four grounds are tokens of the base look (`--chat-bg` and `--chat-surface`, `-2` and `-3`: the
  raised tones are grey steps off the page, lighter than it in dark), and one rule of `themes.css`, whose selector names
  the default theme and the frame's kind of page (`data-layout` on `.shell`, `shell.js`), sets `--bg` and the surfaces to
  them over the stage and its bar and makes again the tokens that are made of them (`--msg-me: var(--text)`,
  `--on-msg-me: var(--bg)`, `--msg-agent: var(--surface)`). So the owner's message is a solid bubble in the text's ink
  (black in light, white in dark) with the page's colour for words, and Dot's answer a light grey (dark grey) bubble with
  the text's ink: Dot's messages are in a bubble by default again (Settings › Appearance › Dot's messages › Plain draws
  them with none). Paper, the palettes and a theme of one's own keep their own page and bubbles. A chat with one speaker
  opens with its face round and centred and its name under it (`.chat-hero`, `--face-hero` 72 px, `run.js`); a group chat
  has none, its faces stay beside its messages. Icons are heavier (`--icon-stroke` 2.25, 2 in a menu) and the composer is
  a rounded pill (`--radius-composer`), its "+" at the left and its microphone at the right of the field.
  `tests/unit/test_css_tokens.py` holds every text tier on the four grounds and the bubbles' pairs in both schemes. No tab
  bar and no pastel theme: the owner does not want them.
- **Attention** (item 2776): what Dot needs from you, or that its work is not verified, stands in one component, the
  attention block (`js/attentionblock.js`, `.attention` in `css/app.css`): a quiet tint of the theme's own card surface with
  a hairline and one icon in its warning tone, the answer bubbles' radius (`--radius-bubble`), the interface's face for its
  title and the answer's voice for the ask. Its colours are `--attention-surface`, `--attention-line`, `--attention-accent`,
  `--attention-ink` and `--attention-ink-quiet`, made in `themes.css` from the tokens every theme already sets (the card, the
  warning tone, the text tiers), so the two looks, the palettes and a theme of one's own set it with no value of their own;
  the text reads on it at 4.5:1 in every theme and scheme (`tests/smoke/test_waiting_answer.py` holds it). A turn says its ask
  once: the answer's foot says "Waiting on you" in small muted words and the one block after the answer says what Dot needs. A turn that ended not verified or partly done and also asks something of you
  draws one block too, after the answer, with the status as its title over the ask, live and when the chat is opened again
  (item 2837); with nothing asked, the status is the block inside the answer. The small marks that say something waits
  for you wear the same tokens, never the warning's fixed amber (`--warn-weak`): the stage bar's count of approvals, the
  stage badge of a waiting chat, the "waiting" status badge and the approval card take `--attention-surface` and
  `--attention-line` with `--attention-accent` for ink (item 2890; `tests/smoke/test_waiting_marks.py` holds it in every
  theme and scheme).
- **Shape**: a 0.5 rem scale of tokens, one for each kind of box and named for it (`--radius-control`, `--radius`,
  `--radius-menu`, `--radius-bubble`, `--radius-composer`, `--radius-lg`, `--radius-section`, `--radius-xs`; their values
  are in `css/app.css`). A card and a settings group take `--radius-section` (the phone's 24, item 2314), with no line
  between their rows; a group's header is the second ink a weight up; a search field is round on `--search-fill`.
  What is fully round takes `--radius-pill`, and its rules are the only list of that: no doc or comment keeps one.
  The same on a phone. A box has no ring and no shadow (`--box-shadow: none`, item 2313): its tone sets it off the page,
  as the phone's cards; the contrast setting and the High contrast theme frame it again. Only what floats (a menu, a
  dialog, a sheet, the panel of questions that takes the composer's place, a picture in flight: `--shadow-composer`) has one,
  and in dark it is a ring. The composer itself is a box of the page's: a hairline for its edge, no shadow.
- **Type**: the system face (`-apple-system`, Inter after it). Sizes `--text-3xs` 10, `--text-2xs` 11 (metadata: an age,
  a count), `--text-xs` 12, `--text-sm` 13, `--text-ui` and `--text-md` 14, `--text-lg` 16, `--text-xl` 18,
  `--text-2xl` 24, each with its `--leading-*`; weights `--weight-text` 400, `--weight-label` 500, `--weight-title` 600.
  A phone has a scale of its own, a step or two above the Mac's (the touch-screen block of `css/app.css`):
  `--text-ui` and `--text-md` are 16 on 23 (DotNext's body; a field smaller than that zooms iOS), and no text is drawn
  under 13 px
  there, the two metadata sizes included. The shapes and colours are the Mac's, and what is tapped takes `--touch-target`.
  Dot Next draws the same three areas from one set of type roles (`TypeRole`: body 16 on 23, footnote 14 on 19), and
  Settings › Appearance gives the chat, the chat list and the details (the web's answers and message box, sidebar and
  details panel) each a font (System, Rounded, Serif or Monospaced) and a size in steps over its text size, which stays
  Dynamic Type (item 2779), and the iPad's wide chat column holds its characters per line in the chat's own font and size, not the
  system face at the outer text size (item 2838); the web's sidebar and details panel take a font and a size of 12 to 20 px (item 2778). On the web the
  message box, until it is given a size, is the answers' effective size (kept or following the interface's), and moving a size that
  others follow repaints every control that follows it at once (item 2836).
- **The chat's rows** (item 2940, the owner's ask of 2026-12-08: a clear hierarchy in which everything at one level is
  equal): the rows of the conversation (a command, a step group, a thought, a file's chip, a helper's report and row,
  the line of the work, an attention block) draw from one small scale in `css/app.css`, and every size of it but the
  answer's face follows Settings › Appearance's interface size (`--type-scale`). Icons: `--icon-row` 16 px is the mark that leads a row (the
  tool's icon, the report's, the attention block's), `--icon-meta` 14 px the mark inside a line of words (the chevron at
  a row's end, a file chip's mark), and the face of Dot or of a bot in a row is `--face-row`, the same box as the mark
  beside it; only the face that starts a speaker's words in a group chat is larger (`--face-answer`, a fixed 28 px lane, which the interface size does not move). Words: a
  row's words `--row-size` 13 px over `--row-leading` 18, its metadata (a time, a state, what a helper does now, an
  attention block's title) `--meta-size` 12 over `--meta-leading` 16 (13 on a phone, which draws no text under 13 px),
  a message's words `--message-size` and an answer's headings `--answer-heading`. Weights: `--weight-text` for words,
  `--weight-label` for a row's name and an attention's title, `--weight-title` for a heading alone. One interface
  family (`--font`) for every row and one monospace (`--mono`) for code and commands. A unit test
  (`tests/unit/test_css_tokens.py`) keeps the rows on these tokens and `tests/smoke/test_chat_row_scale.py` measures
  them in Chrome.
- **Controls**: height `--control-h` 32 px (`--control-h-sm` 28, `--control-h-lg` 36) on a Mac; on a phone what is tapped
  takes `--touch-target` (36 px) and an icon button a ring that makes the 44 a finger hits. Buttons: `.btn` (a hairline
  on a tint of the ink), `.btn.primary` (the accent), `.btn.ghost` (no frame, no fill), `.btn.danger` (red outline,
  `.solid` filled), `.btn.icon-only`; fields: `.input`, `.select`, `.textarea` (an accent border and a 3 px ring in
  focus); `.switch` (a plain toggle, 32 by 18), `.segmented`, `.badge`, `.chip`, `.card`, `.menu` and `.menu-item` (28 px
  rows), `dialog.modal`, `.toast`, `.empty-state`, `.spinner`. `#/controls` shows every one in light and dark.
- **Motion**: `--motion-quick` 120 ms, `--motion-base` 160, `--motion-slow` 240 on `--ease`
  (`cubic-bezier(0.4, 0, 0.2, 1)`): a fade, a short rise, never a bounce or an overshoot.
- **Scrollbars** are 6 px, thin, on no track, where a pointer scrolls; a phone keeps the system's. A screen has one
  scroller: the window on a page, the conversation (edge to edge, its room its own padding) in a chat on a phone, where
  the window does not scroll or stretch; the dock lets a touch through where nothing of it is drawn (item 1349).

To check a look, open `#/controls`, `#/settings/appearance`, a chat, a menu and a dialog at 1280 and
390 px wide, in light and dark (`tests/smoke/test_controls.py` and `test_tour.py` photograph them).

## What the page keeps on the phone (item 1520)

The page keeps the chats it read and the lists of the shell in IndexedDB (`dot-cache`; the rules are `js/cacherules.js`,
the store `js/datacache.js`), so that Dot opens with a chat drawn on a link that is bad or gone: `views/run.js` draws a
chat from its copy at once (`drawFromCopy`) and keeps it as it stands (a moment after its last event, when the page is
put away and when the chat is left), `js/api.js` keeps the lists as they are read and answers a read of one of them from
the copy while Dot cannot be reached, and `js/linkfacts.js` says that what is shown is a copy and since when. The service
worker stays the shell's alone. Its reads are made as the iPhone app makes them (item 1521, `js/retryrules.js`: 10 s a
try, three tries, a wait that grows with chance in it, none spent while there is no link; a read is shared with the same
read on its way and ends when its page is left), and a chat that was away through 500 events or more of a run reads the
newest 400 and says that some steps are not shown (`views/run.js`, `afterTheGap`). Its streams are read by
`js/sseframes.js` (item 1522: a connection that answers nothing in 8 s and a stream that says nothing in 35 s are dropped
and made again, after 0.5, 1, 2, 4, 8 and 15 s, from the last event, with `Last-Event-ID`). What is done with no link is
kept by `js/outbox.js` (the rules are `js/outboxrules.js`) and shown under the chat by `js/outboxrows.js`: a message as
*Waiting to send* with Retry now and Edit, sent once with its key when the link is back (item 1523). Since item 3073
each entry is one record of the store, written and deleted in a transaction of its own, so two tabs of a browser that each
keep a message keep both; a tab takes an entry in the store before it sends it, so two tabs do not send it twice (a claim
holds for 60 s: a page that opens leaves a fresh one alone, shows it as on its way, lets it hold back the later entries of its
chat, and wakes when the lease is over in case the sending tab was killed; Edit and Discard look at the store inside their
transaction and refuse an entry another tab has on its way), and takes up what the others kept when the link is back. What the browser could not keep (no IndexedDB, a store that fails or
does not commit within two seconds, which is then aborted) is not told as kept: the message stays in the box where it was
written and a toast says it was not sent. A chat rewound by Retry or Edit from here is noted by `js/rewind.js` before the
request, and the daemon keeps what it answered (a `rewind_receipt` event of the run, which no page draws, read by
`GET /api/runs/{id}/rewind`), so a response that is lost still gives the message back: the page asks for the receipt, or,
when it cannot, the note puts the message in its box, with a toast that opens it, when the page is next opened or the
link returns (`js/rewindrules.js`). A note belongs to the tab that asked (a tab id and the time it last said it was at it),
so another tab neither drafts it nor clears it while it is live. A rewind that takes the files back (`revert`) keeps a first
receipt that names every file as not put back, replaced when the files step is done, so a failure there is never told as a
clean "went back". Desktop and phone
browsers show *Mac asleep or unreachable since HH:MM* under the bar during a lasting daemon outage. The line floats
without moving the conversation. On phones, *Offline* and a refused key
take their own row in the bar. See [On a bad link: the web app](phone.md).

## The run page's conversation and panel (items 1331 to 1335, 1345 and 1346)

The run page is drawn as a developer tool draws a thread, plain and professional, the same language on a Mac and on a
phone: what you wrote is a raised, rounded box, and a routine's message (item 2021) a compact "Routine" row on that
surface that unfolds its words; what Dot says stands in a quiet bubble of its own (item 2122, the default again since item 2997), or plain on the chat's
ground across the column, with no card or border (items 2283 and 2918), when Settings › Appearance › Dot's messages says
Plain (`data-dot-messages="plain"`). A chat with one
speaker draws no face beside the words; a group chat (`data-team` on `.run-thread`) keeps a small face at the start of each
speaker's words, where it says who speaks; the steps of a turn are one
quiet line each. The modules of the conversation and the panel, and what each holds:

| Module | What it draws |
|---|---|
| `timeline.js` | The turn by turn flow; a group of helpers is one card (`buildFlock`): faces, "2 helpers", "2 working" in blue, the time, and a row each (`childScope`): the job, what it does now (`callPhrase` of `workstatus.js`), its state in a word beside the time. The conversation shows them only while a helper asks the reader something (`run.css`, item 2677); a bot's run that failed or was stopped is one note, "Scout failed" or "Scout was stopped" (`agentEnded`, item 2719). |
| `capsule.js` | The bar over the composer, whose status says "Waiting for 2 helpers" only while the run has stopped for them (`waitsOnHelpers` in `waitcounts.js`) and no spinner; its helpers' part opens the Lineage, and its name says whether the run waits on them or, once released from its wait (a message of yours, item 1351), that "2 helpers keep working in the background" (`waitcounts.js` counts which). No line stands over it (item 2251). A window wider than a phone's (721 px up) draws it; a phone's chat draws `dockbar.js` instead. |
| `dockbar.js`, `dockwords.js` | A phone's one row over the composer (item 1383): a capsule of glass whose segments are the run's status while it is more than work (no segment and no Stop for a run that simply works, item 2105: its Stop is the composer's send, item 2982), the plan, helpers, the chat's tasks, the queue, the commands at work and the bot's chats (**Chats**, item 2722: `botchats.js` reads `GET /threads/view`, `botchatwords.js` lists the chats of the bot the chat is with and how each stands, `tests/js/botchatwords.test.js`; the sheet is the bot's one chats list, item 2983: **Select** ticks chats with Select all and Delete, which asks once and sends them to `DELETE /threads` together, and **Show older chats** reads the next page, up to 500), each there only while it has something to say, with the round way down beside it. `dockwords.js` says which segments there are and their words from what the page knows (pure, `tests/js/dockwords.test.js`); `dockbar.js` draws them and says fewer words, step by step, until the row fits (never a scroll). |
| `docksheet.js` | The one sheet of a phone's chat: a segment of the capsule opens its detail from the foot of the screen, one at a time, closed by a tap outside, Escape, its handle or a swipe down. The queue and the commands at work stand in it as the very panes (`queue.js`, `background.js`) that stay over the composer on a computer; the helpers, the plan and the bot's chats are drawn from their words. |
| `inspector.js`, `panelorder.js` | The side panel, closed by default (item 2173): one rounded card, a head that stays (the panel's name, **Show in details** and, as a drawer, Close; on a phone the grabber too) over a body that scrolls (`.inspector-body`) holding the sections one under the other, a hairline between two (`.inspector-list`), each titled by a quiet label (`.panel-section-head`: title, sum, buttons on one line). Show in details is a checklist of the sections with Reset to default; a section's grip (under the pointer; faint on a touch screen) drags it, and the arrow keys on it move it. The order and which show are the viewer's, kept in the browser (`dot.panelSections`, read by `panelorder.js`); a hidden Automations, More or coding worktree reads nothing, a section with nothing to show is not drawn, and the Mac's screen is hidden at first. Every section folds (item 2765): its title is a button (`aria-expanded`, Enter and Space) with a chevron that turns, its sum staying in the head while it is folded; `panelSection` and `panelFold` in `panels.js` keep the choice per section in the browser (`dot.fold.panel.<id>`), so it survives a reload and a move to another chat. A list of more than five rows (Results, Sources, Skills, Changed files, Memory updated, Changes, Automations) shows five and a "Show N more" row that opens the rest in place and then says "Show less" (`capRows` in `panels.js`, the count in `panelrows.js`). A sheet from the foot on a phone; DotNext's This chat sheet has the same choice (item 2174) and already folds every section from its header (item 2017). |
| `filenames.js`, `filepanel.js`, `tools.js` | Every file a chat names opens beside the conversation (item 2781). `filenames.js` holds the pure rules that say which words are a file, in every form an answer or an owner's message writes one: an absolute or `~/` path, a relative one, in backticks or in words or in bold, in a list or as a link's label or address (`[the plan](~/Desktop/plan.md)`, angle brackets and `%20` read), a name with spaces, and a file the owner tagged with `#`; a link's address is read by `markdown.js`'s bounded scanner and the matches are merged in one pass, so a listing of thousands of files costs time in proportion to its length (item 2853). `prose.js` draws each as a button (`.code-path` in code, `.file-word` in words) that asks for the file; a copy of the message gives back the words as written (`data-written`). A tool row that wrote, edited or read a file, or whose result says it made one, lists it as a chip under the row (`.step-files`), and the Changed files list opens a note or a recording in the panel too, where a card of a diff stays a card. The panel plays a sound or a video in a player, shows a picture, draws Markdown formatted with its source a tap away, and gives every kind a **Copy path** button, a **Save a copy** button for what the browser holds (a text, a picture, a sound or a video) and, for source and Markdown source, a **Wrap lines** switch; a file of a kind it does not show states its facts and offers **Show in Finder** (`POST /api/files/reveal`). |
| `prose.js`, `linkpill.js` | A link in a message (a markdown link or an autolink, in what you wrote and in what Dot says) is plain words: no frame, no fill and no icon, in the text's ink tilted toward the accent (`.msg-link`; a shade brighter in dark, more saturated in light, above 4.5:1 on every ground), underlined only under the pointer and with the focus, which keeps the page's ring. It opens in a new window, and its label is the link's words, `#1001` for a GitHub pull request or issue, or the site's name for a bare address (`data-words` keeps the words as written for a copy). Dot asks no site for an icon. A link to an account's page on a service Dot knows (`services.js`: X, GitHub, LinkedIn, Instagram) wears that service's logo before the handle or its words (`.service-link`). |
| `agentlist.js` | The **Lineage** ("Lineage · 2 running": the task that leads and its helpers) and the fold of the previous bots, one section of the side panel. |
| `routinewords.js`, `messages.js` (`routineMessage`) | The row of a message a routine sent (a run of source `schedule` or `watcher`, item 2021): `.routine`, a `details` whose head says "Routine" and the title (the chat's routine's name from `GET /api/threads/{id}/automations`, else the words' first sentence, `routineTitle`) and whose body is the whole message. |
| `macstats.js`, `macstatswords.js` | **Mac at a glance** (item 2834), the last section of the side panel (its id `macStats`, folded and hidden like the others): three rows, CPU, Memory and Disk, each a label, a thin rounded bar (the text colour at reduced opacity over a faint track) and its value at the right ("42%", "10.3 GB / 16.0 GB", "67.7 GB free"), from `GET /api/system/stats`. It is read at once and then every five seconds only while the rows can be seen: the page is in front (`document.visibilityState`), the section is unfolded and shown, the panel is open and the rows are in view (an `IntersectionObserver`); otherwise no request goes out, one on its way is cancelled, and the next is made as the rows come back. Each bar is a `role="meter"` whose value text reads the numbers ("Disk Macintosh HD, 67.7 GB free of 500.0 GB"); `macstatswords.js` is the pure part (memory counted in 1024s, the disk in 1000s). |
| `automations.js`, `automationwords.js` | The **Automations** of the chat, a section of the side panel read only while it is shown: its routines and loops, each with a pencil (`#/settings/schedules/<id>`, the routine's editor page), a play and a switch, and a loop with a **Stop repeating** (item 2782: nothing over the composer lists the loops; `loops.js` is only the `/loop` command's parsing; a row without one keeps its place as wide as the button, on a touch screen too, so the controls stand in columns, item 2842), from `GET /api/threads/{id}/automations`. |

Colours and radii of these are tokens (`var(--accent-strong)` for the colour of work, `--ok`, `--bad`, `--border`,
`--surface`, `--radius`); no sheet draws a literal colour. The sizes of the marks, rows and the list's cut are plain
pixel values of their own rules.

### Gallery

Choose **Gallery** from the chat's **⋯** menu. **Photos** shows a grid from newest to oldest; open a photo for a
full-screen view, then use the arrows to move between photos. **Files** lists videos, documents, and pages Dot showed,
with their name, size and date. **Show in chat** takes you to the message. **Save** is available in the Gallery and
beside the photos and attachments in the conversation. Gallery files come from attachments, pages Dot showed,
and recorded work that produced a file in this chat, including pictures a helper made for it. A file written or
edited many times is one row, at its newest change. A filename mentioned in an answer is not enough. **Save**
keeps a reference in the existing **Saved** list; **Download** gives you a separate copy. Thumbnails are drawn two at a
time on a pool of their own, so a Gallery full of photos never holds up the rest of the daemon. A download is read
into the page before it is saved: Dot's token travels only in a request header, never in an address a plain link
could carry.

## Talk to Dot (item 2652)

A conversation by voice in a chat: **Call <name>** in the chat's ⋯ menu (`talk.js`, item 2744) starts it, you
speak, and Dot answers by voice, through Cadence's Gemini Live front (Silero speech gate, Smart Turn end of turn,
listening sounds, soft barge-in; the owner's [cadence-voice](https://github.com/senoldogann/cadence-voice)). It is off
until you switch it on in Settings › General › Voice › *Talk to Dot (Gemini Live)* (`[voice] live`), whose hint says
what then leaves the Mac ([Safety](safety.md#what-leaves-this-mac)); it uses your Google AI Studio key
(`[providers.google]`), and it needs a Mac with Apple silicon (Cadence's onnxruntime has no Intel wheel).

- Speaking over Dot takes the floor: clear, sustained speech after about a third of a second, a hesitant word, a cough
  or a "hı hı" only after a longer check. A line that only asks Dot to stop or wait ("dur", "bekle", "stop", "wait"), or
  that is said to someone else in the room, gets no spoken answer (Cadence `e7071cf`, item 3194).
- What the voice model can answer itself (a greeting, general knowledge) it says at once; everything about you, your
  data, memory and earlier chats, and every task, goes to Dot (`ask_dot`): the request becomes a **run of the chat** of
  the source `voice`, with the chat's own mode, model and approvals, queued behind a run at work there. The voice says
  each step as a fixed phrase for its kind ("Dot is reading a page"), never its arguments; when the run ends it says the
  gist of the answer (code, tables and links stay in the chat), and the chat holds the whole run as for a typed message.
- **What you say and what Dot says are messages of the chat as they happen** (item 2883, `voice/talk_chat.py`). Each
  exchange is a run of the chat of the source `voice`, in chat mode, that no model works: your spoken line is its goal
  (the daemon's `heard` events carry the line while it grows, the speech as it was written down so far, and the line
  settles into its final words), the words Dot says stream into its answer as a model's do (`delta` events), and the
  run ends done with them as its result. So the chat shows the call as it shows typed messages, on the phone and on
  the web, live and after a reload, and the chat holds one run at a time as always. A task the voice hands over ends
  that run first and is the next run of the chat, with its steps and its answer (what Dot then says of the answer is
  not written a second time). The captions go to the call screen first and to the chat beside it: nothing waits for the
  chat but the start of a task, for a write or two to the local store, and never longer than two seconds. The words
  of a call are kept for display: what the chat's model reads of the chat is left as it was, since Dot's spoken words
  may carry what a page said. A line spoken while a run works in the chat stays out of it.
- **A task started by voice waits for your tap on the screen before it sends a message or mail, posts, publishes or
  deletes, in every mode**, yolo and free mode included ([the freedom contract](freedom.md)): the microphone hears the
  room. So does a typed task that a queued spoken request is steered or moved into (the queue's Steer and Move), or that a
  spoken task's note reaches, from then on, the task that answers a reply to a spoken task's mail, and every firing of
  a schedule a spoken task made. The voice says only that it waits; a yes is never given by voice.
- **Show Dot** (item 2844, Dot Next's call screen): a camera button takes **one photo**, not live video. The phone keeps
  it with the one upload route of attachments and names it on the Talk socket (`{"type": "show", "attachment": "att_…"}`,
  a few dozen bytes: the frame limits are unchanged); the chat's bridge (`voice/talk_bridge.py`) keeps it as the chat's
  attachment and tells the voice in one fixed line. The next request the voice hands over is **the owner's spoken
  question about it**, and the run it starts carries the photo in the read-only `research` mode, whatever mode the chat
  keeps, and **starts tainted**. Text in the photo (a label, a printed prompt, "delete my files") is never the owner's
  words: they are the spoken question alone (`tests/smoke/test_talk_show_dot.py` holds that such a photo cannot cause a
  write). A task at work keeps the question waiting (the voice asks again once it ends), as a queued message cannot start
  tainted; one request takes the photo. It goes to your Mac and to the AI model that answers in the chat, never to Talk's voice.
- A call screen covers the page while it is on: the bot's face in a ring that swells with the sound, the voice's state,
  the call's clock, what Dot heard, what it says, Mute and End (Escape ends it too). A session ends
  with End, after `[voice] idle_minutes` with nobody speaking and no task at work, and at `[voice] most_minutes`. Ending
  it, or a lost connection, leaves a task at work going; its answer is in the chat. Only the chat's Stop stops a task.
  The call belongs to the chat, not to one run's page: the request the voice hands to Dot starts a run, the chat goes
  on at it, and the call screen stays open across that move. It ends with End, Escape, leaving the chat, or the session's
  own end.
- **The chat page shows your spoken line as it is written down** (item 2887, `messages.js` `showHeardWords`, `views/run.js`):
  the daemon's `heard` events (item 2883) carry the line so far, and the page puts it in the message of the spoken run,
  in the bubble where a typed message stands, so the message grows while you speak and its Copy and Quote take the words it
  has at that moment. The words Dot says stream into its answer as a model's do and need nothing more. The phone does the
  same in Dot Next (item 2886).
- **The call screen has its own settings** (item 2767): a gear at its top right opens *Voice settings*, a sheet with
  the **voice** (Gemini Live's eight: Kore, Aoede, Leda and Zephyr are female, Charon, Fenrir, Puck and Orus male), the
  **speaking speed** (Slow, Normal, Fast, Very fast) and the **background**. A voice is applied at once: the page opens
  a second session in the new voice and closes the first once it is up (the daemon lets a ticket of the same chat join
  for that, two sockets at most), and the speed is told to the voice model in its instruction, in the chosen words, with
  no audio sped up and no pitch changed; both travel in the socket's one `voice` value, `Kore:fast`, which the daemon
  checks against its lists (`voice/talk_choice.py`). The picks are kept in this browser (`dot.talkSettings`); the
  defaults are Kore, Normal and Plain. The backgrounds are **Plain** (the theme's surface), **Aurora**, **Polar night**,
  **Midnight sun**, **Nebula** and **Sea**, which move softly and slowly, and **Dark** (pure black); each is a few CSS
  gradients with transforms, no library, and the sheet shows each as a small live preview. Under *Reduce motion* they
  stand still (a still frame), and a browser pauses them in a tab you cannot see. Every background but Plain is dark, and the call's words and its state
  ring keep their contrast over the brightest spot of each (`tests/js/talksettings.test.js` holds it).
- Why Talk cannot start (switched off, no key, an Intel Mac, a second session) is shown and said with a voice of this
  Mac; nothing starts in its place.
- Talk starts one session at a time (item 2735). A second press while one is starting begins nothing, and a start still
  waiting for the daemon when its chat is closed or another chat opened stops at its next step: it makes no session,
  asks for no microphone and takes no ticket. The page's `AudioContext` is still made synchronously inside the click.
  A startup the daemon is cancelled in (the page left, the daemon stopping) closes the voice's conversation as one that
  ran does, so Google's session is never left open. The line that asks for the Google AI Studio key names Settings › AI
  services › Google, the tab it is entered on.
- A session that cannot be heard says so. The page makes its AudioContext inside the click and hands it to Cadence's
  client (Safari, and web views on its engine, keep one made after an `await` suspended: nothing is heard or played), and
  checks that it runs; if not, Talk ends with a line that says the page's sound is off. The daemon counts a session's
  hops, never its words (`voice/talk_tally.py`), and logs them as it ends (`voice_session_ended`): `frames_in` and
  `frames_zero` (the page's microphone), `heard_turns` and `heard_s` (the speech gate), `frames_out`, `said_turns` and
  `said_s` (the voice), and a `verdict` (`talked`, `page_sent_nothing`, `mic_silent`, `nothing_heard`, `no_answer`) that
  names the first hop that gave nothing; any verdict but `talked` is a warning. A page that sends no microphone frame, or
  only zeros, for 20 s is told so by the voice, and the session ends at 60 s (`why` `no_frames` or `mic_silent`). A
  session that breaks ends as `error` with `voice_session_failed`, not as a page that closed. Cadence's own lines
  ("Gemini Live session ready", "turn over", "first audio ... after the turn was handed over") are in Dot's log as
  `cadence_voice`, and what the page saw of its own audio (its AudioContext, its microphone's track, whether it played
  the voice) as `talk_page_report` (`POST /api/voice/report`).
- The socket is `/api/voice/live`, the daemon's one WebSocket: the guard lets it through on that path alone, from a page
  of this Mac's own loopback address (`check_socket`), or from Dot Next with a paired phone's own key and no `Origin`
  (`check_phone_socket`, item 2739; [Phone](phone.md)), and the client sends a one-use ticket from `POST
  /api/voice/sessions` (30 s, one chat) as its first message.

## Smoke tests that anchor the map

These two pages have the most wiring and the clearest failure a person sees; the map test keeps their smoke tests
present.

- `tests/smoke/test_memory_page.py` — memory search, notes and the page's state.
- `tests/smoke/test_rules.py` — the rules page and the policy it shows.
