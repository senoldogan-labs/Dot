# What only the web interface still does

Dot has no desktop app and no web interface from 2026-12-22 on (the owner's decision): the iPhone app drives
everything, and the Mac keeps Dot Pair, the launcher, the daemon and `dotx`. This page is what must be built
elsewhere, or dropped, before `src/dotagent/server/static` is deleted. It was read from the code at `3f282b590`;
nothing was run on a phone or a Mac. How often is an estimate, not a measurement.

Short paths: `W/` = `src/dotagent/server/static/js/`, `S/` = `src/dotagent/server/`, `N/` = `ios/Next/`,
`E/` = `ios/DotEngine/Sources/DotEngine/Wire/`, `P/` = `pair/Sources/DotPair/`.
Sizes: small is a row or a button on a route that exists, medium is a new screen, large is several screens or an engine.

## To build or move, most important first

1. **Connect an app that needs a key, its own client, a command or a local server.** Dot Pair, large.
   - Web: `W/views/connectors.js:443`, `W/catalogue.js:373`. Phone: "Finish on your Mac"
     (`N/Settings/ConnectAppsSheet.swift:1073`); the engine refuses it on purpose (`S/routes_mcp.py:352`, `:391`).
   - `dotx mcp` only lists. Without this, `config.toml` by hand. At setup, then a few times a month.
   - Choosing which tools of a server Dot gets is web only too (`W/catalogue.js:453`): the phone can, small.
2. **Sign in a mail account, and let it save drafts.** Dot Pair, medium.
   - Web: `W/accounts.js:70`, `:47`. Phone: disconnect only (`E/DaemonAPI+Connect.swift:177`,
     `N/Settings/AccessPage.swift:268`). Engine: this Mac only (`S/routes_accounts.py:65`, `:76`).
   - No `dotx`. Once per account, and again when a sign-in runs out. 1Password's sign-in goes in the same screen
     (`W/catalogue.js:318`, `S/routes_vault.py:114`; the phone only disconnects).
3. **Save or dismiss the notes held back from scheduled tasks, watchers and helpers.** Phone, small.
   - Web: `W/memorylife.js:296`, `S/routes_data.py:569`. Phone: no caller. No `dotx`.
   - Without it they pile up unseen. Weekly for an owner with schedules.
4. **Switch off or delete a saved rule.** Phone, small. Changing the order: drop.
   - Web: `W/views/rules.js:465`, `:494` (order `:477`). Phone: reads rules and adds ask rules
     (`N/Settings/SavedRules.swift:51`). A rule that allows too much could not be taken back. A few times a month.
5. **Choose the default model.** Phone, small. `dotx setup` does it too.
   - Web: `W/choices.js:452`, `S/routes_system.py:884`. Phone: the call exists with no caller
     (`E/DaemonAPI+Settings.swift:48`). When a new model is out.
6. **Set the times of the morning brief and the evening check-in.** Phone, small.
   - Web: `W/briefcard.js:206`, `W/checkincard.js:84`. Phone: on and off only, and it says to change times on the Mac
     (`N/Activity/ActivityHome.swift:258`). Once or twice; the feature is experimental.
7. **Stop everything from the phone.** Phone, small. The phone left it out on purpose (2026-11-25); with no web
   interface it comes, and asks once.
   - Web: `W/views/system.js:746`, `W/failsafe.js:21`. Phone: release only (`N/Settings/SettingsRoot.swift:180`,
     decided 2026-11-25). The engine would allow it (`S/phone_routes.py:335`); Dot Pair has it
     (`P/PairPanel.swift:107`).
   - There is no `dotx stop`. Rare and urgent: without the web button the owner must reach the Mac.
8. **Set up, switch or remove the iMessage channel, with its two macOS grants.** Dot Pair, medium.
   - Web: `W/views/channels.js:115`, `:205`, `:211`, `S/routes_channels.py:100`. Phone: read only
     (`N/Settings/ChannelsPage.swift:47`). Dot Pair asks for Accessibility and Screen Recording only
     (`src/dotagent/desktop/perms.py:128`), so Full Disk Access and Automation have no button. Once.
9. **Switch Talk to Dot on.** Dot Pair, small.
   - Web: `W/views/system.js:376`, `S/routes_talk.py:194`. Phone: tells the owner to use the Mac
     (`N/Data/TalkSession.swift:587`). Once.
10. **Restart a task the model refused on another model.** Phone, small.
    - Web: `W/restartline.js:47`, `S/routes_runs.py:1014`. Phone: none; send the words again by hand. Rare.
11. **Read a saved password, import passwords from a CSV file.** Dot Pair, medium.
    - Web: `W/vaultforms.js:214`, `W/views/vault.js:361`. Phone: says to open the Vault on the Mac
      (`N/Settings/VaultPages.swift:119`). A few times a month. Bulk delete and card photo: drop.
12. **Edit a bot's "never does" list.** Phone, small.
    - Web: `W/views/agents.js:782`. Phone: keeps the field and shows no editor
      (`ios/DotEngine/Sources/DotEngine/Contract/BotModels.swift:208`). Rare.
13. **See every handoff between bots.** Phone, small.
    - Web: `W/views/team.js:74`. Phone: the call exists, no screen (`E/DaemonAPI+Teams.swift:347`). Now and then.
14. **Delete or share a learned skill.** Phone, small, while skills stay.
    - Web: `W/skillrow.js:20`, `:27`. Phone: none. `dotx skills` restores, pins, rests and wakes, but neither deletes
      nor shares. Rare.

## Directions that will point nowhere

The phone and the engine send the owner to pages of the web interface: `N/Activity/ActivityHome.swift:70`,
`N/Settings/SettingsRoot.swift:166`, `N/Settings/AccessPage.swift:268`, `N/App/BotsModel.swift:333`,
`S/routes_talk.py:89` and the place `S/guard.py:158` names. Each build above should reword its own; then one sweep
of both languages, medium. The phone's "Passkeys for payments" (`N/Settings/PhoneHandover.swift:163`) lists the web's
passkeys only and goes with them.

## Drop, or `dotx` or `config.toml` is enough

- **Snapshots** (both Command keys): a capture lands only in a composer of this Mac's pages (`docs/daemon.md`,
  "Only the pages of this Mac take captures"; `W/snapshots.js:35`). Drop it with its phone settings.
- **Teach Dot a task** (`W/teach.js:124`, the routes of `S/routes_teach.py`): no phone screen. Drop; building is large.
- **Work the browser still holds**: queued sends and drafts live only in it (`W/outbox.js`, `W/composer.js:49`). No
  import. Say in the release note: open the web once, let it send, copy the drafts.
- **`config.toml` or `dotx`**: custom AI services (`S/routes_providers.py:263`); sandbox off (`W/views/rules.js:337`);
  Chrome password import (`W/views/system.js:1430`, `dotx browser import-chrome`); forget proposals, trash, unmerge
  (`dotx memory proposals`, `keep`, `purge`, `unmerge`).
- **Drop**: command schedule editing (read only on the phone, `N/Settings/SchedulesPages.swift:683`) and a free-text
  time zone (the phone offers a short list); watcher "try" (`W/watcherspanel.js:414`); dismissed-tell counts
  (`W/tellspanel.js:38`); the combined standing orders and week ahead (`W/standingorders.js:134`, `W/agenda.js:111`);
  a run's earlier context and coding worktree (`W/views/run.js:464`, `:554`); web push (`W/attention.js:111`);
  Mac microphone dictation (`W/macvoice.js`); own themes (`W/appearance/own.js:263`); web payment passkeys
  (`W/views/phone.js:186`); the iPhone link card (`W/views/phone.js:726`); Dot's own face (`W/views/system.js:1803`);
  importing an agent file (`W/views/agents.js:517`); "look now" for plugins (`W/views/plugins.js:180`); file and web
  page previews (`W/filepanel.js:467`, `:828`); the control gallery `#/controls`.

## Already covered

- Pairing code, paired phones, Tailscale, engine restart, two grants, Stop all: Dot Pair (`P/EngineClient.swift:108`).
- Problems, health and version, speed, licences, usage, backups: the phone's Settings.
- Chats and tasks: queue and steering, rewind, branch, resume, reactions, approvals, secret cards, drafts, files.
- Watching and taking over Dot's screen: the phone.
- Bots and groups: create and edit (except "never does"), pause, export, templates, work orders, reviews.
- Schedules and watchers: every field except command schedules and a free-text time zone; offers, firings, brief switch.
- Memory: notes, owner lines, pin, vouch, restore from trash, embeddings, suggested notes.
- Plugins (install, revert, remove, server approval), browser settings, web search, AI keys, Ollama pull, saved work.
- Theme generation, plugin logos, the share extension, shown pages and the sign-in callback need no web page file.

## Code and build that read the web's files

Move or change these first: skill icon names (`src/dotagent/skills/icons.py:11`), the bundled licence notices
(`S/licences.py:16`), the page mount (`S/app.py:324`), the wheel check (`.github/workflows/gate.yml:334`,
`release.yml:67`), and the web build (`scripts/build-web.mjs`, `tsconfig.json`, `biome.json`).

## Routes that lose their last caller

Paths are under `/api`, files are `S/routes_<name>.py`. First those the builds above give a new caller, so keep them:
`accounts/{provider}/start` and `.../drafts`, `models/main`, `rules/{id}` (`PATCH`, `DELETE`), `memories/waiting`
(three), `channels/imessage/*`, `PUT voice/talk`, `runs/{id}/restart`, `vault/connect`, `vault/token`,
`vault/items/import` and `.../reveal`, `mcp/servers/{name}/offered` and `.../allow`, `skills/learned/{name}`
(`PUT`, `DELETE`, `wake`). The rest go with the web interface:

- `agents`: `agents/import`, `PUT agents/{id}/look`. `agenda`, `proactive`: `standing-orders`, `.../agenda`,
  `watchers/{id}/try`. `tells`: `tells`, `tells/dismissed`. `themes`: all three.
- `browser`: `GET` and `POST browser/chrome-import`. `providers`: the five `providers/custom` routes.
- `data`: `rules/{id}/move`, `memories/proposals` (and `forget`, `keep`), `DELETE memories/trash/{id}`,
  `memories/{id}/unmerge`, `GET memories/{id}`, `threads/{id}/automations`, `GET schedules/{id}`.
- `files`: `files/web-page`, `files/look`, `attachments/{id}/look`. `gallery`: `plugin-scout/look`.
- `iphone`: `iphone`. `payments`: `POST` and `DELETE payments/passkeys`. `phone`: `phone/qr/{code}`.
- `runs`: `runs/{id}/coding-work`, `.../skill`, `.../events`, `.../chat-context`, `.../takeover`, `GET approvals`,
  `GET stream`.
- `queue`: `GET threads/{id}/queue`. `reactions`: `GET threads/{id}/reactions`. `threads`: `threads/{id}/helpers`.
- `system`: `push/key`, `push/subscriptions`. `snapshots`: `snapshots/claim`. `voice`: `voice/allow` and the
  `/voice/static` mount. `vaultitems`: `vault/items/remove`, `vault/shown`, `vault/card-photo`. `teach`: all eight.
- No caller even today: `prompt` (three), `completion`, `capabilities`, `updates/check`, `branched-from`, and of
  `system` the learned skills' list, `versions`, `restore`, `pin`, `rest`, `left-out`, `skills/elsewhere/import`.
  `activity/count` serves only the desktop's menu bar. `desktop_hold`'s six wait for their phone screen: keep them.
- Still called, so keep: `runs/{id}/stuck` (the watchdog), `runs/{id}/stream` (`dotx`), `failsafe` (Dot Pair).

## Tests

- `tests/js`: 126 test files, all web. A few compare the web with the phone; they go with the web.
- `tests/smoke`, marked `browser`: 1117 test functions in 301 files. 718 in 253 files open the web interface;
  681 of them go with it, 37 only drive the daemon through it (below). 399 never open it and stay (5 are desktop's).
- 42 of those files also hold 377 tests with no browser mark: keep them; move them out before a file is deleted.

Rewrite against the API (page tests that guard daemon behaviour; this pick is a judgement, check each before deleting):

| File (`tests/smoke/test_…`) | Tests | Daemon behaviour it guards |
| --- | --- | --- |
| `answer_once.py` | 7 | A task that answers in plain text finishes once, with the answer kept once |
| `memory_life_page.py` | 6 | Forget proposals, trash, restore, delete for good, unmerge |
| `agents.py` | 5 | An agent made through the API is worn by its run: prompt and tools |
| `takeover.py`, `takeover_input.py` | 5 | A held run waits; screen input reaches Dot's Chrome (the phone uses this) |
| `chat_choices.py` | 3 | The default model applies and is kept; a chat keeps its choices |
| `rule_handoff.py` | 3 | A "hand it to me" rule stops the step and the run goes on after it |
| `stopped_delegation.py` | 2 | Stopping a run stops the runs it delegated |
| `drafts.py` | 2 | Nothing is sent before Send; a second press sends nothing |
| `rewind.py` | 1 | Edit from here drops later turns and puts the files back |
| `embedding_failure.py` | 1 | A failed embedding does not fail a run |
| `recalled_line.py` | 1 | Recall is reported only for notes not recalled before |
| `team.py` | 1 | A message to an agent gets its reply |

Unit tests that read the web's files (39):
- Web only, delete: `css_tokens`, `touch_hover`, `manifest`, `static_ui`, `ui_map`, `web_wheel`, `voice_wav`,
  `tool_labels`, `actors`, `outbox_contract`.
- Cut the web half: `goal_check_causes`, `goal_check_mark` (a goal check's end and cause are stored), `compression`
  (the API is gzipped), `pages` (shown pages' headers), `callback_page` (sign-in result), `shell_release` (release
  names the shell guard reads), `rule_words` (the drafter's patterns), `runs_link_contract` (run links the phone
  reads), `skills`, `plugins_directory`, `theme_folder` (gone if own themes are), `maturity_experimental`,
  `helper_limits`, `mark`, `chart_palette_parity`, `dot_icon_colour`, `provider_marks`, `post_card_parity`.
- A web path as sample data, change the path: `browser_affected`, `test_impact`, `ui_ci`, `python_ci`, `merge_pr`,
  `ios_pr_build`, `phone_route_access`, `supervised_and_own_files`.
- Keep: `daemon_without_web`. With the desktop folder: `desktop_microphone`, `desktop_screenshots`.
