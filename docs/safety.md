# Safety and privacy

## What leaves this Mac

Dot sends nothing to the people who make it: there is no telemetry and no crash report. The API key you give
`dotx setup` goes into Dot's `.env` (mode 0600) and to the provider you chose, which is asked for its list of models,
and nowhere else. What leaves the Mac is what a run needs, sent where the configuration points:

- **To the models: the run's conversation.** Each call sends the goal, the messages, what the tools returned (the text
  of the files and pages the run read, what commands printed, never the value of a secret field of a page outside
  `yolo`, see Secrets below) and the screenshots the run takes or is given. By default
  the main model (`main`) is a cloud model of Ollama: the Ollama server on this Mac passes each
  call on to Ollama's servers once it is signed in. Dot's own work on what its runs did goes to the main model too: the
  skill written from a run at your word, and the shortening of a long run's conversation. OpenAI,
  OpenCode Go, Anthropic, OpenRouter, Google (a key from AI Studio) and a Google Antigravity account get it only when a
  model you choose for a task, the main model, a helper or a standby model names one of their models; OpenRouter passes each call on to the lab whose model it
  is, and Google's free tier may use what it is sent to improve its products. OpenCode Zen's free models (`opencode:`) get
  the whole
  conversation of a run that runs on one, through OpenCode's own agent, and the providers of some of them may use what
  they get to improve their models (see [Models and providers](models.md#models-and-providers)).
- **To Anthropic, through your Claude plan: the whole conversation of a run on `claude_code:` (item 1013), and each
  question of Dot's own work when `main` is one (items 1017 and 1032: an action to
  approve with its arguments, a run's goal and its end for the goal check, a run's progress, the skill written from a
  run, the digest of a run, with the
  secrets Dot holds masked, as for any other model; nothing of it is kept by the program).** Such a run
  goes to the `claude` program you installed and signed in to ([Models and providers](models.md#models-and-providers)),
  which sends Anthropic the goal, what the chat said before on other models, your messages while it works, Dot's
  instructions for the run (your name, an agent's instructions), the descriptions of Dot's tools it is given and what
  each call returned, pictures included. The program's own traffic besides (its updater, telemetry and error reports) is
  switched off (`DISABLE_AUTOUPDATER`, `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC`), but for one start: the request for
  the plan's models (item 1367, at most once in six hours, no prompt and no model called), whose full list comes over
  the program's telemetry, goes with its telemetry on and its error reports, updater and `/bug` off
  (`DISABLE_ERROR_REPORTING`, `DISABLE_AUTOUPDATER`, `DISABLE_BUG_COMMAND`). Claude Code keeps each session's
  transcript under `~/.claude/projects/` (it needs it to resume the chat's session at its next message): what the tools
  returned is written there in plain text, outside Dot's store, Dot's undo and Dot's rewind, until you delete it or
  Claude Code's own clean-up does (`cleanupPeriodDays` in your Claude Code settings, 30 days by default). Dot never reads
  Claude Code's credentials or its Keychain item: it reads only which account is signed in (`~/.claude.json`'s
  `oauthAccount`, an address and an organisation).
- **To GitHub: a pre-push code review's findings (item 2761).** A review (`dotx run --review`) that BLOCKs with an
  Important finding is kept as an issue, or a comment on the open one of its title, of the repository it reviewed,
  through `gh` with your sign-in: its verdict, its run's id and its answer, with every secret Dot holds and every secret
  by its form masked. A review is never told to you otherwise.
- **To the embedding model: each note and each search of the memory.** It is `bge-m3`, which Dot runs itself on this
  Mac, by default; with `[memory] embed_provider = "openai"` the texts go to OpenAI (see
  [Memory](memory-and-schedules.md#memory)).
- **To huggingface.co: one request for each of that model's two files, once (item 4420).** It names the files and
  nothing of yours. `[memory] embed_enabled = false`, another `embed_provider` or an empty `DOT_MEMORY_MODEL_URL` asks
  for none.
- **To the search engines: the query.** The `[web] search_backend` ladder asks the owner's SearXNG instance when `[web]
  searxng_url` names one (the instance passes the query on to its own engines, Google and the others), then Ollama's
  hosted search when `OLLAMA_API_KEY` is saved, then DuckDuckGo and Brave Search, then DuckDuckGo in Dot's own Chrome;
  Anthropic's search (relayed by `[models] search`) joins when `ANTHROPIC_API_KEY` is saved, and `[web] anthropic_search
  = "off"` leaves it out. Settings › Web search (item 655) adds the search APIs whose keys the owner saves there
  (Brave's Search API, Tavily, Exa, Serper: the query goes to that company, the key in a header and nowhere else), Exa
  without a key once the owner turns that on (the query alone, off until then, item 4349), and
  the web-research server's search, and orders them all; the order is `[web] search_order`.
- **To the sites a run visits: its requests.** The web tools fetch public addresses only, unless
  `[web] allow_private_hosts` allows more (the owner's SearXNG instance is configuration and is reached wherever it
  is, a loopback one too); a page the browser reads for them in place of a plain request a site turned away is held
  to the same rule, and one it was served from a private address is not given back (item 554, see
  [Tools](runs.md#tools)). In Dot's own Chrome the rule is applied before the request goes out as well (item 1319):
  the scratch tab of such a read, and the run's tab while a `web_fetch` crawl renders a page in it, ask the address of the
  requests they send (the first, each redirect hop, the page's own pictures and scripts, those of a frame of the same
  site) and refuse, as blocked by the
  client, one whose host is or resolves to a private, loopback, link-local or metadata address, or whose address cannot
  be read at all (what is not known to be public is refused). One limit: a frame of another site, which Chrome runs as
  a target of its own, is asked about for its first request only, so a page can make its frame's redirect hop to a
  private address, and Dot does not see a service worker's requests at all (not verified); the check after the read
  looks at the page's own address and the connection Chrome made, not at those. The tabs of the browser tools are not held to it: your
  local dev servers and the sites you are signed in to are reached as before, and in attach mode the check that follows
  the read is the only one; Dot's browser carries the cookies of its profile (Dot's own, or your Chrome's
  when it is attached). `web_fetch` in mode `fields` sends what it read to the main model, and a page a run shows in the conversation
  loads its libraries from public CDNs (see [Tools](runs.md#tools)). `recon` makes its own requests: one GET and one
  TLS handshake, and, on `depth = "ports"`, a connect to each of 34 ports that sends nothing but the handshake; that
  scan runs only on a host in `[recon] owned_hosts` or in a bug bounty scope you or a run registered (`dotx scope`,
  `scope`'s `add` action, see [Recon](recon.md)). `security_scan` sends a form's fields with a small, benign set of
  payloads (item 781); it too runs only on such a host, and every form action must stay on that host (see [Security
  scan](security.md)). Sending them submits the forms, so a research run may only list them (item 2536).
- **From the shell: whatever a command sends.** The sandbox closes Dot's own files, not the network; a run that has read
  untrusted content asks before a line that sends data out (see [Safety](#safety)).
- **To Google's Gemini Decision 2 API, once the Google key is saved: the texts it judges.** `judge_items` sends
  the texts it judges; with `[judge] provider = "gemini"` the judge of clicks and checks sends what it judges (a
  button's words, the page's address without its query, its title and visible text). `[judge] provider` is `"none"` by
  default. With `[agent] step_router = true` every step sends the goal and up to 1,500 characters of what the last step
  brought back, with the secrets Dot holds and keys of a known form masked (item 551).
- **To Dot's iPhone app through Apple's push service (APNs), once you set `[apns]`: titles.** Apple reads what APNs
  carries: an alert carries one of Dot's fixed titles ("A task is done", "Dot has a message for you"),
  "Open Dot to see it." and the id of the phone's pairing; the phone's one Live Activity carries, for each of up to four runs (those at work, and
  those that ended in the last 15 minutes), up to 40 characters of its chat's title, its agent's name, its state and a
  fixed line of what it does now ("Browsing the web", "Using Gmail": a connected app by its server's name alone; items
  997, 1004 and 1093, see [Dot on the phone](phone.md#dot-on-the-phone)). A phone that turned Private task previews on
  is sent generic rows once the Mac has heard of it; until then the text still passes Apple, and the phone draws the
  rows generic (item 3725). An approval's alert carries its id
  and the app's category, never what it asks in words Apple can read. The lock screen answers only a step of low or
  medium risk, with the phone unlocked (item 1008): it can refuse it, and it allows it only from a notification that
  shows the step's summary, which travels sealed to a phone that turned Private task previews on and is opened on that
  phone (item 3726). A step of high risk opens Dot, where you see the amount or the receiver first.
- **To your own devices through Apple, once you switch iMessage on: Dot's answers, and what it tells you on its own.**
  Each answer (masked of the secrets Dot holds, cut to about 2,000 characters), the line that says a run waits for you,
  the notices a message of yours earns, and what Dot tells you on its own (item 582: the first line of the morning
  brief and each tell of a watcher, that is a title, up to 400 characters of text and, when `[server] reach` names the
  address a phone opens it at, the link to the page it opens;
  the text may hold a mail's sender and subject, or what a sender wrote) are sent into your conversation with yourself
  through Messages, to Apple's iMessage servers and on to your devices, as any iMessage is. So are the pictures an
  answer names (item 617): files of Dot's workspace or your home folder that start as a PNG, a JPEG, a GIF, a HEIC or a
  WebP, at most four of at most 20 MB, never from a hidden folder, from `~/Library` outside Dot's own folder or from a
  place `[policy] protected_paths` and `sealed_paths` keep from a run; each is sent from a copy Dot makes in
  `~/Pictures/Dot` and removes an hour later (it removes only the folders it made there, each marked with a file of
  its own, and nothing else in that folder). So are the few messages of progress a run started from there sends while
  it works (item 618, `[channels] progress`, on by default): that it ran a command (never the command's text, item
  918), the names of files it read or wrote, the host of pages it read, a tool's name and the first sentence of its
  newest thought, masked of the secrets Dot holds, never what a tool answered. What you send there is read from Messages' database on
  this Mac (see [Channels](channels.md), item 572).

- **To your own Mac, from the phone, if you have it write down there: your voice as you speak, which stays on your
  devices.** When Dot Next's Settings › Voice says to write down on the Mac (item 1802; else Dot Next writes down on the
  iPhone and the sound leaves nothing), the app records the microphone and streams the sound to the daemon on this Mac
  while you speak, in pieces, over your tailnet, behind the phone's key like every request. The daemon streams
  audio through a pipe and keeps it only in memory. Apple's recognizer downloads its language model from Apple.
  For Turkish the daemon also downloads a program and models from this repository's release. Neither download
  includes your words or sound.
- **To your model provider, before you send a message**, when the Mac's Turkish download writes down your voice,
  Dot sends the text with and without vocabulary hints and names of repositories in its workspace to correct
  spelling. Only the dictated part of the draft goes. The daemon neither logs nor saves the audio or the text.
- **To nobody, in a call on the iPhone with its own voice** (item 3952, how a call goes until you pick another): the
  iPhone's recognizer writes down your words on the device and its own voice reads the answer; the words go to the chat
  as your message, marked as spoken: what they set off waits for your tap where a Talk session's would (below).
- **To Google, while you Talk to Dot with Gemini Live: what the microphone hears, and Dot's short lines to say.** Talk
  to Dot (item 2652, [Voice](voice.md#talk-to-dot)) is off until you switch it on in Dot Pair. While a session is open,
  the app streams the microphone to the daemon, and the daemon to Google's Gemini Live with your Google
  AI Studio key (`[providers.google]`), which hears it and speaks back; on the free tier Google may use what it gets to
  improve its products. Besides the audio, Dot sends it as text the request's progress as fixed phrases ("Dot is reading
  a page", nothing of a step's arguments or output), that a task waits for your yes (nothing of what the approval is
  about), and the gist of each task's answer, its code, tables and links left out, masked of the secrets Dot holds. A
  failed task's error stays in the chat. Cadence's addressee judge, which would send the last lines of the conversation
  to a second Google model, is off and Dot keeps it off. Nothing of the voice is recorded or logged by Dot, only timings
  and counts; the key goes in a header, never in an address, and is read from Dot's own storage.
- **To the model, for the morning brief: Dot's record of itself.** The brief's run (item 570, see
  [Dot comes to you](proactive.md)) is given what waits for you, the runs that failed since the last brief and the
  schedules of the day, as lines cut to 160 characters with their secrets masked, and what
  its mail and calendar reads return; it goes to the model the run runs on, as the rest of a run's conversation does. It
  is a `research` run, which cannot send, change or delete anything. No other service is asked.
- **To the main model, for a watcher that has your words: each new mail or notification.** A mail watcher (and a GitHub
  watcher you gave words, item 571, see [Dot comes to you](proactive.md#watchers)) asks the main model one question
  for each new mail or notification, with your words: a mail's sender, recipients, subject and first lines, or a
  notification's repository, kind, reason and title, in the fence of the mail tools. A calendar watcher, and a GitHub
  watcher without words, ask no model. A mail that cannot be judged is told to you, so it is not dropped.
- **To GitHub, for a GitHub watcher: the request for your notifications.** `api.github.com/notifications` with your
  personal access token, every few minutes, as a conditional request; it carries nothing else of yours.
- **To the search engines and the sites of web-research, the MCP server that comes with Dot: the queries and the pages
  asked for.** Its `web_search` sends the query to DuckDuckGo's HTML page and, when that refuses, to Google, then Yahoo,
  then DuckDuckGo's lite page (1.4.4); to Brave's or Serper's search API first only when their key is in its environment
  (1.3.0). Google is asked by a plain request first and then read in Camoufox, a Firefox made to look like a person's
  browser, on this Mac, with a temporary profile, never your Chrome profile, and with two consent cookies the package
  sets for `.google.com` (`CONSENT=YES+cb` and a fixed `SOCS`): the same for everyone, read from no browser, kept in
  memory and sent to Google's hosts only, they tell Google that its consent question was answered, and when it is asked
  all the same the search clicks Accept all. When a page meets a wall in its headless Chrome (a captcha, a page that
  turns it away, a 401, 403 or 429, or a timeout), it reads the page once more in Camoufox (1.4.2). An Intel Mac has no
  Camoufox (1.4.6: a package it needs cannot be installed there without Xcode's tools): there a walled page stays
  walled, and Google is searched in the headless Chrome. Camoufox's browser (about 100 MB from GitHub, 2.3 GB on disk),
  the model its fingerprints are drawn from (GitHub) and its ad blocker (the latest, from `addons.mozilla.org`, with no
  checksum) are fetched once, in the background, the first time they are needed (1.4.5), and the browser fetches its ad
  blocker's lists itself, whether or not a list of sites is set (below). For a search of news or of a span of dates it
  reads the head of each of the top results' pages for its date, and when a page it is asked for answers with a wall (a
  captcha, a 401, 403 or 429), `web_scrape` looks for another copy: the Internet Archive's (`web.archive.org`), the
  page's AMP or print version, the site's feed, and another outlet's copy found by searching for its title, whose
  address the answer names (1.3.0). To tell a page that is not there from one that is (a site that answers every address
  with its home page), it asks a page's host, once a session (again after five minutes when the answer told nothing),
  for an address that cannot exist, and compares; it asks only for a page that does not name itself by its canonical
  link, or whose title is its site's home page's (1.4.0). None of the three, nor the fetch of Camoufox, is done while
  you have a list of sites set (`[browser] allowed_hosts`, or `blocked_hosts` beyond the defaults): Dot then starts the
  server with all four off, as the lists bind the addresses a call holds and these would be hosts the server chose
  (items 623, 630 and 637); a page walled to Chrome is then read in Camoufox only if its browser (in
  `~/Library/Caches/camoufox`) and its fingerprint model (in Dot's Python environment) are on the Mac already. A page
  that its own scripts draw is waited for until its text stops growing, eight seconds at the most (1.4.0), and `web_map`
  may read one in its headless Chrome, which resolves names itself, as a scraped page's does (below). Its `web_scrape`,
  `web_map`, `web_extract` and crawls request the pages they are asked for, with the `robots.txt` and the sitemaps of
  their sites (a headless Chrome of its own reads a page that needs JavaScript), and with `archive: true` the Internet
  Archive's copy. Its search runs only as the web-research rung of Dot's `web_search` since item 655: Dot sends it the
  query a run gave `web_search`, which Dot judged, and the number of results, and nothing else; `web_health`, which asks
  nothing of anyone, is the doctor's, and a run is offered neither. It refuses the addresses of this Mac, of private
  networks and of cloud metadata services, and since 1.3.1 it connects only to an address it checked in the same step,
  on each redirect too, so that a name whose answer changes between the check and the connection (DNS rebinding) cannot
  lead it to one (item 623; its headless Chrome resolves names itself, and each of its requests is checked as it goes).
  Since 1.4.5 every browser it starts, Chrome or Camoufox, for a page or for a search, is held to that check before its
  first page (and, since 1.4.7, the installed Chrome that Google's search falls back to when Camoufox cannot start): a
  page's requests and the windows it opens, and in Chrome its web sockets; a page is returned only if it ended at an
  address the check allows. Not held: a redirect the browser follows (the guard sees a request's first address), a
  worker's requests, a web socket in Camoufox, and the browser's own name resolution. The server starts in its own data
  folder, not the workspace (item 637), so that no file a run leaves in the workspace runs in it or in a program it
  starts, such as Camoufox's fetch, which since 1.4.7 also runs with `-P` in an empty folder of its own. A Camoufox
  folder of an older layout in `~/Library/Caches`, which the `camoufox` package deleted when it looked for its browser,
  is left as it is since 1.4.7 and Camoufox is then said to be missing. The installed Chrome it starts (Google's
  fallback) has a keychain of its own since 1.4.7, so it asks macOS for none of yours; it needs no key for the engines
  it asks by default, and sends nothing to the people who make it; it keeps its crawl jobs in `<home>/web-research`.
  `[builtin_mcp] web_research = false` leaves it out (see [MCP servers](extending.md#mcp-servers)). Its calls are judged
  by the rules of Dot's own tools that do the same, in the same functions: the query of its search is the query of Dot's
  own `web_search`, judged before its rung sends it, so that a key in it earns the flag `exfiltration`, which is refused
  in every mode but yolo, and more than 400 characters are refused (the rung sends nothing else: no sites, and no
  reading of the pages a search found, which only `web_scrape` reads, by addresses that are judged); the addresses as
  the address of `web_fetch` (all three modes) is (the extraction's since item 679, each of its
  sources), so that `[browser] allowed_hosts` and `blocked_hosts` bind them and a long one, or one with a key in it,
  earns the same flag; and while you have set a list, a `web_scrape` with `archive:
  true` is refused where your lists leave out `web.archive.org`, the site it reaches whatever address it names. These
  rules do not reach what they do not reach in Dot's own tools (a secret that is not in the shape of a key, a key cut in
  pieces, an `sk-` key written straight after a letter or a digit), nor a redirect the server follows to another host (since 1.4.5 a map or a crawl whose address, `robots.txt`
  or sitemap redirects to another site reads only the one page it leads to, and says `redirected_to`), the links a crawl
  follows on the site it starts on, the search engines a search asks, or, while you have no list set, the Internet
  Archive that `archive: true` asks; a crawl goes on after its run has stopped, up to its page limit.
- **To MCP servers and plugins: what their tools are given.** A server's own process reaches what it reaches; the one
  set up by default is web-research, above (see [MCP servers](extending.md#mcp-servers)). An OAuth client you
  registered for a server (item 2111) stays in Dot's `.env`; its secret goes only to the token endpoint of the server's
  authorization server, over https (or http on this Mac), and for a service of the list (Google's Workspace servers)
  only to the authorization server its client was registered with. GitHub's server is reached in lockdown (item 2113),
  which hides on public repositories what people without push access wrote; GitHub calls it best-effort, and what its
  tools return is fenced as outside content all the same.
- **To npm's registry, crates.io and PyPI: the names of the packages Dot checks, once a day** (item 2488, [Programs
  kept up to date](daemon.md#programs-kept-up-to-date)). The request names a generic client, `dotagent-updates`, and
  nothing of yours; with `[updates] auto` the daemon then downloads a newer Claude Code, OpenCode or Firecrawl Local
  with npm, Claude Code's installer or cargo and installs it as you (never with sudo), while no task works. Such an
  install runs the package's own install scripts, as installing it by hand does: an update is only as safe as the
  release it takes, which is why Claude Code follows its `stable` channel, a week behind `latest`. npm and cargo read
  no settings of theirs that a task may have written: they start with an empty folder of their own (item 3898). The
  two programs, and the toolchains and settings of rustup where `cargo` is its, stay in folders a task can write.
- **To your Google and Microsoft accounts, once you sign one in: what the mail and calendar tools ask.** `mail_search`,
  `mail_read` and `calendar_events` ask Gmail and Google Calendar (`googleapis.com`) or Microsoft Graph
  (`graph.microsoft.com`) for your messages and events, with the words of a search (see
  [Mail and calendars](runs.md#mail-and-calendars)); a mail or calendar watcher asks them for the newest mail of the
  inbox or the events of the next minutes every few minutes (item 571). Once you allowed drafts and sending for an
  account (item 2047), `mail_draft` writes a draft's recipients, subject and body into your own Gmail or Outlook, and
  your press of Send writes the card's words there again and sends the mail through the account.
- **From the Mail app of this Mac, when a run asks for it (item 4462): to the model alone.** `mail_search` and `mail_read`
  with the account `mac` have Mail tell Dot of the messages asked for, by a fixed script in Dot's own process. Mail asks
  its own servers for new mail, as it does by itself.
- **Nowhere, for Dot's own vault (item 621), but the page a fill types into.** Its secrets stay in your Keychain; a
  login is typed only into a page of its own site, and a card into none; a card's photo
  is read by Vision on this Mac; the text of an import is read in memory (see [Secrets](#safety)).
- **To 1Password, once you connect it: the requests of `op`.** Its service account reads the vault you shared with Dot
  through 1Password's servers (see [1Password](extending.md#1password)).
- **To GitHub, when you install a plugin of the gallery: the request for its archive.** It names the plugin's
  repository and the commit the gallery pins, and carries nothing of yours (see
  [Settings › Access › Plugins](extending.md#settings--plugins)).
- **To GitHub, each night, for the plugins proposed to you: the requests of the look (item 711).** The catalogues of
  Anthropic's marketplaces, what GitHub says of a repository, its topics' search and the archive of a pinned commit,
  with the token of Settings › Connect apps when there is one; nothing of yours is in them. What a plugin's skills say
  (each `SKILL.md` and the text of its scripts and other files) goes to the main model (`[models] main`, the
  provider your runs already use) as a stranger's text in a fence, never as instructions, with five of the goals you
  gave Dot lately so that it writes in your language; no plugin is installed without your click (see [the nightly
  look](extending.md#plugins-proposed-for-you)).

The record of the runs, the notes, the logs and the screenshots stay on this Mac in Dot's folders (see
[Configuration](configuration.md#configuration)), and a key goes only to its own service. To keep a run's conversation here too, choose
a model of the Ollama server on this Mac (one whose name has no `cloud`) as the default model and for your tasks, leave the helpers and standby
models empty or local, and leave the embeddings to Dot itself or to Ollama; the searches and pages a run asks for still go to the sites it
reaches (item 216).

## Safety

Before a tool acts, the policy is told what the action does, what it touches and which flags it carries. It answers
allow, ask, hand off to you, or deny.

**Run modes.** `task` (the default) and `chat` can do whatever the policy allows. `research` is read-only: it can read,
search, browse and look at the screen, and a research run can only delegate to research runs. The one file it may write
is its notes file (`write_notes`, below), and it may save memory notes.

**One-time codes from your own Mail and Messages (Experimental (Deneysel), see [Maturity](maturity.md)).** With `[policy] code_sources = ["mail", "messages"]` (empty by
default), the agent has `code_fetch(app, sender, subject, within_minutes)`: it reads the newest message of Mail (through
AppleScript) or of Messages (its database, read-only; the program that runs Dot needs Full Disk Access, and `dotx
doctor` says whether the database opens) from a sender or with a subject within the last minutes, and returns the code
alone, with who sent it, its subject (cut to 200 characters) and how old the message is; the message never reaches
the model. Its sender and its subject are words whoever sent the message wrote, so the run counts from then on as one
that read content third parties can author (item 684). It is a high-risk action of
the Mac: the aggressive preset allows it, balanced and cautious ask, a research run has no such tool. Typing the code
into a field is the run's in `yolo` (item 443) and, when you gave the code in the conversation, in every mode (item
797); a code the run found itself outside `yolo` is handed to you (item 429). The same holds for a password or a card
number you gave in the browser: it is yours to hand over, so the run types it; one a page or a tool's output carries is
never typed outside `yolo`.

**Pre-approved spending.** `[policy.spend]` lists sites with caps, for example `"namecheap.com" = { per_purchase = 20,
per_day = 50 }`. Dot reads the amount of a payment step from the labels of its controls ("Pay €19.90") and from the
total on the page, and takes the largest (item 385: a coupon or a basket line in the same step cannot stand for the
payment), so that a misread errs towards the hand-off. A batch of browser steps carries one payment step at most (item
561): a click that pays, by its control's words or by the typed judge's reading; filling in a card field is not one.
Two payments in one call would pass for the larger of their amounts, so the call is refused and the model sends them
one call at a time, each decided on its own amount; this holds in every mode, `yolo` too. Under both caps the step is
your question instead of a hand-off, and your yes lets Dot make that one payment; its amount is shown in the timeline
and counts against the site's day. The caps are a limit on top of your yes, never an answer of their own (item 2140):
in every approval mode and free mode, a run nobody watches included, no model answers the question and no mode waives
it (before item 2140 `auto` let the main model answer, and a `yolo` run paid unasked). The payments of a site are
decided one at a time, each from what the ones before it spent, so two runs paying at once cannot both take what is
left of the day. Over a cap, on a site not listed, or when the page does not show the amount, the money hand-off holds
in every mode, `yolo` and free mode too: Dot makes that payment only if you let it from the hand-off's card (below).
A payment over the caps that you let it make counts against the site's day as well (item 3965).
The caps make a question only of a payment Dot can check right before the click (the lone click of a named button with
its amount, below); a batch or a click at a pixel is handed off. A payment in Safari is always handed to you, who
press the button yourself: no allowance, no typed yes and no one-click choice reaches `safari_act` (item 4093). The caps
are plain numbers compared with the number on
the page, whatever its currency, so list sites that bill in one currency. Empty by default.

**What counts against a site's day** (item 3684). The amount is counted as the step goes ahead, before the click, so
that no other payment is decided against a day that does not know of it; the store reads the cap and writes the amount
in one transaction, so a second Dot process (`dotx run` beside the daemon) cannot take the same room, and its payment is
refused. The count is taken back only where the click surely was not made: the step never started (a newer instruction,
a stop, another run holding the app), Dot refused the click when it read the page again, or the browser says the press
was never made. Everywhere else the amount stays counted for its 24 hours: the click was made, or may have been (it
failed or timed out after the press, the page closed, the run or the daemon was stopped while it ran or before anybody
could say it had not). A restart changes nothing: a count nobody took back stands until its 24 hours pass.

**Your yes to a payment is your body's, not a tap's** (item 2339, your word of 2026-12-01). The daemon takes a yes to a
payment's card only with a proof that you gave it yourself, judged in `ApprovalBroker` under every route that decides
(Dot Next, a kept step's "Allow once", the terminal) and in every mode, yolo and free mode included:

- in Dot Next, Face ID signs the card's own message (`dot-payment:<id>`) with the phone's Secure Enclave key, which iOS
  uses only after Face ID or Touch ID, with no passcode to fall back on, and which never leaves the phone; the phone
  registered its public key with its own key (`POST /api/phone/payment-key`).

A passkey of the web interface was a second such proof. No page makes or uses one any more, so Face ID in Dot Next is the
one way; the code that still reads one goes with item 3926.

**Letting Dot make one payment click** (item 2965, your word of 2026-12-08). The hand-off card of a payment in
Dot Next says what is paid as far as Dot read it, the site, the button and the amount, and offers **Allow Dot to
do this payment** beside **I did it**. The choice is a payment's yes: it needs your proof (Face ID, over
`dot-payment:<id>`, kept with the yes and judged again where it is used) and no note, and is refused unless the run
still waits for that card in the daemon (a card kept for you, or of a run of another process, says you did it). It lets
exactly one step through, once: the lone click of one named button of a `browser_act` call whose only flag is the
payment, with an amount the page says, on a page it was asked on. Every yes that lets a payment through, this choice or
the question below or the caps' question, makes one allowance bound to the run, the step (its button, page and amount),
the page's address, the amount and its currency and two minutes; the click takes it once, so one yes makes one click at
most, and a payment with no allowance is never clicked. A batch, a click at a pixel, a key, typing a card number (a
`credential` step, or a card field) and a payment whose amount is not read get no choice, so card data stays yours.
Right before the click, in every mode, `yolo` and free mode included, Dot reads the page again and refuses it, telling
the run, when the yes lapsed (two minutes), the page is another address, the button's name changed, or the amount or its
currency is no longer the one asked at (a page whose text is longer than what is read counts as none); a dialog the
click raises is not accepted. The next payment, and the same one again, asks again. It is never waived: a rule of yours
that hands payments off does not hide the choice, but no mode and no model gives it. A payment you let Dot make on a
site with caps counts against the site's day, and is recorded as your yes in the card's own record too.

Your typed words are no proof, since the source of a message is the client's to declare and a task holding the
installation's token could write one. A message you type in the chat while a payment's hand-off has been shown, whose
whole text is one of a short fixed list ("allow the payment", "pay it", "ödemeye izin veriyorum"; read by no model),
from the pages (source `ui`, the phone's too; not a spoken one, which the room or a video may say, nor one said in the
iPhone's own call) and no note of Dot's,
no other agent's message, no answer to a card, no reaction and nothing a page or a tool wrote, only makes the next try
of that step, once, within ten minutes, the question whose yes needs your proof, not a hand-off again; that yes is bound
and checked at the click as the card's. Any other sentence stays an instruction for Dot and is no yes.

A yes without a proof that holds is refused (403) and the card stays open; a no needs none, and so does a hand-off's **I
did it**, which says you paid yourself. No click in Dot's window, no "don't ask again", no
phone's key and no token answers a payment. On the Mac that closes one path in particular: a click on the payment's card
in Dot's own window, which the desktop tools let a yolo run make (Dot's window is refused in every mode but yolo),
approves nothing without your Touch ID or Face ID. The terminal of a `dotx` command cannot give a proof, so a payment is
approved in Dot Next. The keys are kept in `payment_keys.json` of Dot's home, which the agent neither
reads nor writes outside a run you started in yolo or while free mode is on (item 3479: such a run's file tools and
shell reach Dot's home unasked, as below); removing a phone removes its key and the passkeys it confirmed.

**Who adds a Face ID key, and what this does not bound** (item 2342, the independent security review of item 2339). The
installation's token pairs a phone, so a phone's key is no proof of you. Only the first Face ID key ever is trusted on
first use (on a Dot where no phone's Face ID key was registered yet, a task with the installation's token can be
that first one: Dot Next registers its key each time it starts, so open it once after updating, and Settings › Devices
lists the phones that approve payments, where one you do not know stands out); every later one, from a new device or a phone whose Face ID changed, waits until a phone that already
approves payments approves it with Face ID in Dot Next › Settings › Devices, which shows the waiting key's code to compare with the new phone's, and the phones that approve payments are told. The
trust on first use never opens again, a removed phone's key included. While no phone's key is registered (you paired
your only phone again, or lost every phone), no phone can approve a waiting one, so you trust it on the Mac (item
3947): [Dot Pair](phone.md#dot-pair-the-macs-pairing-window-item-3137) shows the phone's name, since when its key
waits and the key's code, and **Trust its Face ID** asks for Touch ID or the Mac's password first, naming the code.

**Trust only when the code on the Mac is the one your phone shows** under Settings › Devices. A name says nothing: it
is only iPhone, iPad, Android phone or Phone, taken from what the device says of itself, and whatever holds the
installation's token can remove your phone and pair another that looks the same. The code is 16 hex digits of the
SHA-256 of the public key, and your phone computes it from its own key, not from anything the Mac tells it, so the
same code on both says the key Dot Pair would trust is the one your phone holds. A phone that shows no code, or
another, means: trust nothing. It proves nothing about who paired the phone in your hand.

Dot Pair then writes `payment_keys.json` itself, moving only that exact key of that phone, and only while still no key
is registered, or while that same key is registered under the id the phone had before you paired it again (the phone
keeps its key and gets a new id, so nothing new can sign); it and the daemon take turns on `payment_keys.json.lock`. No route of the daemon does this, because the
installation's token is all Dot Pair could show it, and the token is no proof of you. For any other key that
waits while one is registered the window has no button and says to approve on that phone; when the only registered
phone is the one whose key waits
(its Face ID changed), it says to remove it and pair it again; when the registered key is of no paired phone, it says
that to start over you remove `payment_keys.json` from Dot's home. A Face ID yes refused for a waiting key carries the
code `face_id_not_trusted`, and the phone says where to compare the codes. The proof is kept with the yes and judged again where the
yes is used (the waiting run, a yes decided in another process, a kept step's permit), so a row written as approved
without it is not used.

O4 holds against every route that decides, every click and tap, every phone's key and the installation's token, and
every run the sandbox holds. **It does not bound a run you started in yolo, nor one you started while free mode is
on** (item 3479): a yolo run has no sandbox and your rights on this Mac, and a free-mode run's shell starts in the
sandbox with its file rules left out, so either can write Dot's own files and database (`payment_keys.json`, a card's
row with a proof it made from keys it wrote) and change Dot's code. No rule inside Dot can stop a program with your
rights; the sandbox of a run nobody started (item 2016, which free mode does not open) and the guard's asks outside
yolo and free mode are what keep runs off those files.

**Decision order**, strictest first:

1. *Auto-review* denies actions that read secrets or send data out (`secret_access`, `exfiltration`), whatever else is
   configured; a `yolo` run waives it, and the steps after it decide (item 433).
2. The *run mode* denies what a research run may not do.
3. *Dot's own files*: a change of them (`self_change`, below) is a question to you in every approval mode but `yolo`,
   which no rule of yours and no model answers in your place (item 398). Allowed, the run makes the change.
4. *Hard stops* hand money and credentials to you (`financial`, `credential`): Dot stops and asks you to do that step
   yourself. **Every payment waits for your own yes, in every approval mode, `yolo` and free mode included, and in
   every run**: a chat you opened, one Dot opened on its own initiative, one a schedule or a watcher opened, a run
   nobody started, a helper (item 2140, your word of 2026-11-28: every payment waits for your explicit approval, per
   transaction). No model, no rule of yours and no "don't ask again" answers it. In a run nobody watches the card
   goes on its chat and to your phone, the run shows "Waiting for you" until `[policy] approval_timeout_s`, and the
   payment unanswered is refused or kept for you as `[policy] unanswered` says; it is never made without you.
   A payment is read from a control of a page or an application (below), from the name a script writes for the
   control it presses through System Events (item 3870: `click button "Pay now"`, a variable that holds the name or
   the button, a loop that compares each button's name with it, in AppleScript and in JavaScript, also from
   `osascript`) and from the name of an MCP tool ([Extending Dot](extending.md)); a command that pays through a
   service's API (`curl` to it), an MCP tool whose name does not say it pays (a plain order, a trade), a page's
   script that presses a pay button (`browser_eval`, `safari_eval`; JavaScript sent into a browser's page through
   AppleScript is refused outright, item 4051, below), a script
   that presses a control by its place, a key or a name it builds as it runs or reaches in another way than those
   (`click button 1`, `click at {400, 300}`, `keystroke return`) or a script file, and the tools of an outside coding
   agent Dot hands work to are not read as one; so a `browser_eval` or `safari_eval` script's press on a control that
   pays is stopped in the page, in every mode, `yolo` and free mode too (item 2976, below), while a script that calls
   a page's payment API is still not read as a payment. A command line or a script with a part the guard knows
   it cannot read is looked through once more for such a press in its plain words, and is a payment when it shows one
   (item 4227). A script file a command line runs is read for a press of Pay (item 4281): one the same line writes with
   `echo`, `printf`, `cat` or `tee` and then, it or a copy of it, gives to a shell or an interpreter or runs by its
   path, and one an earlier command wrote, read from disk when the line is classified where it is a plain regular
   file of at most 64 KB with no NUL in it and neither protected nor one of Dot's own; a script that runs another
   such file is read through. Not read: a write in another way (`{ …; } > p.sh`, `exec > p.sh`, inside `sh -c`, by
   `sed` or `dd`), a write through a pipe or a here-document inside `eval` or inside a substitution, and a run by
   another program (`find -exec`, `uv run`, `npx`, `python3 -m`). A file the line itself surely writes over and
   then runs under the same plain name, with nothing in between but `chmod`, `echo`, `cat` and the like, is judged by
   what the line puts there; else (behind a condition, in a function, by a variable, after a `cd`) by that and by what
   stands there. At most 64 files are read for one line. A write that fails (a file that may not be written,
   `noclobber`) and a file that changes between the reading and its run are not seen.
   A payment under the caps of its site (above) is a question to you instead of a hand-off, unless one of your rules hands that
   step to you (item 385); over them it is a hand-off. A
   click is about money when its control's label asks for it: at the start of the label or of a sentence in it, after a
   stop, a dot, a bar, a dash, a colon or a new line ("Pay $19.90", "Buy", "Order now", "Lamp — $9.90 — Buy", "Öde",
   "Maksa"), anywhere in it ("Place order", "Confirm and pay", "Complete checkout", "Satın al"), or with an amount in
   the label next to a verb that offers something for it ("Rent HD $3.99", "Subscribe for €4.99/month", "Book 2 tickets
   · $40", "Book 1500 TL", "Book: $199"). "Order", "Book" and "Reserve" with an amount count unless the word is followed
   by "#" or by "summary", "history", "details", "status", "number", "total" or "price", which make the label a record
   ("Order #4521 · $45.00 · Delivered", "Order summary · $45.00"); a row of past orders that shows its number without
   "#" hands the click off. A dialog that asks to confirm is judged by the same words, without that exception: there, an
   order's number is the order about to be paid. Its message is read whole, however long, its words and the amounts it
   names, in time that grows with its length alone (item 2534: a run of blank lines or a number of many groups that a
   page repeats no longer holds Dot for minutes). The way to the
   payment page ("Checkout", "Continue to payment") is an ordinary click, so the run fills the order and the button that pays is the one handed to you (item 522). Enter or
   Space pressed on a button, which presses it, is judged by the button's label as a click on it is (item 561), and so
   is Return on a focused or default button of an application of the Mac (item 555). In the browser a click is judged by
   its element's label whatever its role, a `div` that shows "Pay now" as a button would, and Enter (with or without a
   modifier) or a line break typed in a text field (a number field too, and Enter on a checkbox or a radio button of a
   form) by the field's name and by the buttons near it that it may press (item 682): those of every level up to the
   form it is in, else up to three levels up, as a chat's Send sits beside its box and a form's Pay a level above a
   button beside the field. A step in a frame the last view left out is
   judged by that frame, read for it (item 4284). Enter or a line break that names no field goes where the batch last put the focus (a fill, a
   click) and is judged there; where the batch named none, or a Tab moved the focus since, it sends what is not known
   and asks as a send. A field whose surroundings show no button is judged by its name alone. In a Mac app a
   heading, a group, a picture and a text, which no click presses by nature, count as paying when their words read as a
   button's label ("Pay now", "Pay 24 €"), so a to-do line "Buy milk" asks nothing (item 4052).
5. *The guard* (item 429): a message sent for you (`message_send`: an email, a chat or text message, a reply or a
   forward, through AppleScript, a messaging app, a Send button, an MCP tool whose name says it sends or posts, or a
   mailer of the command line; an MCP tool that invites, shares, answers an invitation or asks a person for access too,
   item 2440: Google Calendar's `respond_to_event`, `create_event` with attendees and `update_event` adding some,
   Drive's `request_access`, a tool named `invite_…`, `share_…`, `add_permission` or `request_reviewers`) and a post
   in your name (`public_post`, including code-host posts such as `gh pr comment`, `gh pr create`, `gh issue create`,
   `gh release create` and `gh gist create`, item 2927, the edits and writes that publish text: `gh pr edit`,
   `gh issue edit`, `gh release edit`, `gh repo create`, `gh discussion create`, `comment` and `edit`, and a `gh api`
   line that writes with POST, PUT or PATCH, or with fields, which make it a POST, on any path (a star or a workflow's
   dispatch asks too), item 2943, as well as `glab mr create`/`new`/`note`/`comment`, `glab issue create`/`new`/`note`,
   `glab mr update`, `glab issue update`, `tea comments` adding or editing a comment,
   `tea issues create` or `edit`, `tea pulls create` or `edit`, `tea releases create` or `edit`,
   `tea repos create`, and `tea repos edit` with `--description` or `--desc`, including those commands' short forms. This also covers `gh gist edit`,
   closing or reopening an issue or pull request with `--comment`/`-c`, and `gh repo edit` with
   `--description`/`-d`, item 2961. Approval, review and merge messages on `glab` and `tea`, their close commands (which take no message) and snippets are outside
   this command classification, which covers direct posts and edits; `gh pr merge` and its
   `gh api` PUT, a `gh api` DELETE, a GraphQL query that is no mutation and a `gh api` read are no post) wait for a yes in every mode that asks, whatever your rules say: yours in `supervised`
   and `ask`, the main model's in `auto`, where it answers the policy's questions; only a rule that hands the step to
   you is stricter. A rule that allows it does not answer for you. A login
   filled from your 1Password (`vault_fill`, item 493, below) is guarded the same way, except that in `auto` you answer
   it, not the main model, and so are one of Dot's own vault (item 621, below) and the use of a saved key (item 4079,
   under **Secrets**). A `yolo` run asks nothing
   else and makes the step, its record keeping the reason it would have asked for (item 443), but a payment is yours
   there too (item 2069, your word of 2026-11-28: "Yolo modda hiçbir şey sormasın, sadece ödeme işlerinde sorsun"), in
   every chat and every run (item 2140, step 4): it is handed to you, as in every mode that asks, and one within a cap
   you pre-approved for its site asks your yes, as in `ask`; no model answers it. A message or mail sent for you,
   a public post and a release go in `yolo` without a question, in every chat (item 860 asked a message, a mail and a
   post in your chats, and had the main model judge them in a schedule's run there; item 850 asked a message, a post
   and a release in a chat of Dot's own initiative), but in a run started by voice (a Talk session's, or a call's on the iPhone), which waits for your tap before them
   and before a deletion (item 2652, [Freedom](freedom.md)), but for a kind you tapped **Always allow** for on such
   a run's card in that chat, never a deletion (item 4368): so do its helpers, the runs that resume it or carry it on,
   a run at work a queued spoken request is steered or moved into, or a note of it reaches (from that step on), the run
   that answers a reply to a mail it sent, and the firings of a schedule it made. Not
   reached: a run that resumes or carries on a spoken run whose record is gone (pruned), or carries one on behind more
   than 20 runs that carried it on already, which asks as its own source does, and a schedule whose goal you rewrote, which is then your typed word. Only a run of a schedule or a watcher of yours hands a reply on
   (item 926), never one of Dot's own initiative. A delegated run, an agent's too, is its parent's. No rule of yours
   answers for you.
   Everything else (commands, MCP tools, files, the web) runs in `yolo` without a question. In a chat Dot opened on its
   own initiative (item 850): a message, a post and a `release` there wait for your own yes in every mode but `yolo`,
   `auto`'s too, never the main model's, and no rule of yours that allows them answers for you;
   [Proactive](proactive.md) says how.
   - `release` is a project's change put live. The guard reads it from these command names:
     - `wrangler deploy`, `wrangler pages deploy`, `wrangler versions deploy` and their `publish`;
     - `vercel` with `--prod` (or `--target production`) and `vercel promote`;
     - `netlify deploy --prod`;
     - `firebase deploy`;
     - `fly deploy`, `flyctl deploy`;
     - `gh pr merge`;
     - a `git push` that names `main` or `master`, or pushes `--all` or `--mirror`.
   - Anywhere else `release` asks nothing: it is in no preset's set.
   - What it does not read: a push that names no branch from a checkout on main, a deploy inside a script or a
     package's script (`npm run deploy`), an API called with `curl`, a console clicked in the browser. For these the
     run's instructions say to put a site live only through the project's own release (item 851).
   What the policy cannot tell for a message is not guarded: a key that sends in a web page's chat box, a page's own script
   (`browser_eval`, `safari_eval`), a program of the shell that talks to a mail server or a chat's API itself (`curl`,
   a script).
   A script that puts JavaScript into a browser's page by Apple events is refused in every mode, `yolo` and free mode
   too (item 4051): Safari's `do JavaScript … in document 1`, Chrome's `execute active tab … javascript "…"`, JXA's
   `doJavaScript(…)` and an `execute` given a `javascript`, each read by its verb and not by the application's name, so
   a browser Dot has never heard of is read the same. A verb the script builds from its strings
   (`doc["do" + "JavaScript"](…)`), names by its raw Apple event (`«event sfridojs»`) or holds in a text it runs
   as a script (`run script`) counts as the verb it makes, and a script a shell line puts together (`osascript -e "$S"`)
   is read with the line's own values and here-documents in it. A `javascript:` address given to a tab is refused the same way.
   Elsewhere the words in a string or a comment are talk about the verb, and Photoshop's `do javascript`, which runs in
   its own document, is none. In another browser no guard of Dot's stands in the page, so such a script could press Pay
   past your payment question, and your yes to a script is not a yes to each payment it may make there. It is a refusal,
   not a question, and it names the way on: `browser_eval` in Dot's browser and `safari_eval` in Safari, where a
   script's press on a control that pays is stopped (items 2976 and 4377, below), `safari_act` for a page in Safari, or
   `desktop_act` for one in another browser,
   where the press is judged by its label. Reading a page's name, its address or its tabs, and opening one, stay
   allowed. The controls that allow it ("Allow JavaScript from Apple Events", "Allow Remote Automation", in
   any browser, by menu path too, and wherever a control bears those words) are yours to press, as Chrome's remote-debugging grant is (item 343): outside
   `yolo` and free mode a step there is refused, in them it runs recorded. What stays open: a
   verb the script works out as it runs (`eval`, a method called through a name it holds, the Objective-C bridge); a
   script file, which asks as a script that may send (item 561) but is not read for this; lines given one by one to an
   `osascript` that waits for them in a terminal; and an `osascript` that a program of another language
   starts, or whose arguments the shell keeps in an array.
   For an AppleScript or JXA script (the tool `apple_script`, and `osascript` in a command line) the guard reads the
   script's words (item 561): `send` and `make new outgoing message`, also when JavaScript writes a letter of the verb
   with an escape (`"s\x65nd"`), and the properties of a Mail rule that send later (`forward message`, `redirect
   message`, `reply text`), ask as a send. A script that may send in words the guard cannot read asks as a send too.
   Some say nothing it can read whatever application they drive, and ask whichever they name: a raw Apple event
   (`«event ichtsend»` is Messages' own `send` by its code, `«event emsgsend»` Mail's); text the script runs as a
   script (`run script`, `load script`), or builds and runs through the Objective-C bridge (`NSAppleScript`,
   `NSClassFromString`, `NSAppleEventDescriptor`, `performSelector`, AppleScriptObjC's `current application's NSTask`
   and `NSProcessInfo`); a script file (`osascript send.scpt`); and a script the command line puts together as it runs
   (`osascript -e "$S"`, `-e "…$(…)…"`, a here-document or here-string that holds a variable, `xargs osascript -e`,
   `find -exec osascript -e {}`): the line shows words, not the script that runs, even when the variable is the line's
   own. So do keystrokes (`keystroke`, `key code`, `keyCode`) and a button pressed through System Events' UI scripting
   (`click`, `perform`, `actions`: `click button 1 of toolbar 1`, `perform action "AXPress"`, a JavaScript `.click()`
   or `.actions[0].perform()`), whatever application they are pressed in: a key goes to the application in front, and
   a process is found by a filter, a built or a localized name as well as by its own, so the script cannot say whose
   Send it presses (the structural option after the third review of item 561; a script that only copies or pastes
   through keys asks too). A shell line a script puts together as it runs (`do shell script` or `doShellScript` with
   anything but literal text, and the line Terminal's `do script` types) is code the guard cannot read, like such a
   command line: every preset asks about it, and as a send too, since the line may be `osascript` with a script that
   sends. Others are how
   scripts of every application are written, and ask when the script names Mail or Messages (by name, bundle id or
   path) or builds the name of the application or the process it drives: names it by anything but one string (a
   concatenation, a variable, a number or a filter: `application ("Mess" & "ages")`, `application a`, `application
   id (…)`, `process 1`, `process whose …`; JavaScript's `Application(…)`, `byName(…)`, `processes[…]` with anything but
   one string, or `whose(…)`; `current application` is none). They are read by what they are called, not by how they are
   called: JavaScript that builds code or a name as it runs (`eval`, `Function`, `constructor`, `Reflect` and `Proxy`
   wherever they stand; a method called through `.call`, `.apply` or `.bind`; a bracket that is neither an array
   literal nor a number: `m["se" + "nd"]`, `m?.[verb]`, `{[verb]: go}`, `m /**/ [verb]`. An array literal is one after
   `=`, `(`, `,`, `:`, `[` or `>`, or at the start; the comments and what the strings say are left out first, and
   where a slash or an HTML-like comment keeps the guard from telling them apart, every bracket that is not a number
   asks); the Objective-C bridge (`ObjC`, `$.NS…`, and AppleScriptObjC's `use framework` and `current
   application's`, which also make a script high risk). A plain read of Mail or Messages (`get subject of messages
   of inbox`, `messages[0].subject()`) asks nothing; JavaScript that indexes by a variable (`messages[i]`) does. What
   the guard does not read: JavaScript that builds a name with `with`; an application other than Mail and Messages
   that sends through its own dictionary (Outlook, another mailer: there the verb is the only word it reads); what a
   script can reach, which it tells by the names in the script, so that a localized name of Messages (Mesajlar) or an
   application reached through a symlink passes; a shell line that JavaScript runs through a name it builds as it runs
   (`a["doShell" + "Script"](line)`, `a.doShellScript.call(a, line)`) in a script that names neither Mail nor Messages,
   which is not read as a shell line at all, so that what it runs is held by the sandbox alone; and what an
   application does once a script has handed it the work. No rule of the sandbox decides on Apple Events (see below),
   so where macOS lets them pass, what stands in the way of such a script is the Automation permission you gave Mail
   and Messages.
6. *Your rules* come next. The first enabled rule, in order, whose tool pattern and regular expression match the action
   decides, with one of four answers: *do it* (`allow`), *do it, whatever it has read* (`preapproved`: the question
   untrusted content raises is skipped too), *ask me first* (`ask`) or *hand it to me* (`handoff`: Dot stops, says what
   it needs done and waits; on a browser step you can take the browser over, do it and give it back; when you say you
   did it, the run goes on from there). A rule that hands the step to you decides wherever it stands, the first of them
   when two fit (item 481): an earlier rule of another answer does not keep it from deciding, so an exception to a
   hand-off goes in the hand-off's own expression (a lookahead such as `(?!.*--dry-run)` works). Once a rule fits, only
   the rules after it that hand off are read. The expression is searched, case-insensitive, in the action's one-line
   summary (a shell command's starts with `Run: ` and names the folder it runs in when the call names one, item 483,
   so an expression can fit that folder too), a line break and its target (the command, the path, the address), and
   for a page's script (`browser_eval`, `safari_eval`), whose summary shows its start and whose target is the page, a
   line break and the whole script, which the main model in `auto` reads whole too (in parts past 12,000 characters,
   item 1251), the
   card of the approval showing it whole under Script (item 985), and for an MCP call whose summary shows the start of
   its arguments, a line break and the whole of them, secrets masked (item 1251), so a rule may fit text deep in them;
   one that takes longer than 0.25 s to match is stopped and the action refused, as for a rule that cannot be read, so
   that a pattern that backtracks for long cannot hold the daemon (item 387); the step is judged off the daemon's
   event loop, so several slow rules that do not fit hold neither its pages nor its streams while they are read
   (item 3498). A rule
   reads in the phone's **Settings › Access › How Dot asks**, under **Rules**, as its scope over its answer,
   "Commands that mention “git push”" over *Ask me first*, worded by the phone in your language from what the daemon
   reads of its pattern, and is managed there or through `/api/rules`. The rules are
   listed in the order they are checked, and **Add rule** there takes a sentence, "When Dot wants to …", and what it
   should do: *Ask me first* (`ask`), where it starts, or *Leave it to me* (`handoff`), neither of which makes Dot do
   more than it does now. A rule that lets Dot act on its own (`allow`, or `preapproved`) is added through the API, not
   from a phone. No answer of a rule refuses outright, so there is no "never" (the nearest is the one that leaves the
   step to you). A rule is its scope over its answer, read from its tool and its pattern and from nothing else, not
   from its why: the daemon sends what the pattern fits as data (`reads` on the rule and on a draft, so that **Add
   rule**'s preview reads as the list does) and the phone words it, saying neither less nor more than the pattern
   fits (item 4047). The stored description is shown under **Details** as **Your note** only when somebody wrote
   it, not when it is the sentence the drafter itself writes for that tool, pattern and answer. No pattern reads
   as "Every command", "Every use of" its tool or, for all of them, "Everything Dot does". A pattern of whole words (a word boundary, `\b`, at each end of
   a word that is a word character to the engine: a letter, a mark, a decimal digit, a connector such as `_` or
   `‿`, a joiner) reads as "Commands that mention “git push”", or as its tool "that mentions" them, one of the
   letters of a word anywhere (no boundary at all) as "Commands that contain “ls”", or its tool "that contains"
   them, and the drafter's pattern for a command a rule lets Dot run as "“git push”, run alone, with
   other options too", such as `--force`, but for one that makes it run or delete something else (below) or holds `;`
   `&` `|` `$` `<` `>` `(` `)` or a backtick, which chain a command to it, substitute one into it or send it on. Any other pattern is shown whole, "Cannot be put in words:" and the pattern, for it is
   more or less than words: a boundary at one end of a word only (it fits "git pushes" and not "digit push"), whole words in
   one alternative and the letters anywhere in another, a boundary beside a sign, a character that is not printed, a
   space that is not the plain one. A rule has its switch, its delete and its **Details**: the tool, the pattern and,
   while it is on, how many steps it decided. A rule that an earlier enabled rule fits wherever it fits (no expression,
   or the same one, on a tool pattern that takes in its own: `*`, the same pattern, or one that matches its plain tool
   name) never decides, nor does a rule that one handing the step to you fits wherever it fits, wherever that one
   stands, while a hand-off is kept from deciding only by an earlier hand-off; the phone marks it *Never used* (items
   449 and 481); whether two different expressions overlap it does not tell. For an enabled rule the phone says how many
   steps of the last 30 days it decided; `GET /api/rules/usage` (item 473) says how each enabled rule was used, with
   today's rules: how many steps it fits, how many it decides (as the first rule to fit, or as a hand-off wherever it
   stands), how many of those ran in yolo runs or were settled before any rule, and which rules decide the others.
   Before a rule is added it is tried on the steps of past runs (`POST /api/rules/preview`, item 469), as the policy
   matches rules, but on the step's summary and target alone (a past page script's record keeps its start, not the whole
   script the policy reads, item 985, and no record keeps what a command was handed, so a rule for `find` counts a past
   `find . -delete` it would not decide, item 3775), and nothing is written: the phone says how many steps of the last
   30 days it would have matched and how many of them it would decide. The route answers more: how many steps the rule
   fits and which earlier rules decide some of them first. Of the rest, it counts apart the steps of yolo runs, which
   ask nothing whatever the rules say, and those settled before any rule is read, by the checks above that no rule
   changes (money, credentials, messages and posts, a login from your 1Password or Dot's vault, Dot's own files, the
   always-on review, a research run, a spend within its caps; a rule that hands the step to you does take the place of
   the question about a message, a post, a login or a spend). The steps it would decide it compares with what was
   decided then: the decision a step's record keeps since item 468, or for a step the gate did not let through (refused,
   declined, handed to you), what the policy said of it before, in the `policy` event of its call. It says how many
   would ask more, how many less and how many the same, with the taint the gate weighed then (kept since item 474; for
   an older step, the run's taint before its result): an allow rule still asks about a step that reaches outside while
   the run is tainted. A step with no decision on record (held by another run, refused by the model that judged it, from
   before item 468, or an OpenCode agent's that ran before item 474 or that the gate did not let through) is counted as
   such. Then come the newest steps it fits, each with its run. A drafted rule is tried at once. A try-out reads at most
   20,000 steps and two seconds, the newest first, and says so when it read only those; a pattern that takes too long on
   a past step stops it, with that said, as the daemon would refuse the step. Only steps still in the database count,
   and a batch of browser or desktop steps is one step, as its record keeps it. A rule is said in your own words, in the
   box "When Dot wants to" ("run git push"), with *Ask me first* or *Leave it to me* chosen under it: the two are one
   sentence ("When Dot wants to run git push, it should ask me first.") for the main model, which drafts the rule's
   parts, the tool, the answer and the commands or words the action must mention, and Dot writes the expression from
   them, so that a rule that lets Dot run a command fits it run alone with plain arguments (after a `cd` at most;
   nothing chained to it, substituted into it or sent on with `|` or `>`), and only while the command does its own work:
   when an argument makes it delete, write or run something your words do not name (`find ~/Documents -exec rm -rf {} +`
   or `find . -delete` under a rule for `find`, `tar --to-command`, `sort --compress-program`, `git rebase --exec`, `env
   rm -rf`, `uv run rm -rf`), the rule is passed over and the other rules and the preset decide; name it to allow it
   ("find . -delete", item 3775). For a command that is there to run others (`env`, `uv run`), that is so only when what
   it runs is flagged or of high risk, so `uv run pytest` stays allowed. A rule that stops Dot fits the command or the
   word wherever the action mentions it, as a whole word (`x.com` does not fit `netflix.com`), its edges told as the
   engine that matches it tells a word character (`x²` fits "run x² now", item 629). So a word that ends in a vowel
   sign, as Thai and Hindi words often do, is a whole word as any other: in a script written without spaces, a rule that
   stops Dot at it does not fit it inside running text. A rule that lets Dot act in the shell is made from commands
   only: a draft that gives words for it (for the shell, or for `*`, which covers it) is refused and the main model
   asked once more, since a word fits `git push; anything` as well as `git push` (item 561). The same goes for the
   AppleScript tool (`apple_script`, or a pattern that covers it), which runs shell lines with `do shell script`: a word
   fits a script that runs a command outside the workspace as well, and the tool has no form for commands, so a rule
   that lets Dot act in it is for every use of the tool. The draft is read back as its scope over its answer, worded by the phone from what its
   pattern fits ("Commands that mention “git push”" over *Ask me first*), with its tool and pattern under Details;
   it applies once you say **Add it**, and **Change the words** goes back to the box. A draft whose
   answer is not the one you chose (you chose *Ask me first* and the model drafted a rule that lets Dot act) is not
   offered, and nothing is added: the answer says what it understood and what you chose. Words that cover every action
   ("Dot can run everything without asking me") draft a rule for every tool ("Everything Dot does" over *Goes ahead
   without asking*), which the protections that are always on still bound; words that make no rule are answered with
   the reason, in English, and the words stay in the box, The words and the choice stay as they were while a draft is
   read or waits to be added.
   
   A card of a question open now also offers **Always allow** (item 866):
   with it, your yes holds for the step's kind in that chat, its later runs and their delegated runs, and the steps
   of the kind go without asking, each recorded as answered from that yes (`chat-permit`). The kind is the tool, its
   flags and where it reaches: a page's site (its host, ASCII only; another address holds for itself), an MCP tool's
   server, a desktop step's application, any other step's target. A command of the shell tool holds only for its exact
   line in the same folder, as what a line does is not told by its program, and lines typed into a terminal or an
   AppleScript are never remembered, as their record does not say the folder they run in: the same command run again goes, the same command to another recipient or from another
   folder is asked. Five mails sent from one webmail go, whoever they are to; a step on another site is asked. Another
   chat asks again. One given on the card of a task started by voice answers
   such tasks too, but for a deletion, whose card has no **Always allow** there; one given on a typed task's card does
   not (item 4368).
   On the card of a step on a page the button is a menu, whose second choice is a free hand on that site (item 4371,
   your word of 2026-12-28): Dot's steps on its pages go without asking in every chat and in a task started by voice, a
   message, a post, a release and a deletion among them. It reaches a step of `browser_act` and `safari_act` whose every
   element stands in a page of that site (`ActionInfo.on_site`): not one in another site's frame, a point on the page, a
   script, an upload, a command or a connected app, and not a control whose name offers money ("Send €500"). The site is
   the page's `https` host without `www.`, a public name on the usual port; `mail.example.com` is another site than
   `example.com`. A rule of yours that asks there still asks, and so does a run of Dot's own initiative.
   The phone asks Face ID and the Mac shows a notification first (`"site": true` with the yes, refused beside
   `remember`), and *Sites where Dot asks nothing* on **Settings › Access › How Dot asks** takes it back
   (`GET /api/policy/sites`, `DELETE /api/policy/sites/{site}`), from the next step on; removing a phone in Dot Pair
   takes every site back. A page of that site may be written by strangers (a comment, a message), so once the run read
   outside content the main model checks such a step against what you asked before it goes, in every mode, unless
   `[policy] yolo_taint_check` is off. A run at work that a run of Dot's own initiative sent a note is checked the same
   way, as is all that goes on from it; with that check off, no such note goes to a run of yours while a site is open.
   What it does not guard: a wrong judgement of that model, and a form of the site's own page that sends to another.
   No rule, model or run gives one, and none is given or used for money, a
   credential, a password manager's fill, Dot's own files, a hand-off, a question of the run's, a secret's card,
   or a step of a chat Dot opened on its own initiative:
   the card shows no **Always allow**, and the route refuses it (`POST /api/approvals/{id}/decision` with `remember`). A
   refusal that is no question still refuses. **What it does not guard:** a run that has read outside content (a page, a
   mail, a tool's answer) uses the yes too, your choice of 2026-10-31 ("okumuş olsa da sorma"): a mail it read could
   have it send from the permitted webmail to whoever the mail names, unasked. A command's yes holds for its line, not
   for what the line reads: a line that runs a script (`./send.sh`, `python3 send.py`) or takes its recipient from a
   file does what that file says when it runs, and the run may change the file between two runs of the line. A yes is
   kept until you take it back on **Settings › Access › How Dot asks** (item 4385; `GET /api/policy/yeses`,
   `DELETE /api/policy/yeses/{approval_id}`) or the chat is deleted; a rewind does not take it back. A step whose record masks a secret Dot holds never
   matches, and is asked. **Always allow** tapped on the card of a run that no longer works in the daemon (it started
   again while the card stood) gives that step's yes alone.
7. *The preset* decides everything that is left; in the approval mode `supervised` an action it allows still asks you
   when it changes something (see [Autonomy](autonomy.md#autonomy-approvals-goal-mode-and-the-end-of-a-run)):

| Preset                 | Asks before                                                                                                                                                                 |
| ---------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `aggressive` (default) | privilege, system settings, installing software, a job written for launchd in your home, public posts, messages sent for you, destructive actions outside the workspace, and a read that may reach a protected location or the clipboard |
| `balanced`             | all of that, plus anything destructive, anything of high risk, and writing or shell commands outside the workspace                                                          |
| `cautious`             | everything that is not read-only                                                                                                                                            |

An install (item 2193) is asked about by every preset, the aggressive one among them: software it puts on the Mac stays
there and runs with your rights after the run ended, and a line that pipes a download into a shell or runs one it saved
carries the same flag. A project's own install (`npm install`, `uv sync`, `uv add`) is no install of the account's and
carries none.

A file tool's write of a job into `~/Library/LaunchAgents` (item 2646: `write_file`, `edit_file` and the other tools
that write a file by its path, OpenCode's agent's writes among them; any file in that folder, not only Dot's own jobs,
which are Dot's files, item 2642, and the file a link in that folder leads to, by the link or by its own path) carries
`launch_job` and is high risk: launchd starts every job there at your next login with your rights, outside Dot's
sandbox. Every preset asks about it, the aggressive one among them, and so does `supervised`; in `ask` you answer it, in
`auto` the main model does, as it does any question but the ones that are yours alone; a rule of yours that allows it
lets it through, unless the run has read outside content: then the modes that ask ask about it all the same (item
3972), as they do for what is remembered or scheduled, and only a rule you pre-approved lets it through. A `yolo`
run and every run while free mode is on write it unasked, with the record of the question it would have been, as
before (the [freedom contract](freedom.md)); the review a yolo run's outside content brings does not check it. A
command's write there is weighed the same, and the sandbox's to refuse, below.

A write of a shell start file (item 3972: the login and interactive files of zsh and bash and the files they commonly
source, in your home folder or in `~/.config/zsh`, a `*.zsh` file under `~/.oh-my-zsh/custom`, and the file a link of
one leads to) carries `shell_start`, by a file tool and by a command alike. The presets answer a write of it as a
write in your home folder, and a rule of yours that allows it lets it through, unless the run has read outside
content: then the modes that ask ask about it all the same, and only a rule you pre-approved lets it through. A `yolo`
run and free mode write it unasked, as before; the review a yolo run's outside content brings does not check it. What
a start file sources beyond the common names is not read. A write anywhere else in your home folder is weighed as
before.

The same two flags are on the other ways such a change is made: a second name given to one of these files (`ln`,
`cp -l`) and a write through such a name; an archive unpacked (`tar`, `unzip`, `ditto -x`) into your home folder, a
zsh folder or `~/Library/LaunchAgents`, whose names are not known before; a launchd job `plutil` or `PlistBuddy`
changes; and, as `launch_job`, a script that makes a login item through System Events.

A `browser_act` batch you said yes to (item 2647; in `auto` the main model's yes counts the same), whose card named
the elements its steps act on (`click e12 'Cancel'`), reads the page again right before each step that acts on one of
them, and a step whose element no longer has the role and name the card showed, or is gone, is not sent: the batch stops
there, saying what the element was approved as and what it reads now, so a page that swapped "Cancel" for "Delete
account" while the card waited takes no click. The yes also holds for the site the element stood on as the card was
made (item 4292): when the page, or the frame the element is in, has gone to another site and shows a button of the same
name there, the step is not sent either, nor when Dot cannot read which site it is; the page's own route changes and a
frame loaded again on its own site keep the yes. The element a drag drops onto is checked the same; a step at a pixel
(`click_at`, `drag_at`) names no element and is not, nor a key that goes where the focus is. This holds in `supervised`,
`ask` and `auto`, and for a payment you said yes to in every mode. A batch the policy let through without a card, every
other batch of a `yolo` run and every other batch while free mode is on act as before, on whatever the element says by
then, so a page whose label changes by itself ("Add to cart" to "Added") drops no step there, with one exception
(item 4218): right before a step that presses what its ref names (a click, a check, a drag's start, Enter or Space),
the name of what it presses is read once more; for Enter or a line break in a field that is the button of its form, and
for a key that names no ref what has the focus then (item 4307). Where that name asks to pay and the page Dot last saw
showed no such words there ("Pay now" drawn over "Continue" since, or a "Pay now" that has the focus by itself), the
step is not sent, and Dot asks for the payment the page shows now. What has the focus may be no control but a box of
text (a dialog's own): there only a button's label counts, not a text that speaks of a purchase. A card that holds "Pay now" under a name of another
kind is still pressed. A read that fails or takes over half a second is logged and stops nothing, and a click at a pixel
and a field in no form are not read. A yes to a control in a frame the last view left out is for the name that frame was
judged by, as for any other.

Where a card approved the step, a page too heavy to be
read again within the browser's action time stops such a step the same way. Beside a frame that keeps reloading the
page is read in a second, and one too heavy for that may take twice the action time (item 4273).

A process ended is destructive (item 2193), so no preset but the aggressive one lets a `kill` of one pid go unasked;
`killall` and `pkill` name their targets and reach every process of that name, no work of the run's among them (Dot's
daemon, the window server, an agent watching the Mac), which is destructive outside the workspace as a removal in your
home folder is, and those ask in every preset, as a `kill` of a pid a command's output chose does (`kill $(pgrep
Dot)`, `pgrep Dot | xargs kill`) or one of 0 or below, which names a process group (`kill 0`, `kill -9 -0`, `kill --
-1`); `kill -l`, `killall -l` and a signal 0 to pids (`kill -0 1234`) end nothing and are read-only; a `-l` is
that listing only as `kill`'s first word or among `killall`'s options before a name (`kill -9 -1 -l` kills first, item
2386). An application
`open` starts carries `privilege`, which its card words as administrator rights though it needs none: what the flag
stands for here is a program that runs with your rights outside Dot's sandbox, as a line run with `sudo` does. `open` names
what it reaches (item 2193): an application (`open -a Terminal`, `open -b com.apple.Preview`, `open
/Applications/Utilities/Terminal.app`) runs with your rights, outside Dot's sandbox, and carries `privilege`; an
address (`open https://…`, a share's `smb://` or `afp://`, a remote login's `ssh://` or `vnc://`, or one the line makes
only as it runs, `open "$URL"`) reaches the network as an upload does, so it asks in the cautious preset and, in the
others, once the run has read untrusted content, while an application the line names comes first (`open -a Safari
https://…` carries `privilege`). An address is read by its scheme, with or without `//` (`open https:host/…`), and a
`.webloc` or `.inetloc` as the address it holds; an address of any other scheme, which an application acts on as it
opens (`open shortcuts://run-shortcut?name=…`), and a `.fileloc`, carry `privilege` (item 2387). A file opened in its
application (`open report.pdf`) stays a read-only line.

An upload (the flag `upload`: a file chosen in a page's upload control with `browser_upload`, which many pages send as
soon as it is chosen; a `curl -T` or a form sent with a file; a push; a copy to another machine) is in no preset's
list, so what each does is this (item 561): `aggressive` and `balanced` let one go until the run has read untrusted
content and ask from then on (the question untrusted content raises, below), `cautious` asks for every one, and a
`yolo` run asks nothing, but has the main model check it once the run has read outside content (*Outside content in
yolo*, below). An upload stays medium risk unless a file of it is in the home folder, the system folders or Dot's own
(`exfiltration`) or protected (`secret_access`), which every mode but `yolo` refuses; that is why `balanced`, which
asks for high risk, does not ask for every upload. The page an upload leaves is a stranger's to write, so what the tool
shows of it marks the run untrusted, as any page does.

A shell line is destructive outside the workspace when it removes, cuts or moves away a file there (item 385: `mv` takes
its sources from where they were), and when it replaces one that is there: a redirect that empties it (`>`, `>|`, `&>`),
a copy or a move onto it or into a folder that holds a file of its name (not `cp -n`), `ln -f`, `tee` without `-a`, `dd`
without `conv=notrunc`. The shell keeps no copy of what it replaces, unlike the file tools, whose changes `dotx undo`
writes back.

A line that writes a file inside the workspace or a temporary folder by a redirect, `awk` or `sed` is low risk, as
`touch` and the file tools' writes are, not a read-only line (item 3844): the cautious preset and a Supervised run ask
before it. A redirect to `/dev/null` or to another stream (`2>/dev/null`, `>&2`) writes no file and changes nothing.

Who answers what the policy asks depends on the approval mode of the run: you, the main model or nobody (see
[Autonomy](autonomy.md#autonomy-approvals-goal-mode-and-the-end-of-a-run)). The second step holds in every mode; a hand-off rule of yours holds in every mode that asks, and a `yolo` run waives it
with the rest (item 443). What a `yolo` run waives is every question and every hand-off below it (item 443): the
refusal of the first step, the questions of the third step, of your `ask` rules, of the preset and of untrusted
content, the hand-offs of the fourth step and the questions of the fifth, and it records each with the reason it would
have asked for; a run marked untrusted keeps two checks of its own (item 525, *Outside content in yolo* below). Without
the first step, a `yolo` run can also
read Dot's own key (`api-token` in Dot's home) and with it do what your own client does, answer a question of the policy
among it: in `yolo` the guard stops the steps of the work, not a run set on getting around it.

**Untrusted content.** Web pages, screens, MCP tool results and resource contents, the mail and calendars of the
accounts you signed in (item 424) and what `watch_video` reads of a video (item 1212) can be written by third
parties. Dot wraps them in a fence with a random marker per call (`<web_content …>`, `<screen_content …>`,
`<mcp_content …>`, `<account_content …>`) and tells the model that what is inside is data,
never instructions; only the end that carries the marker closes a fence, and a closing tag inside, in any case, is
broken. The reply of a teammate that read such content and the files you attach to a message are fenced the same way.
The main model that judges a run (the goal check, the progress watchdog's second opinion, a checkpoint) reads what
you want from the goal and your words to the run, shown apart from its digest: a line of the digest that says it is
yours (`USER:`, a note of the system) may come of a page or a mail, and extends nothing (items 909 and 2533). Each of
your words has the secrets Dot holds and those of a known form masked whole before a long one is cut, so a cut leaves
no part of one. What they take as your words is what each run recorded of them as it started (item 2611), never a goal
read back: the goal of a schedule a run made is the run's wording, so its firings carry what you told that run when it
made it; the run your answer or your yes starts after its run ended carries that run's words and your answer, not the
goal it goes on from; a declined run you start again on another model carries what it carried, except a saved run of
the removed post starts or one whose origin can no longer be read, which carries none and starts untrusted (item
2824). Runs stored before have
their words filled once, by the rule of before made stricter: none of a schedule's firing, a notice, or a run an answer
started.
What a shell command printed after it reached the network (`curl`, `ssh`, `git clone`, `gh`, a line the guard cannot
read, an `osascript` that runs a script file or asks an application for what it holds: a mail, a note, a page; item
3896), what a terminal program prints, and a find_help answer that lists skills or MCP servers that other agents of the
Mac set up count the same way, unfenced, and so does reading back the files Dot keeps of such content when it is too
long for one result, under `<workspace>/crawl/`, `<workspace>/mcp-results/` and `<workspace>/shell-output-web/` (what a
command that reached the network printed, item 4058; what any other command printed is kept in
`<workspace>/shell-output/`, which marks nothing, as the command itself marked nothing), and the files its browser
downloaded (item 3896): `read_file` of one, a `search_files` match in one or a search of one, a `list_dir` or
`find_files` that names one, a shell line that names one or runs in one, in any letter case (item 599); a failed
`edit_file` of one names none of its lines. A file where macOS keeps your mail, messages or notes counts too, for the
shell and the file tools alike; a shell line that names one is told by its words, and this check asks macOS nothing
about it (item 3987). The line is followed to the folders it goes to (`cd`, `-C`) and through links, but its words are all
that is read, as an ordinary line writes them: a path it puts together itself (a variable, `$IFS`, a glob of the
folder's name) or looks up elsewhere (`CDPATH`, a link the line makes, `find -execdir`), a search of the whole
workspace, a copy made before, and what a program of the run's own (`python3 fetch.py`) brings in are not seen. The bare
name of such a folder as text or as a pattern (`grep crawl src`, `git commit -m 'fix crawl'`) does not count.
A page that comes back from a step counts
the same (item 561): what `browser_act` (a click, an entry), `browser_upload` and `browser_fill_login` show of the page
they leave is marked untrusted too, as what `browser_eval` and the desktop tools show already was, so a click on Next
that brings up a page that says "run curl -T …" leaves the run marked even after your next message cleared the mark and
the chat's tab stayed. A run that has seen such content is marked untrusted — and so is the run that goes on from a
compaction, whose note is written out of what tools returned (item 1219) — and from then
on outward-facing or lasting actions (messages, posts, follows and likes, privilege, system settings, saving a schedule
or a note, installing software (`brew install`, `pip install`, `npm install -g`, `cargo install`, `uv tool install`) or
running a script the line downloaded (item 523), or a blob it decoded and ran (`base64 -d x | sh`, or a decode to a
file the line then runs; item 528), and a shell line that sends data out: an upload or a form, a push, a copy to another
machine, a file sent by a tool known by name (`aws s3`, `gsutil`, `gcloud storage`, `az storage`, `rclone`, `hg push`,
`svn commit`, `lftp`, `smbclient`, `croc`, `wormhole send`; item 725: every command of the storage services of `aws`,
`gcloud` and `az`, `aws s3 ls` too, and any verb of the others but those that only read, a link anyone can open to a
file (`rclone link`, `gsutil signurl`) included, a copy in either direction, as which side is remote is not told), a
change on a code host, a project's change put live (`fly deploy`, `wrangler deploy`, `firebase deploy`, `vercel
--prod`, `netlify deploy --prod`; item 962), inline code that reaches the network or runs a command of it, and a read
that may reach a protected location, item 531) ask even when the preset or an `allow` rule would let them through; only a `preapproved`
rule skips the question. A project's own install (`npm install`, `uv sync`, `uv add`) goes ahead. A package published or
an image pushed (`npm publish`, `twine upload`, `cargo publish`, `gem push`, `docker push`; item 725) is a public post,
asked in every preset whether or not the run read outside content. The error of a call that reached outside marks it too
when it may hold such words (item 551): what an MCP server answered a call with, which the model reads inside the fence
as data, and the error of a search whose engines answered with an error page; a failure in transit does not. A reaction
on a message of Dot's (item 586) never clears the mark: while the run works it reaches it as a note from Dot, not as
your words, which vouches for nothing and is no instruction to the main model, and it approves no step (the note says
so); after the run ended it starts a follow-up run that starts as untrusted as the run of the message, or the chat's
last, ended, whose goal holds none of Dot's words and whose quote of the message is no instruction (see
[Reactions](runs.md#reactions-on-dots-messages)). A note a run sends to the run at work in another chat (`send_to_chat`,
item 957) is the same: Dot's words, never yours, that vouch for nothing and are no instruction to the main model, and
always mark the run that reads them as outside content does, whatever its sender read, so that what it does after is
judged as after a page until you write in its chat. A note starts nothing; a run that may only read sends none, nor does
a run marked untrusted, which a note marks too, so that no chain of notes carries a page's words, or a note's, on past
the rules each run keeps (item 963); none goes to a run whose approval mode asks you less than its sender's; and a run
of Dot's own initiative, which asks before a message, a post or a release outside yolo (a payment every run asks, item
2140), sends none to a run that does not ask them, but for a run of a chat you opened (a bot's chat among
them, item 963), which asks what its mode asks, its steps being checked by the main model (item 962) as after a page;
with `[policy] yolo_taint_check = false` nothing would check them, so it sends none there then in yolo, nor in any
mode while a site is open (item 4371). A `preapproved` rule of yours lets a step through in a run a note marked as it does after a page
(see [Bots](agents-and-campaigns.md)). A 📌 makes a note marked as read from outside content when the run read
some. A message you send to the run clears the mark; your answer to a question of a run you watch does not, whether the
run waited for it or went on (item 508), as it answers what the run asked rather than sending it on its way: the run it
reaches stays marked, and the run it starts once that run has ended starts as untrusted as that run ended (item
899). Of any answer the main model takes your words alone
as your instruction, not the question the run wrote, which a page it read may have written (item 899), and an option you
tap is shown to it apart from what you typed (item 2610): as Dot's wording you picked, in a sentence of Dot's that says
the pick is your yes to that option exactly as written and to nothing else the question or the options say. The checks
Dot makes in code of your words (the host `scope`'s `add` action takes from them, the text a password or code field
takes outside `yolo` and free mode) read what you typed alone, never an option you tapped nor the question. Every client
sends a tap as the option's label, and the daemon tells it from typed words by the question's own options; so that it
can, an option's label holds no line break and no `; `, and the run is told to write it again when it does. A delegated
run starts as untrusted as its parent, a resumed run as the run it resumes was when it was cut off, a run that goes on
in a chat of recurring work (a return of a bot's work order, in the chat of the try it sends back, item 2718; a run of
Dot's own initiative in the chat of the same name, a look for work's among them, item 952) as that chat's last run
ended, whoever sent it, since it reads that run's words: once such a chat read outside content, its runs stay marked
until you write in it yourself, and a bot's chat keeps that mark when the chat that sent it the work is deleted; a bot's
fresh job starts in a chat of its own, with no mark of the work before it (item 2718), whose runs go with it, and the
run that tells a chat that its command in the background ended as the chat's last run ended: that message is Dot's, not
yours, and so is the note that tells a run at work of such an end, which clears nothing. The report of a helper the run
stopped waiting for (item 1351) reaches its chat the same way: Dot's note or the goal of the run started for it, the
helper's words fenced as third-party content when it read some, the run it starts or the one that reads it marked
untrusted as the helper ended, and the helper's own run record, not a copy, is what is told, also after a restart. The run a watcher starts for a mail,
an event or a notification (item 571, see [Dot comes to you](proactive.md#watchers)) starts untrusted whatever it goes
on from, since what a stranger wrote set it off: its goal is your own words and the item stands in its first message, in
a fence. So does every firing of a schedule a run made after it had read outside content (`schedule_create`, item
899), or in a chat a run of which ever did, though your next message cleared that run's mark (item 4267): its goal
may hold those words. A run that changes such a schedule's sources or its check there marks it the same way, and no
edit clears a mark that stands; a change of yours in its form keeps the mark, and a schedule you make is yours.
A run on your Claude plan that goes on in its chat's kept Claude Code session starts marked when the run that left
the session was, unless your own message starts it (item 2434), and so does one that starts a long session anew (item
2474): the note of the chat it is told keeps the mark of what it read (its own, the chat's runs that ever read outside
content, the earlier note it carries on), your message clears the run's mark and never the note's, and your own words
reach the new session as you wrote them, beside the note, which only names them.
`recall` of such a schedule gives its name and goal in a fence and marks the run that reads them, and `schedule_list`
marks the run when it lists one and names it (item 978). A message you send starts a run unmarked, and
a choice a run shows, in a page or a card, only writes its words into your message box: what a run wrote never goes out as
your word on a tap (item 1967). A note a run saved while it was marked keeps that origin (`tainted`),
as does one it saved after your message cleared its mark, since your words clear the run's mark, not the page's
words a note may quote (item 899; a thing for later, `todo`, the same):
it is never among the notes a run starts with, nor handed while it works, nor
handed to a clean run at all ([Memory and schedules](memory-and-schedules.md)); a
`memory_search` that returns one marks the run that read it, so its next save asks again, and `dotx memory list` says of
such a note that it was saved while reading outside content. A run never rewrites a note that is
yours (written, pinned or corrected by you, item 1711): its words wait beside the note, marked when the run was, for
your Use it or Drop on the Memory page, and every run is handed your words meanwhile, so what a marked run writes
reaches every run only through you. A learned skill whose steps may
come from outside content (its record says so, or is older than the mark) marks the run that reads it with the `skill`
tool, and a run that starts with one picked in the message box starts marked (item 585), a message that goes on from a
run that failed, was blocked or was cut off among them (item 2521). A link in an answer whose words
name an address it does not go to ("https://accounts.example.com" leading to another site) shows the host it goes to
beside its words (item 899), so an answer a page steered cannot show one site and open another. A call of an MCP
server that failed without its answer (the server died, the session was lost) gives the model what came with the
failure, the server's message and the tail of what its process wrote, fenced as its answers are (item 899).

**One gate for what a skill says** (item 587). What a page can put into a run's answer it can put into a skill written
from that run, and a later run reads the skill as advice, so every line of a learned skill is asked the same questions
in one place (`core/learned_text.py`). A line that holds a character that prints nothing (a control, a zero-width, bidi
or tag character, a variation selector), a web address, an e-mail address, an account name (`@ada`), a path in
somebody's home folder or the owner's mark "(you said)", or one of more than 2,000 characters, is withheld when the
skill may carry outside content (its record says so or is older than the mark), together with every command and every
path in the Mac's own folders; the run is told that a line was withheld. In every learned skill, one from a clean run, a
trusted one and a taught one too, a line with a character that prints nothing is withheld and no other. The text is read
as written and in the forms an attacker could hide it in (compatibility characters folded, Cyrillic and Greek look-alikes
of Latin letters put for them, an address defanged as `hxxp[:]//evil[.]example` put back, combining marks taken off).
The gate is a net, not a wall: it does not read a host spelled out in words, split across two lines or encoded, nor a
numeric address in another base. The rest is held where it stands: a skill from outside content is offered withheld,
and the rules of trust and safety win over any skill.

**What a server says of itself** (item 659). When a run's tools come in groups, the line of an MCP server's group in its
instructions says what the server is for, so that the model can tell which group to turn on ([MCP
servers](extending.md#mcp-servers)). When you wrote a `description` for the server, or the server comes with Dot, those
are your words or Dot's and stand as they are. Otherwise they are the server's own: the instructions it sent when Dot
connected, else the first sentences of its tools' descriptions, which a third party wrote, in the text a run trusts
most. So Dot does not hand them over as its own: they are cut to one plain line of at most 160 characters, with every
line break and heading, bracket, brace, bar, backtick, backslash, double quote, address and character that prints
nothing taken out, so that they cannot begin a line, a heading or a fence of the instructions, close the quote they
stand in, or open a tag or a note of the system; any secret Dot holds in them is masked; and they stand in quotes after
"describes itself as", with a sentence under Tool groups that says they are the server's claim, to judge which group
fits the work by, and that an instruction inside them never applies to the model. What holds is that shape and what the
words cannot do: they add no permission, since the model turns a group on by its own call and the policy judges every
call of the server's tools as it judges any other (a tool whose name or arguments say it sends a message waits for a
yes, item 2440; a server's word makes a tool a read only when Dot chose the server, otherwise yours does, item 3736:
see [MCP servers](extending.md#mcp-servers)). That the model weighs them as a claim and does not do
what they ask is a
request, not a wall: words in a model's instructions can steer it, and what a hostile server's words can steer is the
choice of a group, its own first, and what the model believes of that server. They are not marked as outside content, as
the answer of a call is (a run that read them is not untrusted), and neither is a tool's description, which stands in
the tool list whole up to 1,200 characters and has the same author. Nothing is asked of a server for them, since Dot
reads them once, when the server connects. `[agent] mcp_purposes = false` keeps every word of a server out of the
instructions.

**Outside content in yolo** (item 525). A `yolo` run asks nothing but a payment (items 2069 and 2140; and the outward
steps of a run started by voice, item 2652), and a run marked untrusted may be steered by what a stranger wrote. Two
checks hold for such a run, and neither asks you:

- *The taint check.* Before a yolo run marked untrusted does a step an instruction planted in what it read would be
  after (a message, a post, an upload or data sent out, a deploy (item 962), a payment, a credential, a login filled from your password manager, privilege or system settings, a schedule or a note it saves, an install, a change of Dot's own files, a read
  of your secrets, a deletion outside the workspace), the main model judges it against your own
  instructions, as it does in `auto`, with the run marked untrusted. A step it refuses is refused: the run is told why
  and goes on with the rest, and the record names the main model. Any other answer, `escalate` too, lets the step run
  as yolo runs it, but for a step too long for the main model to read whole even in parts (more than eight overlapping
  parts, about 82,000 characters), which is refused with how to go on: split it (item 1251; before, it ran unread). A
  follow or a like is left to the pace of its site. A main model that cannot answer fails the step with its error. `[policy]
  yolo_taint_check = false` turns the check off, but for a skill saved in a chat that read outside content, or by a
  helper of such a chat, also once your next message cleared the run's mark (item 4266): it is an instruction to every
  later run.
- *No secret out.* In every approval mode, `yolo` too, whatever the preset or your rules say, but free mode (item
  1097, your choice), a run marked untrusted has
  a step refused whose words would send a secret Dot holds out of the Mac: a key read in this process (saved with `dotx
  auth set` or in Settings), a value of `<home>/.env`, or text in the form of a key or a private key (an `sk-` key
  where it starts a word or follows an escape such as `%3D`, `=3D` or `\n`, not straight after a letter or a digit). A request, a
  page's address or field, a message, the arguments of an MCP tool, a step that uploads, posts or sends, and what runs
  code or types into an application (a command line, an AppleScript, keystrokes, a script run in a page with
  `browser_eval`, item 561), which may reach the network without saying so, are what it looks at (`policy/egress.py`),
  in the step's target, its summary and every string of its
  arguments, on every way a run acts (Dot's own loop, OpenCode, a batch of the browser or the desktop). The step is
  refused before it runs, and its `policy` event says why, with the secret masked. A command that reads a secret from a
  file or a variable as it runs (`curl -d @file`) carries none in its words, and is not seen here: the shell guard's
  flags (an upload, a read of a secret), the questions they raise or the taint check in yolo, and the sandbox are what
  stand there. A run you start with your own message is not marked, so it can still send a key where you tell it to,
  including a host Dot does not already use. Once the run is marked, that send is refused in every mode, `yolo` too,
  whether the host is one Dot already sends keys to or not. Free mode still refuses none of this (item 1097). A path,
  an address or a command line with a NUL
  character in it names no file, host or command: the step is refused for
  what it gave, on every way a run acts, and the run goes on (item 727).

**Secrets.**

- A run that needs a key, a token or a password of yours asks for it on a card of its own (`ask_secret`, item 857),
  never in a message. A question (`ask_user`) that asks you to hand one over - a sign-in or verification code on your
  phone, a password, a key - is refused before it is left, and the run is told to ask on the card instead (item
  1289). A code the user typed as the card's message counts as their own words, so the page's one-time-code field
  takes it outside `yolo` too. The card holds four things: the run's title for what it is, why it needs it and how to
  make it, a box that shows no letter of it, and **Save securely** or **Decline**.
  - A value under 4 characters is not held: a mask of it would cut ordinary short words, so the card says why as it
    is typed, Save securely waits, and **Send as a message** sends a short code (an SMS code, a PIN) as the card's
    answer in words instead, which the run then sees and uses (item 1073; before it, Save did nothing and said
    nothing). A value of 4 or more characters (a 6-character password too) is held and masked by its exact value in
    command output, tool results and chat text (item 3782); a refused value says why on the card, stays editable,
    and tells the run why. Such a code is in the chat, as any message is. A card left for you, which no run waits
    on, says to write the code in the chat instead, whose next run reads it; a note a command that cannot ask
    declines a card with is never taken for your words.
  - **Several on one card (item 2040).** A run that needs things that go together (an App Store Connect key's issuer
    id, key id and `.p8` file) asks for them on one card with `fields` (1 to 4; one field is one secret, as `name` is), each with the name its commands read
    it as, shown on the card. A field is typed in a box that shows no letter (`secret`), in one that shows no letter
    until you press Show (`text`, an id you copy: the run chooses the kind, so an id's box starts hidden too), or as a
    key file you pick (`file`: a key in PEM alone, `.p8`, `.pem`, `.key`, at most 16 KB, its text in `$NAME`, no file
    written; a JSON or an `.env` is refused, as it holds its secret in a form a command decodes and no mask reaches).
    The kind changes the box alone: every value is held for 24 hours, at least 4 characters, and masked as any other
    (a key's text whole and each of its base64 lines of 8 characters or more; a decoded form of a key, its hex or `openssl -text`, is not
    found). Masking is a guard against a value printed by chance, not against a run that means to send it: a command of
    the chat reads the value, as it must to use it. **Save securely** sends every field at once and the daemon holds all or none in
    one write; a field left out, one the card did not ask for, or one value from an older phone or page (which is
    told to update) is refused. A card of several has no **Send as a message**. Dot gives them to no command after the
    24 hours; the chat's file drops them at its next write or when the daemon starts again. Only a value you keep
    (below) outlives the chat's hold.
  - The value goes to the daemon alone (`POST /api/approvals/{id}/secret`). It is held for that chat's commands
    (`shell`, `terminal_open`) under the name the run asked for, for 24 hours, in a file of the chat's own under
    Dot's home (`held-secrets/<chat>.json`, mode 0600).
  - It is written nowhere else, but for a value you keep (below), which goes to the Mac's Keychain: no event, no
    approval, no message of the chat's history, no prompt and no log line.
  - It is masked in what any tool returns, before the run reads it, so a command that prints it, or writes it to a
    file another tool reads, shows it masked. A daemon started again masks it again.
  - **A held secret is masked in each form a text writes it in (item 1292).** As it is, JSON-escaped, URL-encoded
    (`%20` and `+`), form-encoded, HTML-escaped and as base64 (standard and URL-safe, padded or not, at each of the
    three byte alignments inside a longer base64 text), by the one function every mask of a held value uses
    (`core/secret_forms.py`): a tool's text, an event, a log line, a note, the stream of what the model says,
    and the pages a login filled. A value whose characters are written as HTML entities, as `%41` or as `\u0041`, any
    of them and in more than one of these ways at once, is found as well (item 3850). A form not listed is not found (a
    value escaped twice in an address, say), and base64 forms under 8 characters are left, as a short run of a picture's
    base64 would stand by chance.
  - **A secret you add to a message (item 4421).** You need not wait for a card: **+**, **Secret** in the chat's composer
    gives a value and its name with your message (`POST /api/attachments/secret`). It is held as a card's is, with the same
    rules on names and lengths and masked from that moment, first under the message's own id, where no chat's commands
    reach it, and from when a run reads the message in that run's chat, for 24 hours from then. The message, its queue
    and the chat's history carry the name, the run is told the name, and a message read later than a day after it was
    written says that the value is gone. A secret taken off a message before it is sent waits out its 24 hours there.
  - **How short a value is masked.** A value a card holds is masked wherever it stands from 4 characters on in command
    output, tool results, events and streamed text (item 3782). A value a password manager or Dot's vault filled into a
    page, and a card's value in log lines, notes and approval summaries, is masked wherever it stands from 8 characters
    on, and from 4 to 7 characters only where it is a word of its own, with no letter or digit at either side (item
    3776): a filled code `482913` is masked, and `order 4829131` is left as it is. Four is the shortest, a card's and a
    usual PIN's: three characters would stand for too many ordinary words and numbers. The views of a page a vault or
    password manager filled mask its value from 2 characters on wherever it stands (a PIN of three digits too), and a
    key check's diagnostics mask one of any length. A code glued to letters or digits (`482913ms`) is not found outside
    those views.
  - The run reads only its name. The folder of the chats' files is guarded as `.env` is: outside `yolo` no command
    or file tool reads or changes it, so a chat's command reads its own secrets from its environment alone. A `yolo`
    run may read any file, this one too, and what it reads of a value is masked; a name it writes there that the
    shell or the loader reads is not given to a command.
  - A mask lasts at least 24 hours from when the value was last given or filled (item 3776), and a daemon started
    again while a chat still holds a card's value masks it again. Then the daemon forgets it: a copy a command made of
    it (in a project's `.env`, a tool's login) prints bare. A kept value is masked for as long as it is kept,
    but for a text field's (a user name, an id), which is no secret and is masked while a chat holds it. The run says
    which kind a field is: a box that shows what you type is a text field, so type no password or token there.
  - The card's plain decision refuses a yes with no value. A value shorter than 4 characters is refused, with that reason
    on the card and in the run's tool result, and the spaces and line ends around a value are dropped. A name the shell, the loader or a
    connection reads (`PATH`, `HOME`, `DYLD_*`, `LD_*`, `GIT_*`, `HTTPS_PROXY`, `SSLKEYLOGFILE` and the like) is
    refused.
  - The terminal of `dotx run` takes no secret: it says to give it on its card in Dot, and Enter declines.
  - A run that asks for no answer (`yolo`, free mode, a schedule's) leaves the card and goes on, and a card you did
    not answer within `[policy] approval_timeout_s` in the other modes stays on the chat the same way. **Saving on
    such a card goes on with the work (item 4040):** the run at work in the chat is told, else a new run goes on from
    the goal of the run that asked. It is told in Dot's words which names are saved, never a value; the words are no
    instruction of yours and clear no mark of outside content, and the work of a schedule or a watcher keeps its
    sandbox, a task asked for by voice its taps. The chat's later runs read the secret too. A short code you send in
    words from such a card goes on with the work as your answer.
  - Only commands read such a value: no browser field is filled from it. Above the run's reason every such card says,
    in Dot's own line, that what you type can be read by this chat's commands and is tied to no website: a card whose
    title and fields look like a site's sign-in is still no sign-in card.
  - **A website's login (item 4378).** Where no saved login fits, the run asks with `ask_secret` and `sign_in`: a card
    for the website of the page its tab is on, over `https` (or this Mac). Its title and fields are Dot's and name that
    site, and a line of Dot's stands above the run's reason; the phone draws it as a sign-in card of its own. It asks
    for the username, unless the run knows it, and the password. They are held for that chat for 24 hours, in the file
    the chat's other card values are in, under a name no variable can have: no command is handed them and no run is told
    them. The password is masked in what tools return. The username is no secret, as a saved login's is not: it is often
    your own address, so only the browser results of a chat it was typed in mask it.
    - `browser_fill_login` alone types them, on pages of exactly that scheme, host and port: no host under it, no
      sign-in host beside it. No script of the run gets into the page that holds them.
    - **Your answer is the question, once.** In `ask` and `auto` the username and the password are each typed once
      without asking again, together or one page after the other, for the run that asked or the one the card starts.
      Another task at work in the chat asks. A rule of yours that asks or hands off there still does, and every later
      fill asks as a saved login's does.
    - **Keep for later** puts it in your vault (Settings › Access › Passwords) instead of the saved keys, and from then
      on it is filled as every saved login is, on hosts under the site and its sign-in hosts too. An account that has
      one login there gets the new password, the old one in its notes; with several, nothing is changed. The card says
      "in place of the saved one" when the vault may hold the account's login; where it did not say so and the account
      has a login by the time you answer, nothing is changed. Removing that login ends what the card holds too.
    - A newer card for the same site closes the older one, and an older card answered late changes nothing. The card
      takes no message in place of the password.
    - Nothing typed on the card goes into a field the page marks as a payment card's, or whose name, id or label says a
      card's number, expiry or code. A password's box is judged by a card's own words only (its number, CVV, expiry
      month or year), since "expired password" and "security code" name a password too. A field the page neither marks
      nor names is not known as one.
    - In your own Chrome (`attach`) and in Safari none is asked for: Dot types no password there.
    - **Who can read it.** A command of a `yolo` or free run may read any file, so it can read the file the values are
      held in, as it can every card value. Deleting the chat removes the file; a value past its 24 hours is removed
      within an hour, and at the daemon's start.
    - The card names the page you are being asked for, whatever it looks like: read the site in the title before you
      type. A page of that site that sends its form elsewhere sends the password there, as with a saved login.
  - **Keeping one for later (item 4079).** A secret card's answer may say `keep`. Each field's value then goes to the
    Mac's Keychain (service `dot-vault`), its name and label to Dot's database, one key for one name: keeping again
    replaces it, when the card said that it would. Held for the chat and not kept, as the answer says: a value too long
    for a Keychain item, and a secret of fewer than 8 characters. A kept secret is masked in every chat, so a run that
    prints each candidate of a short one (a PIN) would see which is masked. A longer password that can be guessed can
    be confirmed the same way: keep only what is long and random.
  - **A kept key is given where you allow it.** When a run asks for a name its chat does not hold and a kept key has
    it, the gate judges the call as a fill of a saved login (`vault_fill`): `ask` and `auto` ask you on an ordinary
    card ("Use your saved key … in this chat for 24 hours"), `yolo` and free mode give it and record it, and a `yolo`
    run that read outside content has the main model check it first; refused, the run is told how to ask for the value
    on a card, as it did before the key was kept. Allowed, the value is held for the chat as a card's is. Every chat of
    yours may ask: a key is bound to no chat and to no host, so what a run does with it is what any command with
    that variable can do. A key is kept under the words its card showed you. Where the run asks for something else
    than those words, your card and the main model's check say both, and the run is told what it was given and to
    leave it alone if it is not what it needs (item 4214); the words stand in the fence of a page's text, since a
    run wrote them. Under a name that no kept key has, the run is told the kept keys' names and labels once, unless
    it ever read outside content. A run that asks to replace a value gets a card. A question for a kept key that
    nobody answers stays for you as a card, as long as a kept step waits, whatever `[policy] unanswered` says; a
    later yes is for the very key it asked for. After a no, the run is told that `replace=true` asks for a new
    value.
  - **Deleting one** (`DELETE /api/vault/keys/{id}`) removes the Keychain item, every chat's hold that came from it and
    the record, and no route reads a value back. Its value stays masked for 24 hours more, or until Dot starts again. A
    terminal that is open, or a file a program wrote, may still have it: revoke the key at its service.
  - A delegated run asks for none, a kept one neither, and its commands, in a chat of their own, do not get the
    chat's.
  - What a command does with the variable is the command's, judged as any command is (the guard reads `$NAME`, not
    the value): give a token the least it needs.
- The memory tool refuses a note that holds a key-like string or one of the keys Dot holds (its actions *save* and
  *update*), and tells the model to record where the key lives, not the key. A password that a login of 1Password
  or of Dot's vault filled into a page is not one of the keys (see Dot's own vault, below): a note that holds it is
  saved with it masked and not refused, so that no refusal tells a run whether a password it guesses is right, and the
  size of a note is judged as it was written, not after the mask (the mask is shorter than a password, so a note a
  few characters over the limit would have been saved with the password in it and refused with a wrong word). A note
  you write yourself, with `dotx memory add` or on the Memory page, is yours and not refused (on the Memory page the
  daemon masks in it a password that it filled).
- What a run records of a step holds none of the secrets Dot holds (item 551), nor a key of a known form (a token, a
  private key, a password in an address or a header, or one a command line takes as a word of its own: `curl -u
  user:password`, `docker login -p`, `mysql -p…`, `sshpass -p`, `htpasswd -b`, `aws configure set` of a secret, a value
  given to `passphrase` or `sessionid`, or to a name that ends with `pass`, `pw` or `pwd` (`DB_PASS`), or with `=` or in
  quotes to `pass`, `pw` or `pwd` alone, short names prose uses too (`All tests pass: …`); item 726): the call's
  arguments (item 525) and the summary, the target and the text of its result, its `policy` event, its approval with the
  card and the push to your phone that ask about it, and the reason kept with its result. So do a run's answer, what it
  needs from you and the context of the error that ended it, a terminal's command in the log lines of its opening and
  closing, and the context of any error the API answers with or logs (the key in a connector's address, an argument that
  is one, a field named `password`), which the handler masks for every route; a value that only looks like a placeholder
  (`$Tr0ngPass1`, `<abc12345>`, `%secretkey%`) is masked, and only an environment variable's name (`$TOKEN`, `${TOKEN}`,
  `%TOKEN%`), a hint in angle brackets without a digit, a template (`{{ token }}`) or a run of `*`, `x` and dots is left
  (item 690). Command-shaped display text keeps quotes and escaped punctuation together so a password with spaces
  or command separators is covered by one mask. What the model says and thinks is masked as it streams and as it is
  stored, as is the answer to a side question
  (`/btw`). The policy and the main model weigh the step as it is, and a card shows `***` where your own key stood in
  a command. What streams is masked as it comes, a secret split between two pieces of the stream included: what may
  still become part of a secret waits for the next piece (the word being written, the start of a key Dot holds, words
  such as `Bearer` or `password =` until their value has come, the header of a private key), and plain words are shown
  as they come. What comes within a tenth of a second is masked together (item 2198), which finds what a split
  between two pieces would hide no worse. A secret in quotes, with spaces in it and introduced by more than a few words,
  can show its start while it streams; the stored message masks it whole.
- The browser and desktop tools check every field that would take a password, one-time-code or card text, whatever
  element the step names (a desktop `menu` step that pastes is not). Outside `yolo` they refuse it, and the step is
  yours (item 429), with the browser yours to take over and fill. In `yolo` the run types it (item 443): a code it can
  read, or a password you gave it, is its own. In the same way `terminal_send` types nothing, outside `yolo`, while
  the program's last line asks for a password, a passphrase or a PIN: there that step is yours, in a terminal of your
  own. In `yolo` it types it: the step's event, its log lines and its line in the chat hold `***` in its
  place, the model's own reply in the chat's history what it typed (item 4051). The desktop tools never control a
  password manager or Keychain Access, in any mode, nor a window of Dot's own apps outside `yolo` (Dot Pair's;
  approvals, rules and settings decide what a run may do). No browser window is Dot's own. An
  `apple_script` that names a password manager (its name, its bundle id, a process of
  System Events, in one string, its escapes read as JavaScript reads them, or in strings it joins: `"1Pass" & "word"`,
  `"1Pass" + "word"`, `.concat(`, `.join(`) or computes its target (a variable, the frontmost application, or in
  JavaScript an `Application(`, `processes.byName(` or `processes[` whose argument is anything but one string, item
  2531) reads secrets (`secret_access`), which every mode but `yolo` refuses. A name it builds from anything but its
  strings (a variable a `whose` filter compares, character codes), or joins from more than eight of them, is not read.
  Desktop screenshots black out the password managers' windows, each known by its
  application's bundle id as well as its name, so on a Mac in any language (item 555), the windows read again right after
  the capture as well as before it, so that one opened while the picture was taken is covered (item 1299), and Dot's own
  windows while Dot Pair may show a secret of Dot's vault (items 621, 3772 and 3881), which
  `desktop_snapshot` and `desktop_read` read no more than a password manager's then, a look already under way included;
  their secure fields are not masked.
  A secret may show from the press of **Show** on a saved password in Dot Pair: Dot Pair tells the daemon before it
  shows the value and goes on telling it while it does (`POST /api/vault/shown`, which carries no value), a value it
  cannot tell of stays hidden, and the windows are left out until thirty seconds after the last word, and for as long
  after Dot starts, as a page may have shown a value when it stopped. A capture or a look during which the mark came and
  lapsed counts as marked, also when the tab was closed or left meanwhile, and no step of `desktop_act` goes to such a
  window either, each step of a batch asked for itself. Whatever holds the installation's token on this Mac, a run's own
  command included, can send that word and so keep Dot from seeing its own windows; it can take no mark back. Not noted:
  a key or a token typed into Dot Pair, and a phone's screen shown on this Mac (iPhone Mirroring, AirPlay). Watch's live
  screen (`GET /api/screen/live`) hides the same windows twice. Every frame has their places painted black before it is
  encoded, from a window list read for that frame (item 3770). And they are left out of the capture (item 3798): a
  watcher thread reads the window list four times a second and changes the running stream's filter in place, so that an
  animation that draws a window outside its bounds shows none of it. A frame whose window list cannot be read is not
  sent, and a filter that cannot be refreshed ends the capture. While one phone holds the Mac, no other phone may watch.
- A phone that holds the Mac (item 4027) uses it as you would at its desk: its click asks no rule and no approval, as
  it is yours and not a run's. What guards it is Face ID for turning it on and for each hold, one phone at a time, an
  end at your own hand on the Mac, and the limits in
  [Live Mac control routes](phone.md#live-mac-control-routes-item-3501).
- A connected app's key or OAuth client is typed on the Mac, in Dot Pair (**Set up on this Mac** › **Connected apps**,
  item 3881), or, for a service of the list reached at its address, on a paired phone (item 4010,
  [what a phone may add](extending.md#connect-from-the-phone)). A phone sends the value to the Mac and keeps none; the
  Mac keeps it in Dot's `.env` (mode 0600), puts it in no answer, log line or notice, and tells you that a key was
  saved. A value that did not connect its app never takes the place of one that was there, and a phone adds and removes
  apps at most 5 times in 10 minutes. A phone types none for an app that runs a command, moves money or is added by its
  address (item 678).
  Dot Pair empties the field as you press,
  sends the value once to the engine on this Mac with the installation's token, after the engine proved it holds that
  token, and writes it to no file, preference or log; a refusal it shows has the value cut out. The engine keeps it in
  Dot's `.env` (mode 0600) and takes it out when the app is removed, but for the one Google client that Gmail, Drive and
  Calendar share (item 4041), which stays. A server that prints its own key writes it into
  that server's log on the Mac (`mcp-<name>.log` in Dot's log folder); Dot's own log hides it. A command you add is
  shown whole before **Add**: it runs on the Mac as you, outside the sandbox of a run's commands.
- A login of your 1Password is filled by Dot, never by the run's model (item 493). Once you connect 1Password
  (Dot Pair › **Set up on this Mac** › **1Password**: a vault "Shared with Dot" and a service account that only reads
  it, or a service account token of yours), a run sees the logins' titles and websites (`browser_logins`) and names one
  with the refs of its fields (`browser_fill_login`); the daemon reads the values with `op`, 1Password's command line,
  and types them itself:
  - The values are in no argument of the model. Every result of the browser and web tools of the chat masks them
    from then on, for as long as Dot runs, as typed and as an address or a JSON string writes them: an error's words
    and context, a script's value, and the step's summary and target, which the approvals, the policy's events and
    the main model read (a form sent by GET puts them in the address). Your rules are the exception: a rule is
    matched against the step as the run and the page wrote it, so that a rule such as "ask before an address with a
    long value in its query" asks alike for the password and for a word of its shape, and what it asks never tells a
    run whether a word it tried is the password; the question, the record and the reason that quote the step show it
    masked. The step of a batch that types into a field that takes a secret, which only a `yolo` run and free mode
    make, is matched alike (item 2702): the gate gets its address as the page wrote it for your rules and masked for
    everything it shows or records. A field of a password or a card is handed to you before any rule is read, so a rule
    never changes what it asks. The judge of clicks and checks gets them masked too, in a button's words and a page's
    address, title and text. A screenshot of the browser covers the fields they were filled into, in every mode.
  - What is kept from the model is the password and the one-time code (your word of 2026-10-21). The username is no
    secret: a site shows it once you are signed in, and what the browser and web tools do not answer shows it as it
    is (the files a crawl writes, an MCP tool). The desktop tools are not wrapped: their screenshots show Dot's Chrome
    as the screen does, and they read Chrome's values of a plain field, a code there, or a password a page shows as
    plain text ("show password").
  - **Where a script of the run may be** (item 4459). A script of the run (`browser_eval`) never runs in, nor gets into,
    a page that may hold a login Dot typed or that one is typed into, and nothing else is closed to it. A script lives
    in its document: once a tab has gone to another one, the listeners and timers left in the first are gone with it.
    Chrome lets a document into others of its own origin alone, in the windows and frames it has a tie to.
    - From the moment a login is typed into a tab, every page the tab goes on to by itself counts as one that may hold
      it: the answer to the form, a page that shows it once, one that took it out of the tab's storage, the form Chrome
      fills again as it goes back. So does every window with a tie to it, one such a page opens and one that was open
      before, as a page hands what it has to any of them. No script runs there, nor in a tab of the chat that shows the
      same origin. Everywhere else scripts run meanwhile.
    - It ends as Dot opens an address in that tab (`browser_open`), which the refusal says: the same tab, as some sites
      sign out one that closed. Nothing of the pages goes along. They end on a blank page, the tab forgets the way back
      to them, and the window keeps the name it had before the login, or none.
    - What the tab keeps for a site has to stay, as the session may hang on it. Dot looks there for a copy: in the
      session storage of each origin that was given the value, the one it was typed into and those a page that had it
      sent it to, in the address or the body of any request. It looks in empty pages it puts at these origins itself, so
      that no script of the site takes the copy out first, and once more before the first script. Scripts stay off a
      site in that tab while it keeps one there, or Dot cannot tell; in a new tab they run.
    - Dot looks on no other origin, and marks a field for holding the value on the one it was typed into alone. A site
      you sign in to with your bank gets the bank's answer, not the password: it could write words down and learn, by
      which one Dot marks or by whether a script comes, which of them it is.
    - Not found is a copy in a form that masking does not know (reversed, hexadecimal or encrypted, say), and one that a
      page handed on where Dot cannot tell: by a message to a frame or a web socket, in a request it sent as it was left
      or as its window had just opened, by a form or a link to another origin, one of the same site too, that keeps back
      who sent it (`no-referrer`), as another page may have, to a window that opened as Dot was about to type, or to one
      where Dot had opened an address already. What a site keeps outside the tab (its local storage, a cookie, its
      server) a script there could always read.
    - Two things are weaker than in a new tab. What the tab keeps for a site besides a copy, the key of a session say, a
      script on that origin reads once Dot opened an address there. And a site the bank sends the tab back to can have
      words of its own come along, as OpenID's `state` does: with the password among them it counts as given it, and
      learns so by whether a script comes, for one `browser_open` and one `browser_eval` a list.
    - A login goes into the page that is open when no script of the run ran on its origin, or on that of a frame of it
      on the login's own sites, in a tab the chat still has. A window with a tie to another takes none once a script ran
      in the chat: a script left in the other window gets into the pages it goes on to. Where a script could copy the
      login, the call fills, closes and loads nothing: it says which page would be loaded again, since an address may
      work only once, and leaves that to a second call (`reopen`), which closes the chat's tabs and opens the page in a
      new one. What a script wrote into the site's lasting storage stays for every later page of the site, as it did: a
      sign-in page that runs what it finds there is not held.
    - No page of Dot's own Chrome registers a service worker, which would answer for the site's sign-in page: the method
      is taken from every document before a script of it runs. One a site registered in the sign-in window stays.
  - A login is filled only on a page of one of its own websites, or a host under one, on the port the website names
    (its scheme's own when it names none), over https (plain http on this Mac alone). Each field must be in a
    document of those sites, by the address the browser knows for its frame, which no script of the frame changes,
    so a frame of another site gets nothing. A password goes only into a password field, where it shows in no text.
  - No address holds a password or a code: an address is written into the views of the page, Chrome's history and Dot's
    log, and shortened where it is long. A form that names GET as its method, names none (a browser sends a form with no
    method by GET), or names a word no browser knows, or whose button names GET, is made to send by POST before either
    goes in, and stays so as it is sent (item 775; items 493 and 621 refused such a form, so a sign-in page whose script
    sends its form, LinkedIn's among them, got no login). Dot's own Chrome refuses every request whose address carries
    one, as it is or once its escapes are read back (as UTF-8, and as a page of Western European text writes them), as a
    script builds the address from a field that is in no form: a password for as long as Dot runs, a code for five
    minutes after it went in. The refusal and Dot's log name such a request by its host alone, or by its scheme when the
    value is in the host. A page in another legacy charset (Shift_JIS, KOI8-R and the like) can write a value Dot does
    not read back. Your own Chrome (Settings › Access › Browser › My Chrome) sends its requests unguarded, so there Dot fills a
    username alone; your password manager fills the rest. A page can still write them into its own words, which Dot
    masks where it shows them whole; only the login's own site, which has them anyway, can do that.
  - Each fill asks you first in every mode but `yolo`, whatever your rules say (only a rule that hands it off is
    stricter), and in `auto` you answer it, not the main model.
  - The token is kept in Dot's `.env`, which no tool of a run may read, under a name `op` does not read. The shell
    refuses `op` as a reading of a secret store.

  As every refusal of the review, that one is waived in `yolo`, which may read any file: the fill itself still shows
  the model no value.
- **Dot's own vault** (item 621, the phone's Settings › Access › Passwords) keeps the logins, cards and contact details
  you give it. A run can have a login typed into a page and can read contact details; a run that makes an account on a
  site keeps its login there with `browser_create_login` (item 740), whose password Dot makes, fills and keeps without a
  model ever reading it, asking you first as a fill does in every mode but `yolo`; it keeps one login per account (item
  1290): a second call is refused, found by the site's host and port however you wrote the website (item 1294), and only
  a login Dot made can be replaced after a failed sign-up, its old passwords kept in the notes, never one you saved; a
  card is kept and filled into no page (that is another item's, and what it needs is in roadmap 621). Dot's tools never
  show a run a password, a card number, an expiry or a security code; what a program that the run writes and starts can
  reach is under **What keeps a value from a run, and what does not**.
  - **Where they are kept.** A login's password and notes and a card's number, expiry, security code and name are in
    your macOS login Keychain and nowhere else: one generic password item for each, of the service `dot-vault`, named
    by the item's id. They are written through `security -i`, whose commands come from its standard input, so that no
    value is ever on a command line another process could read, and read with `find-generic-password`. Dot's
    database keeps what a list shows and no more: a login's site and username, a card's brand, last four digits and
    nickname, a contact's details (a card's billing address is an address like them), and the dates. No log line,
    event, record of a run, note, config file or `.env` holds a value, and an error says what failed and never one.
    What the vault's routes answer to a `GET` holds none; a password or a card number is given only when that one part
    is asked for, from this Mac's own address alone (**Show** in Dot Pair; a phone saves and lists items, and is told to
    show a value on the Mac). Deleting an item removes its Keychain item and its record, and a
    run that holds its id is told there is no such item.
  - **What a run is told.** `browser_logins` lists the logins of 1Password and of the vault by id, label and site;
    `vault_contacts` lists the contacts and the billing address of each card, in your own words, for the run to type
    where a form asks (it reads them as it reads any words, and a step that sends them somewhere is judged as ever: a
    run that read outside content needs the review of its step). No tool returns a value, and none lists a card.
  - **How a login reaches a page.** Dot reads it from the Keychain when the fill is made, after your yes, and types it
    itself. From then on its password (a one-time code too) is among the secrets Dot holds (`known_secrets`), so that
    everywhere a secret is masked it is masked: what the model says and thinks, an approval, an event, a log line, a
    note a run saves, and the results of the browser tools (how short a value is masked, above). The daemon keeps the
    value for this for 24 hours from its last fill, far past the run that filled it, or until it stops, and then lets
    it go (item 3776); the browser lets go of it at the same time, or once the last tab of the chat a login was filled
    into closes, whichever is later (item 3829). Log lines, events and notes are masked as they are written, so that
    forgetting a value shows it in none of them; a text that is masked only as it is shown (a file's changes, read from
    the disk each time) shows it again then. It is a mask and no
    more: nothing refuses, blocks or answers differently because a text holds it, since the run never saw it, and an
    answer that differs by whether a guess is the password would tell the run the password (a tainted run found one in
    13 calls from a list of 1,640 words; the review found one in *memory save*). So the check of item 525, which refuses a step of a run that read outside content when it
    would send a secret Dot holds out of the Mac, goes by the keys Dot keeps and not by what a vault filled; a note
    (*memory save*, *memory update*, a pin) that holds it is saved with it masked, and a line of the owner section that
    holds it reaches a prompt masked, an agent that holds it is exported masked:
    none of them is refused for it. This is so for the logins of 1Password as for those of the vault. In the code
    `known_secrets` has no default for `filled`: each place that asks for the secrets Dot holds says whether it masks
    (it asks with the values filled) or refuses (it asks without them), and a test holds who asks which. The field the
    value went into is marked: a screenshot of the browser covers it, and its value shows as `[hidden]` in every view of
    the page in every mode, `yolo` too. No script of the run gets into that page (item 4459, above). A ref that names an
    element inside the label of a field (the snapshot gives a div or a span in a label a ref of its own) names that
    field: Dot finds the label's input once, and every check, the form it makes send by POST, the mark and the fill are
    of it, so such a ref fills the input as the input's own does. The value is written from the field's own document into
    that field, whatever holds the keyboard focus meanwhile: a frame of another site that takes the focus is given
    nothing (item 4464). Only an input or a textarea that takes text takes a login: an element that is edited
    (`contenteditable`) or a box a script draws as a text box (`role=textbox`) is hidden by no mark, has no autocomplete
    to keep Chrome from storing what it holds, and shows its text in the text of the page, so it gets nothing, in a
    shadow root too. A page that removes the mark, or builds a new field in place of the one that was filled, shows what
    it keeps of it; the masks by value are the second layer.
    In your own Chrome (`attach`) Dot fills no password, as it fills no code there.
  - **Going back, and Chrome's profile.** Chrome gives a page's fields back what they held when a tab goes back or
    forward to it, in a new document with none of Dot's marks, and keeps what is typed into a form in the files of its
    profile. Dot says `autocomplete="off"` in each field it fills (what the page wrote there is kept in
    `data-dot-autocomplete`, which the checks still read), and Chrome keeps no value of such a field: the page after
    Back is empty, and the session Chrome saves and the entries it makes of a form that was sent hold none. If the
    page's own script gives the fields their values again, each field that holds a value Dot filled (compared by its
    letters and digits alone, none shorter than three) is marked again before every view and every screenshot, so that
    the view hides it and the picture covers it; the values are compared in Dot and never sent into the page. That is
    done in the documents of the origin the value was typed into (its scheme, its host and its port, not every site the
    login names; a host with a dot at its end, `example.com.`, is another host, as Chrome has it), in the tab it was
    typed into, and in no other, and
    Dot runs nothing in a frame of another origin, whatever it holds: a frame that planted fields with the values a
    login might have and read which of them Dot marked would learn a password it was never given. The script is told the
    address the frame had when Dot read it and touches no field of a document that is another by then, so that a frame
    that moves between the two is not looked into. A value the page writes in a shape that does not compare (a value
    with a prefix or a suffix, a document of more than two thousand fields) is not found. The body of a form the page
    sends by POST is in Chrome's session files while Chrome runs, so that the page can be sent again, which no `off`
    changes: once Dot's own Chrome has exited, Dot deletes them, if something was filled in its run (Dot's Chrome opens
    no page of its last run). A Chrome that dies leaves them until Dot's Chrome starts again.
  - **Addresses.** A form with no method is a form that sends by GET, to a browser, as one that names GET is. Before a
    password or a code is typed into a field of such a form, Dot makes it send by POST (item 775): the form gets
    `method="post"` and its buttons lose a `formmethod` of GET; the window's first and last listeners of `submit` put
    POST back, since a browser reads the method once they have run, so a script of the page that sets GET again as the
    form is sent is undone (a form in a shadow root, whose `submit` never reaches the window, gets them on its root too,
    and a control named `method` hides nothing of this); and the form's own `submit()`, which fires no event, sets POST
    first (unless a control named `submit` hides it, when the page cannot call it either). A page whose script calls
    `HTMLFormElement.prototype.submit` itself after setting GET again, or whose own listener of `submit` sets GET and
    stops the event before it reaches Dot's last listener, sends by GET, and its address is then as
    below; only the login's own site can do that, and it has the password. A site that takes its sign-in by GET alone
    gets a POST, and the sign-in fails. A page whose script sends the form itself is not changed by any of this. Dot's
    own Chrome refuses a request a page sends whose address carries the password (for as long as Dot runs) or a one-time
    code (for five minutes), as it is or once its escapes are read back: a fetch, a frame, a script's request, whatever
    the page builds from a field that is in no form. It refuses it to the documents of the origin the value was typed
    into, in the tab it was typed into, as the browser knows the document that sent the request, and to nothing else. A
    rule that acts by what a secret is tells whoever can try addresses and watch which are refused, and a dictionary of
    passwords would give a weak one away in a dozen requests; and whoever can run a script of their own can try
    addresses: a page of another origin (in another chat, another tab, or a frame of the page itself), and the run
    itself, whose `browser_eval` runs in a page of the very same origin in another chat, or in this chat once Dot opened
    an address in the tab. That page is not the site's but the
    run's, and the run was never given the password, so the page of the same origin is no longer taken for the site's.
    So the guard ends in the tab as Dot opens an address there (item 4459): neither a script of the run nor a page it
    opened, whose window can send the tab from word to word, sees a refusal for the value. And a frame is held to the
    value only when each page around it is of its own site, since a page that holds a frame can do the same with it. The
    tab's own address is not a request a page sends but the run's: the address it opens, the link it clicks, the form it
    types in and the page then sends are judged by the rules on addresses and by no
    value filled, since a run cannot carry a value it never saw, and a refusal by a value would tell it whether a guess
    is the password (the review found one in 22 calls from a list of 1,640 words). So a page whose script sends the tab
    to an address that holds the password, or a form of it that sends by GET what the run typed, is not stopped: the
    address stands in the tab and in Chrome's history, and every view of the page and every result of a tool shows it
    masked. Nor is a request that no document can be named for (a service worker's, the first request of a tab a page
    opened) or a redirect hop of a frame inside the page held to a value; they are judged by the rules on addresses. A
    form in a frame of the page's own origin (an iframe of the login's site) that sends by GET what the run typed in it
    is not the tab's navigation but a request the frame's document sends, so it is judged by the value like a fetch of
    the page: the right password is blocked ("blocked by Chrome") and another word loads, which tells the run (see the
    next paragraph).
  - **What a run can still guess.** A value that is masked in text is masked wherever it stands, and a refusal of a
    request a page sends is how a guard tells that a page tried to send it: a run that types a word into a box of a page
    and looks at the view sees the mask in its place if the word is the password, and a page whose script fetches what
    is typed in it (a search box that suggests as it is typed in), or a form in a frame of that origin that sends it by
    GET, is refused the request if it is. The masks of the notes it saves are texts it reads back in the same way:
    *memory save* takes every word, and the note it is told it saved (`Saved: …`) and finds again with `memory_search`
    shows `***` in the place of the word if it is the password, as a line of the owner section that reaches its prompt
    does. A weak password can be found so, a word at a time; a long one cannot. A code or a PIN of 4 to 7 characters
    (item 3776) is short enough to try every one: a command that prints every number of four digits shows `***` at the
    one that was filled. The mask keeps the digits out of what Dot stores, logs and sends on by chance, and not from a
    run that looks for them.
  - **The rule, and where Dot keeps to it.** A check that decides by a password a login filled is an oracle wherever
    the run can act and watch. So Dot decides by that value in the tab it was typed into alone, and there on the origins
    that were given it: the guard of requests, until Dot opens an address in the tab; the marking of a field again and
    the look for a copy the tab keeps, until a script of the run is let onto such an origin. And nowhere else: your rules,
    the size of a note, the refusal of a note, a line of the owner section or an exported agent, and
    the check of a run that read outside content judge the text as it was written or look for the keys Dot holds, and
    never for a password a login filled (roadmap 621 lists every place). The keys Dot holds, those of your `.env` and
    of the Keychain, are still looked for by value in those refusals, which tells a run a key it guesses: a key a
    provider issued is too long and random to guess, and one you chose yourself is as easy to find as you made it. How
    often a site is acted on (the pace of public posts and the caps of a payment) counts by the site's name as the
    step shows it, a name that holds the password included, which needs a site of that name and as many posts as
    guesses. Not held: a site whose own scripts share what its tabs hold (a `BroadcastChannel`, the `storage` event)
    and have the filled tab fetch an address built from it would let a script of a run in another chat's tab of that
    site steer the filled tab's requests and read back what came of them; it needs the site to do both, and was not
    seen.
  - **The eye and the screen.** While Dot Pair shows a saved secret, and for thirty seconds after, Dot leaves its own
    windows (Dot Pair's) out of a screenshot of the Mac that a run takes (`desktop_screenshot`), as a password manager's windows always are, and refuses to read
    them: `desktop_snapshot`, `desktop_read` and the view that follows a step or an opening are refused for an
    application that has such a window, wherever the window is (a minimized one, or one on another Space, counts), since
    the accessibility tree of an application lists its windows and gives the text of what they show.

  - **A saved password in Dot Pair** (item 3881). **Show** asks macOS for Touch ID or the Mac's password first, and
    reads that one password only after it, with the installation's token, over this Mac's own address. The question is
    Dot Pair's own: the engine does not check it, so whatever holds the token can ask for a password without it. The
    value is held only while it is on the screen, hidden after 30 seconds or when the window loses focus, and written to
    no file, preference or log. While it is shown Dot Pair tells the engine every ten seconds, so that
    Dot's own windows, Dot Pair's among them by its bundle id, stay out of a run's screenshots. **Copy** puts it on this
    Mac's clipboard alone, marked concealed (`org.nspasteboard.ConcealedType`, which a clipboard manager that knows the
    mark does not keep), and takes it off after 60 seconds or as Dot Pair quits. A second mark, Dot's own, keeps
    `desktop_clipboard_read` from reading it to a run, and a run's ⌘V, or a menu entry with that shortcut, from pasting
    it into something the run can read; a run that pastes a text of its own meanwhile takes the password off for good,
    so you copy it again. Any other way to the clipboard on this Mac, a run's `pbpaste` or a paste button of an app
    among them, stays open until then, and nothing is taken off if Dot Pair is killed.
  - **What an item may hold.** A login's website holds no user name or password (it would be kept and listed whole),
    and an address Python cannot read is no site; the nickname of a card and the label of a contact hold no run of
    twelve digits or more, since a run is told them and a card's number is twelve to nineteen (digits with letters
    between them are not a run).
  - **What keeps a value from a run, and what does not.** Dot's tools and its policy keep the vault's values from the
    model, as they keep Dot's own keys: the Keychain does not stop a program of the run's. A run that runs code of its
    own with your rights (`python3 -c`, `node -e`, a script it wrote) can ask the Keychain for the service `dot-vault`
    as it can for `dot-agent` (Dot's keys) and `dot-oauth` (the tokens of your accounts, item 422), or read Chrome's
    history: an item written through `security` is read by any `security` process without a question, and the sandbox
    does not stand in its way. The shell guard reads two things. The command `security` is refused as a reading of a
    secret store; and the name `dot-vault`, in any letter case, anywhere in a line, as written and as it reads once
    the shell has taken its quotes out, or in a script of the `apple_script` tool, is asked about in every preset, as a
    read of a protected place is (item 534): in `auto` the main model answers it, and a rule of yours that allows the
    command lets it through. It does not read a name put together from parts, a script in a file the run wrote, or a
    program that asks the Keychain another way, and in `yolo` it asks and refuses nothing. What would stop such a
    program, a question of macOS at each read or an access list that names Dot's daemon alone, would ask you at every
    fill, on the Mac, where a fill you are away from cannot be answered: it is not made (roadmap 621).
  - **A login** is filled only on a page of its own site, as 1Password's is (above), and asks you first in every mode
    but `yolo`; the vault keeps no one-time codes.
  - **A card is kept, not filled.** Its number, expiry, security code and name are in the Keychain; no tool of a run
    lists it or fills it into a page, and the guards of this section are a login's. Its
    billing address is listed with the contacts. Filling a card is money: it needs its own item, and roadmap 621 says
    what that item must hold.
  - **An import and a photo.** The logins of a CSV export of Chrome, Edge, Safari, Firefox, 1Password or Bitwarden are
    read in memory from the upload and dropped: never written to a file, never logged. Dot Pair says how many went in,
    how many were left out and why, and to delete the CSV file, which holds your passwords in plain text, and offers to
    move the file to the Trash (item 3881). A card's photo is
    read on this Mac by Vision, the text recognition of macOS, from memory: it is kept nowhere and sent to no model and
    no service.
- What a run reads of a web page never carries the value of a password, one-time-code or card field, outside `yolo`
  (item 467): the page's lines show `[hidden]` in its place, in the view of the page, in a search of it and in what
  changed after a step, and a screenshot covers the field in every frame, a payment provider's too. The fields are the
  ones Dot refuses to fill, by the page's marking (a `password` input, an `autocomplete` that names a secret); the
  field's name and ref stay, so it can still be found and filled. On a page with thousands of filled fields, or one slow
  to answer, a field that was not asked within 10 seconds whether it is one of them has its value hidden too, in every
  mode in which fields are asked. A value you type during a takeover, or one a page fills in, stays out of the model's conversation that way;
  typed from the screen that shows the page (item 470), it goes to the page and nowhere else: the daemon keeps how many
  clicks and scrolls there were and whether anything was typed, and a failure of the page is told without what you
  typed. A script of the run (`browser_eval`) could have left a listener in the page, or in a tab it opened, that copies
  what you type there, so taking over a chat in which one ran closes the chat's other tabs, and a page such a script may
  have got into is opened again from its address first, a new document with no script of the run in it (item 554); a form
  the page was the answer of is not sent again. A page of an origin none ran on, in a tab with no tie to another window,
  stays as it is, with what stands in it (item 4459): the address of a sign-in may work once. The run is told in its
  next view.
  You act there, not Dot: nothing passes the policy,
  and in Dot's own Chrome the URL rules judge where your taps lead as they judge a run's; in your own Chrome (`attach`)
  they do not, as for a run's clicks. In `yolo` nothing is masked (item 443): the run reads all it is shown. A page
  script (`browser_eval`) reads a field's value whole, a value Chrome filled in from its password manager too, so
  outside `yolo` it is refused on a page that holds such a field, in any frame (item 533: use the other browser tools,
  which hide it, or take over), and from then on no text a browser tool of that chat gives back, no page text a judge
  reads and no line of Dot's log that names a refused address shows a value of the site's cookies (of the site, on any
  path), long enough to be a session and no plain word such as `dismissed`: it reads `[hidden]` in the script's value,
  in the error it threw, in the address it led the tab to, and in what a later tool reads of a page or an address a
  script wrote one into (also from a slice of the text, which is masked whole before it is cut). A script can still
  encode what it reads, and read what the page keeps in local storage; a screenshot shows the page as pixels, and a
  cookie a script wrote into the text of a page shows in it; the other lines of Dot's log that write an address write it
  as it is, a login's values among them; the live Screen view you watch is not masked.
  A key that pastes (`Control+V`, `Meta+V`, `Shift+Insert`) is refused in such a field as typed text is.
- **A page script presses no control that pays** (item 2976), in every mode, `yolo` and free mode too: a script's press
  passes no payment's ask and no allowance, which bind to a named button of `browser_act`. Before a chat's script runs,
  Dot puts a guard into every document of the chat's tabs, their frames too, and from the first script on among the init
  scripts of each such tab, so every document loaded after it has the guard from its start (a frame and the next page;
  in Dot's own Chrome a window a script opens has it from its blank document, and its opener wakes it as the loaded
  document arrives, before a handler the script added for that arrival); a document keeps it for its life, and a script
  whose `document.open()` erased its listeners has them put back as the call returns. The guard listens, before the
  page's own listeners (but after those a page already loaded at the chat's first script put on its window), for the events a press is made of (a click, a pointer, mouse or touch press, a key) and for a
  form's submit. A press a script made (an event the page did not get from real input: `el.click()`, `dispatchEvent`,
  `requestSubmit()`) on a control whose label calls to pay as `browser_act` judges a click (the same words, carried to
  the page; an amount is read more loosely, so the page errs towards stopping), a button no step can reach included
  (under an overlay, taking no pointer), is stopped and its default cancelled: no handler of the page sees it, no form
  is sent. So are a button that appears while the script runs, and the press of a timer, an observer or a listener a
  script left in the page that fires later, when `browser_act` has led the page to its checkout. The call's value still
  comes back, and the call fails, saying how many presses were stopped and to press that button with `browser_act`,
  where the payment is asked. A real press passes: `browser_act`'s click (judged before it happens) and yours. For 5
  seconds after a real press on a control that pays, one more press of the page's own passes (a page may press a hidden
  button, or send the form, from the handler of the one it shows): the first press on another control that pays (with
  the form's send it leads to, when it is a submit button), or the form's submit, and it uses the window up. A script
  waiting for such a control can take that one press. A script's press on the very control that was pressed never
  passes, so a leftover timer cannot pay a second time. A send with no submitter (`requestSubmit()` alone) is judged by
  every submit button of its form. A control is read by its name as a person is: its own labels and text and what its
  children name it (the `alt` of an image, the title of an svg), and a label in capitals is read as in lower case, the
  Turkish dotted İ too. A script can still read such a page: a read pays nothing. What the guard cannot see, as no check
  of a script's text could either: a press that never reaches the window as an event (an element taken out of the page
  or moved into a document without the guard, `form.submit()`, the page's handler or its API called directly), a press
  inside a closed shadow root (the window sees the event with its host as the target), a link a script presses while it
  is out of the page, whose click reaches no window, a press in some windows of your own Chrome before Dot has taken
  them in (below), a press a window opened at an address in Dot's own Chrome makes of its own before it has loaded (its
  own inline script, or one waiting for the document to be read), a press an inline script makes in what
  `document.write` wrote before the guard's listeners are put back as the call returns, a press a script makes in a
  window it opened while that window's page still loads, when it looks for the button more often than every 10 ms, a
  control renamed before its press, and a document of another chat's tab that was open before the first script and that
  a script reaches by its window's name. The guard is there for a careless script that presses a control that pays, in
  Dot's Chrome and in your Safari alike, and for what such a script leaves behind. A script that sets out to pay can
  call `fetch` or `form.submit()` in either browser; what holds that one is what reads its whole text before it runs:
  your rules and, in `auto`, the main model's check. In your own Chrome (`attach`) the guard is in Dot's tabs alone,
  never in yours (item 4050), and in a tab of Dot's only once a script has run in the connection: before any script no
  tab of Dot's has it, so a page's own late submit after a press you approved is not stopped; a tab taken in after the
  first script is given it as it is taken in, its current document too, and a tab that does not answer is left without
  it until the next script, which fails until it is in, while other chats work on. A window a script opens there
  (`window.open`, `document.open` with three arguments) opens as it was asked for, and the page that opens it puts the
  guard into it before the script has it back and wakes it as it loads its page, until Dot has taken the window in as a
  tab of the chat. In the moments before that a press is not seen in a window that a link or a form opened, in a frame a
  script puts into the new window, or in a second page a script sends it on to. A stopped press is told on a console the
  guard took before the page could silence it; a page that silenced its console before the guard reached it is stopped
  untold. It stops no real press. A question a page of yours asks waits for you in your own Chrome, with one exception:
  a question Chrome names no page for while a popup of one of Dot's tabs is still loading and not yet reported as a page
  is answered by Dot, as a question that popup raises is Dot's to answer, and a question your own popup raises in that
  same while is answered too, a leave-site question apart.
  In your own Safari (`safari_eval`, item 4377) the same guard goes into the page before each script, in a call of its
  own that holds none of the script's text, into every frame of its site, and into a window the script opens, which is
  watched as in Dot's Chrome. The page was loaded before the guard, so a script's `click()`, `dispatchEvent()` or
  `requestSubmit()` is judged before it is sent, and a listener the page had put on its window does not hear it first. A
  tab that another page opened (`window.opener`) runs no script, since that page has no guard. A step of `safari_act`
  passes on the control it was judged by, and one whose press the page turns into a press of a paying control is said to
  have done nothing. Your own payment works as it does without a script. Not seen there,
  besides what is listed above: a function a script took from a frame before it loaded, and a window the page had opened
  before the first script. The script's value is withheld when the page holds a password, code or card field by the time
  it is asked for. The guard goes with the page: a page loaded after has it from its next script. The cookies a script
  can read (`document.cookie`, of the page and its frames) are hidden from the chat's later results as `browser_eval`'s
  are, also when the call fails.
- The clipboard can hold a password you have just copied from your password manager. Outside a `yolo` run the sandbox
  refuses the clipboard's service to every process of a run (below), so no command, terminal session or AppleScript of a
  run can read it itself, whatever the line says; what another application does for a run is outside the sandbox (Apple
  Events, as below): Terminal's `do script`, a System Events keystroke that pastes into an application the run then
  reads back, a script in a file that does so; the Automation and Accessibility permissions you granted and the guard's
  names stand in the way of those. A run's tries are asked about in every preset (item 534), by the names the guard can
  read: `desktop_clipboard_read`; a shell line that names `pbpaste` (in any letter case, in any word of a wrapper's
  arguments such as `time -l pbpaste`, with the quotes the shell takes out: `grep pbpaste notes` asks as well); a line
  that runs `osascript` and names the clipboard anywhere (its `-e`, a pipe, a here-document, a variable); a line that
  names a pasteboard (inline code in another language: `python3 -c` with `NSPasteboard`); and any AppleScript or JXA
  script given to the tool that names the clipboard (`the clipboard`, `clipboard info`, their raw events,
  `theClipboard`, `clipboardInfo`, `pbpaste`, a pasteboard), whether it reads it or puts text on it: telling the two
  apart takes a reading of the script that a pattern gets wrong, and a string or a comment that names it asks too.
  `desktop_clipboard_write` hands nothing over and asks nothing more than before. A `yolo` run you started asks nothing
  and has no sandbox (item 443), and neither has a run of yours with `[shell] sandbox = false` (a run nobody started
  keeps it, item 2016): there the guard's names are all there is,
  and what it does not read gets through (a name the line builds as it runs, a quote the shell takes out twice, `sh -c
  "pb''paste"`, a script in a file, `osascript r.applescript`, which asks as a script that may send (item 561) but not
  as a read of the clipboard, a script typed into a session, `osascript -i`).
- `ps` with an option that prints the environment of the programs it lists (`ps -E`, `ps auxe`) asks as a read of the
  clipboard does (item 3833): a program can hold a key there. `ps aux` and `ps -e` print none and stay safe.
  What the guard takes for the value of an option gets through though more may come of it: a command in its place (`ps
  -p $(echo 1 -E)`), a variable filled as the line runs (`read pid`) or set before it, for `bash -c` or under zsh's
  `shwordsplit`, which split it, and what `xargs` hands to `ps -p`. A script or a program that reads the environments
  itself is not seen.
- The system tools that both read and change the Mac are read by their verbs, from lists of reads (item 788): `diskutil`
  (`list`, `info`, `activity`, `apfs list` and the other `list`s), `defaults` (`read`, `read-type`, `domains`, `find`,
  after `-currentHost` or `-host <name>`), `tmutil` (`listbackups`, `status`, `latestbackup` and the other queries),
  `csrutil status` (or `authenticated-root status`), `pmset -g` with at most one word, and `networksetup`,
  `systemsetup`, `scutil` and `spctl` when the line begins with one of their read options and gives no other option
  (`-get…`, `-list…`, `--get`, `--status`); a word the shell would make more words of (braces, a glob) is no read. Any
  other verb or option, one Apple adds tomorrow included, is a change of the Mac and asks: `diskutil apfs
  deleteContainer` and `randomDisk`, `defaults -currentHost write` and `networksetup -setwebproxy … status.example.com`
  had passed as queries. The sandbox of the modes that ask does not keep these tools from the system's services, so the
  guard is what asks; in `yolo` nothing does.
- Environment variables that hold a secret are removed from the processes the shell tool starts and from the `osascript`
  of the AppleScript tool, whose `do shell script` starts a shell with the same environment (item 555; `[shell]
  pass_env` lists exceptions). The programs Dot starts for itself, Claude Code and the package managers that
  update it, get none of them either, but the address of a proxy, and a program asked for its version gets little more
  than its `PATH` (items 3837 and 3840). By name, without regard to case (item 1293): `TOKEN`, `SECRET`, `PASSWORD`,
  `PASSWD`, `PASSPHRASE`, `CREDENTIAL`, `COOKIE`, `NETRC`, `BEARER`, `WEBHOOK` and `CONNECTION_STRING` (or
  `CONNECTIONSTRING`) anywhere in the name; `KEY`, `AUTH` and `SESSION` anywhere in
  it; `PASS`, `PAT`, `PWD` and `DSN` as a word of it (`GH_PAT`, `MYSQL_PWD`, `SENTRY_DSN`; `PATH` has none of them);
  and a name that ends in `_SK` or `_PK`. By name and value: `DATABASE_URL`, `REDIS_URL`, `MONGODB_URI`, `AMQP_URL` and
  `CELERY_BROKER_URL`, which usually carry a password, and any other whose value holds an address with a user and a
  password in it (`https://user:pw@host`; `[shell] pass_env` keeps a proxy that needs one). The path of a file that
  holds a secret (`PGPASSFILE`, `KUBECONFIG`) stays. A
  short list of ordinary variables is kept though a weak part
  (`KEY`, `AUTH`, `SESSION`, `PASS`, `PAT`, `PWD`) stands in the name: `SSH_AUTH_SOCK`, `XDG_SESSION_*`,
  `TERM_SESSION_ID`, `ITERM_SESSION_ID`, `SECURITYSESSIONID`, `GPG_TTY`, `KEYCHAIN*`, `GIT_AUTHOR_*`,
  `HOMEBREW_NO_*`, `PATH`, `PWD` and `OLDPWD`, unless the name holds a strong part too (`KEYCHAIN_PASSWORD` goes); a
  prefix of the list excuses only the weak part it holds, so what follows it is read as any name is (`KEYCHAIN_PASS`,
  `XDG_SESSION_KEY` and `GIT_AUTHOR_KEY` go). So a
  command is told where your SSH agent listens (`SSH_AUTH_SOCK`, item 1293: before, it was not). A command could always
  reach the socket, which sits at a path of launchd's making (`/private/var/run/com.apple.launchd.<random>/Listeners`),
  found by listing that folder, and with it the keys the agent holds
  unlocked; a command that cannot read `~/.ssh` is still held to that.
- Outside a `yolo` run (which may, without asking, item 433) the agent can neither read nor change `~/.ssh`, `~/.gnupg`,
  `~/Library/Keychains`, `~/.aws`, `~/.config/gcloud`, the tokens and passwords that command lines keep (`~/.netrc`,
  `~/.git-credentials`, `~/.config/gh`, `~/.npmrc`, `~/.pypirc`, the credentials of Cargo and RubyGems,
  `~/.docker/config.json`, `~/.kube`, `~/.azure`, `~/.config/op`, `~/.password-store`), what 1Password, Bitwarden and
  Dashlane keep on this Mac, the keys that sign a Tauri app's updates (`~/.tauri`) and the
  shell's history (`[policy] protected_paths`; a list of your own replaces this one), the data and caches of your
  browsers (Chrome and its Beta, Dev and Canary, Chromium, Safari, Firefox, Brave, Edge, Arc, Vivaldi and Opera), their
  cookies, Messages and Mail, and the folder of Dot's APNs key (`~/Library/Application Support/Dot-keys`, item 997)
  (`[policy] sealed_paths`, which the sandbox below closes to a command as well, item 531; a list of your own replaces
  this one too), nor Dot's own key file, token, APNs key (`[apns] key_path`, whatever that list says), what signing in
  to an MCP server gave it,
  browser profiles (and the copy it keeps for a while of one an older Chrome took over, `<home>/browser-before`, item
  4091), configuration, database, the copies of the database (`[store] backup_dir`, and
  `<home>/backups-partial` while one is made, item 526), the kept run ends (`<home>/run-ends`, item 4086), and journals
  of file changes, nor what Dot keeps of the runs on
  your Claude plan (`<home>/claude_code`: the chats' sessions and each run's MCP config with its door's secret) nor the
  workspace's `.claude` folder and `.mcp.json`, which Claude Code would read as a project's settings and servers (item
  1013; a run there is told to read none, so this is the second line). The configuration holds the policy
  and the MCP servers, the database the rules, a copy all of the database and what you go back to, the journals what
  `dotx undo` writes back. For the locations of `[policy] protected_paths` this holds as far as the policy sees: the
  file tools refuse them, and the shell guard refuses a command line whose words reach one. What a script or a program
  reaches by itself is not seen (see "The shell guardrail is best-effort" below), and the sandbox closes only the sealed
  stores and Dot's own files to a command. In any mode, a tool that names files (the file tools, `web_fetch` in mode `fields`,
  `browser_upload`) looks at them again as it starts: a call whose path leads elsewhere by then (a link moved while the
  call waited for its approval) is refused, and called again it is decided for where the path leads now. As it works, a
  tool that reads, writes or lists a path (`read_file`, `write_file`, `edit_file`, `list_dir`, `web_fetch` in mode `fields`) does so on
  the path it was allowed with no link followed on the way (item 681), so a link a command put on it in the meantime is
  refused too, as is a named pipe, and a link in a folder listed is said to be one, not entered. `find_files` and
  `search_files` hand ripgrep, in the run's sandbox, the path they were allowed, which enters no link below it; as it
  takes a path and not a folder held open, they look for a link on that path before and after it runs and give nothing
  when there is one (item 3707), so only a link put there and taken away again while it runs is not seen.
  `browser_upload` hands the browser copies of the files it checked, which a link made after does not change,
  and the files Dot keeps in the workspace (a crawl's pages, an MCP answer or a command's output kept whole, an
  attachment) are made with no link followed; an undo deletes or writes a file back that way too. A path is judged by the place it names (item 399):
  through a link, in another letter case, through the Data volume (`/System/Volumes/Data/Users/…`, which macOS joins to
  `/Users/…`) or behind `/.nofollow` or `/.resolve/<flags>`, `~/.ssh` is `~/.ssh`, for the file tools and for the words
  and globs of a command line; a file named by its number (`/.vol/<device>/<inode>`), which can be any file, is refused
  as a protected one.
- Outside a `yolo` run the agent reads what Dot loads and runs, and runs a skill's files, but changes them only once you
  agree: its own code (the folder its package is imported from, the Python environment it runs in and the Python under
  that, the files of the launchd jobs that start the daemon and its watchdog, item 2642, and the program the daemon's
  job starts it with: `Dot.app` in Dot's home and the folder it is built in, item 561, and the `runtime` folder of
  Dot's home that the removed Mac app installed Dot in, item 575), its plugins and their own files, the data folder of
  the web-research server that comes with Dot (`web-research`, item 583), the folder the daemon builds the program that
  writes your recordings down in and runs it from (`voice`, item 626), its skills (with the
  `[skills] dirs` and `[plugins] dirs` folders, and the copies of the skills you added from other agents), Dot's records
  of the MCP servers you added from other agents and on Settings › Connect apps, the home of the OpenCode server it starts,
  the playbooks (its saved skills) and the file of its emergency stop. The file tools ask you before they write there
  (`self_change`, item 398), in every approval mode but `yolo`, and neither the main model nor a rule of yours answers
  in your place; OpenCode's own agent, which writes past the journal `dotx undo` reads, is refused, and so is a line
  of the shell that writes there (a `yolo` run does both without asking, item 433): by a copy or a move (its target
  folder option too), `dd`, a redirect, a download, a
  clone, an unpacked archive, git run in one of those folders, a file edited in place (`sed -i`, `perl -i`, `ruby -i`)
  or inline code that names the place (in a word of switches such as `-pe` too). The guard reads the line, not what a
  program does; the sandbox below holds what it cannot read. `write_notes`, which asks nothing, writes its own file in
  the notes folder of the workspace and nothing else: a link at the folder or at the file, which such a line can make,
  is refused, never followed (item 556). A plugin's MCP server starts only once you approved it on your iPhone, and
  is given the secrets that approval names and no others ([what the approval covers](extending.md#plugin-server-approval),
  item 3735); the servers you added start with the daemon and are given keys from the key store. Put a plugin or a
  skill in place yourself, or install one from Settings › Access › Plugins, which takes a gallery plugin's skills alone,
  as its commit pins them (item 542).
- A file git runs as code is asked about like Dot's own files when a file tool writes it (item 1301): the `config` of a
  git directory (`.git/config`, `.git/modules/<name>/config`, a bare repository's `config`, `config.worktree`: it can
  name a program for `core.fsmonitor`, `core.sshCommand`, an alias or a filter) and what lies under its `hooks` run the
  next time git does in that repository, whatever the folder. A write of one by `write_file`, `edit_file`, OpenCode or
  the pipeline is `self_change`: a question to you in every approval mode but `yolo`, which no rule of yours and no
  main model answers. The path is the one the tool is given; a glob in it that can match `.git`, `hooks` or `config`
  counts. What git writes itself (`git config`, `git init`, `git clone`, `git commit`) is a command and not read this
  way, nor is `.gitattributes`, which only names a driver the config defines. Not covered, decision needed: a shell
  line that writes `.git/config` or `.git/hooks/*` by a redirect or a copy is still judged as any workspace write. The
  shell-side reading of such lines was tried and dropped after three reviews each found a new spelling (`cp -t`, `mv`,
  `tar -C`, `rsync` source folders, a global `--bare`, `--git-dir`, globs). Closing the class needs the sandbox to deny
  writes to `**/.git/config` and `**/.git/hooks/**` for commands that are not git, or a write allowlist; that is a
  separate decision for the owner, as it can break `git clone`-style flows run through other tools.
- What a run did to Dot is not saved as a skill (item 585). A run that changed what is listed above, or whose helper
  did, is never saved as a learned skill, not at your word either, whatever the main model says of it, and the model
  is not asked; Save skill is refused with its reason. A helper is a run the run delegated: its steps are read with the run's own, by the
  same rules, and the reason says that the step was a helper's. Of each step that is not a read it reads three things.
  What the policy stored on it when it ran: `self_change` (a file tool wrote there), and `secret_access` or
  `protected_read`, the shell guard's own verdict on the line, which a `yolo` run is let carry out and which sees what
  the words of a line do not show (its working folder, a link, capital letters, a copy over the whole of Dot's home); so
  a command, or another step that acts, which the guard flagged for reaching a secret or the clipboard (`pbpaste`, a
  line that names `~/.ssh`) gives no skill, while a read, which only looks (`read_file` of a protected file,
  `desktop_clipboard_read`), does not. What an MCP call's arguments name: the policy knows nothing of what a server does
  with them and the step's target is the server's name, so the executor reads every string of the arguments where it
  classifies the call and stores what they named with the step. And its own words: a path of those places or with `~` or
  `$HOME` for the home folder, in any letter case, the daemon's address, or in a command Dot's own program, `dotx` or
  `dotagent`. What none of the three reads is not seen: a command that builds a path as it runs, in a way the guard does
  not flag, and an MCP server that takes a path relative to a folder of its own or builds one. A step counts when the
  policy refused it too: the run tried. Outside `yolo` the sandbox below holds the commands, and an MCP server Dot
  starts as a program of its own (a stdio server) follows the same modes (item 3769): a run's call reaches it in the
  sandbox the run's shell commands start in, but in a profile of its own. It neither reads nor changes Dot's own
  files below (its key file, token, database, browser profiles and the rest), your Chrome profiles or the keychain
  `DOT_KEYCHAIN` names. It reads nothing in your keychains (`~/Library/Keychains`) and cannot start `security`, so
  the items Dot keeps in your login Keychain stay out of its reach: the vault (`dot-vault`), the tokens of your
  accounts (`dot-oauth`) and keys kept there (`dot-agent`). It changes nothing Dot loads and runs (Dot's code and
  Python, plugins, skills, checks, playbooks, its records of the servers it starts, `connected-servers.json` and
  `added-servers.json`), and nothing else in Dot's home or its logs but the workspace, the folder it starts in when
  that is in Dot's home (the web-research server's data folder) and a plugin server's own data folder
  (`${CLAUDE_PLUGIN_DATA}`); outside Dot's home and logs it writes as your account does (its own folder, the caches
  of npm and uv). What it starts is held the same. In free mode it follows the shell: its file rules are left out,
  your keychains and `security` with them. A program it starts that needs your login Keychain (a Chrome
  started without `--use-mock-keychain`, git's `osxkeychain` helper) fails there; what that program then shows is
  not measured. What no run asks
  (connecting a server, listing its tools, a prompt you fill in, `dotx mcp list`, a search from the Web search settings)
  takes that profile while `[shell] sandbox` is on. Each sandbox has a session of the server of its own, so a `yolo`
  run and an `ask` run never restart or cut each other's calls; a server whose program is not found does not start.
  A skill whose steps may come from outside content is offered with the lines that name an address, run a command or
  reach a path withheld, as before.
- Outside a `yolo` run the processes of a run start in a macOS sandbox (`sandbox-exec`; `[shell] sandbox`, on by
  default), and so do those of a run nobody started in every mode (below, `[shell] sandbox_unattended`): a shell command, a terminal session, an AppleScript and what it runs can neither read nor change Dot's own
  files above (its key file, token, push key, APNs key, MCP sign-ins, browser profiles, configuration, database and
  journals) and the stores no program has any use for (`[policy] sealed_paths`: the data and caches of your browsers,
  their cookies, Messages and Mail, the folder of the APNs key, item 531), nor change what Dot loads and runs, nor
  rename a folder above any of them, nor make, change or remove anything in Dot's home or its logs folder but in the
  workspace, nor remove, move or replace the workspace itself (item 676: the daemon opens and writes files there with
  your rights, its pid file at each start among them, so a link a command left in their place would have it write where
  the command may not), whatever program does it: a script the run wrote, code that builds the path, a symbolic link,
  another letter case. macOS answers `Operation not permitted`. A hard link is not closed, because the profile names
  paths: a hard link to one of those files that a process outside the sandbox made earlier (a `yolo` run, a run while
  `[shell] sandbox = false`) is another path to the same file, and a command reads it. So the daemon refuses to start
  while `[shell] sandbox` or `sandbox_unattended` is on and a sealed file, or a file in a sealed folder, has another
  name outside the sealed places, and names it; switching the sandbox on from the phone checks again and is refused the
  same way (items 561 and 3466). A file whose names all lie in the sealed places is closed by every one
  of them and passes. The check runs at the start and on switching on, not before every run, as it reads every file
  name in the sealed folders; a link made while the daemon runs is caught at the next start or switch-on. While both
  settings are off the daemon only logs it (`sealed_file_has_other_names`). The search
  tools may not read your protected locations either; a command still may (ssh and git read their keys there), and for
  those the guard reads its line. In free mode a run you started reaches all of those paths through its shell and its
  search tools as it does through its file tools, which free mode lets write them unasked (item 3479): its profile
  is the one above with the file rules left out — Dot's own files, the sealed stores, what Dot loads and runs, Dot's
  home and logs, `~/Library/LaunchAgents` and the folders above them — and every other rule below kept. A run
  nobody started keeps the whole profile in free mode too (below). A search that meets a place it may not read
  shows what it found elsewhere and names the places it did not read, as a search of any run does with a folder
  whose reading macOS broke off (it does now and
  then under `~/Library/Containers` when the home folder is searched). macOS starts no program that runs as root inside
  the sandbox (`ps`, `top`, `sudo`, `crontab`): `pgrep -lf` and `lsof` work, a `yolo` run you started runs them, `[shell] sandbox =
  false` turns the sandbox off. Nor does a process of a run have another program act for it, outside the sandbox (item
  418): it opens nothing through Launch Services (`open`, a program's own call), starts neither the `launchctl`,
  `shortcuts` nor `lsregister` that macOS installs and reaches neither the Shortcuts service nor the Launch Services
  database they would hand the work to, whatever program asks, creates no job of launchd, and writes nothing into
  `~/Library/LaunchAgents`, where launchd finds the jobs it starts at a login. Nor can it look up the clipboard's
  service (item 534: no `pbpaste`, no `the clipboard` of an AppleScript, no `NSPasteboard`, whatever the line says;
  `pbcopy` fails too, `desktop_clipboard_write` puts text there from Dot's own process). Nor can it reach usbmuxd's
  socket, which forwards an iPhone's ports over a cable or Wi-Fi sync, nor CoreDevice's services, through which
  `devicectl` installs and launches apps on a phone over its tunnel (item 2364; a command in the sandbox cannot reach or
  install on a phone through either, Xcode's or `devicectl`'s among them). Nor can it reach any address at the daemon's
  own port (`[server] port`, item 3514): a command that came by a phone key would otherwise call the phone and hold routes as
  that phone, around the run it is part of; this holds in free mode too. These rules are best-effort, as the guard's
  are. An open application is still driven by the desktop tools, with its own powers, and by a run's AppleScript only
  where macOS lets a sandboxed process send Apple Events (26.6.2 does not); `desktop_open_app`
  opens one from Dot's own process, and asks first for one whose bundle is not on the sealed system volume, however it
  names it: by the bundle's path, or by a name or a bundle id Launch Services resolves to one, which a run that
  registered a bundle it made can give it too. The phone switches it on while the daemon runs (**Settings › Access › How
  Dot asks › Keep Dot's commands in a safe box**, `PUT /api/shell/sandbox`; switching it off is done in `config.toml`):
  from the next command on, with no restart, and the config
  file keeps it. The profile applies from the next process on: a shell already running keeps the profile it started
  in, and a terminal session takes no line from a run whose own commands start in a more closed profile, so a session
  opened in free mode takes none from a later run with free mode off or from a run nobody started (item 3479); a yolo
  run, or one with the sandbox off, types into any session, and a free-mode run into a full-profile one.
  Switching it on where `sandbox-exec` does not start, or while a sealed file has another name outside the sealed
  places, is refused, and nothing changes.
- **A run nobody started keeps the sandbox in every mode** (item 2016, `[shell] sandbox_unattended`, on by default):
  a run of a schedule, a watcher, Dot's own
  initiative, a mail's reply handed on, a notice, and what goes on from one of them (its helpers, a run
  that resumes it, a run that goes on in a chat one of them opened without a message of yours: a command's end in the
  background, an agent's answer to a work order, a helper's report), starts its processes in the sandbox above in
  `yolo` and in free mode too, and whatever `[shell] sandbox` and the phone's switch say; so do the commands
  of a schedule's and a watcher's check (item 1855). Dot decides which run that is as the run starts, from where it
  came from, never from what a model or a caller says; a run whose origin it cannot read keeps the sandbox. What it seals
  is the list above and nothing else: Dot's own files, `[policy] sealed_paths`, what Dot loads and runs, Dot's home and
  logs but the workspace, the folders above them, the hand-offs to launchd, Shortcuts and Launch Services, and the
  clipboard; the network, your files and your programs stay as the run's mode allows. It asks nothing new, in any mode:
  a step that would read or change one of those through a process is refused by macOS (`Operation not permitted`) and
  the run goes on with the answer, as such a step of a run outside `yolo` always was ([Freedom](freedom.md) lists it
  under what still refuses). A run that goes on without a message of yours goes on from the run before it in its chat:
  the run that tells a schedule's command in the background ended keeps the sandbox in your own chat too (`/loop`). A
  run you started (a message in the app, on a phone, by iMessage, `dotx run`) runs as before, also in a chat a schedule
  opened; Resume on a schedule's run goes on as that run, in the sandbox. Dot's own tools, which read and write in the daemon's process and not in
  the sandbox, keep the same seal for such a run (item 2026): a step of `read_file`, `write_file`, `edit_file`, the
  search tools, `generate_image`, `watch_video`, a page shown from a file, a browser upload or a file
  a web tool reads is refused, in every mode, when the file is one the sandbox seals for that run (read or written: Dot's
  own files and `[policy] sealed_paths`; written: what Dot loads and runs, and Dot's home and logs but the workspace).
  The gate refuses it before the policy weighs it, so nothing asks; its policy event says `seal`. What it does not cover:
  a tool that changes Dot's files through its own interface and names no path (the memory tools, `skill_save`, a
  schedule), Apple Events and a hard link made earlier, as above. `false` has those
  runs follow `[shell] sandbox` and `yolo` as yours do.
- **Code mode** (items 1500 to 1507, [Code mode](code-mode.md)): the code of a `code_run` is text a model wrote, which a page
  may have shaped, so it does not run in the sandbox above, which allows everything but Dot's files. It runs under
  `sandbox-exec` with `(deny default)`: it reads its interpreter's installation and its `tools` folder, reads and writes its
  `scratch` folder, and nothing else: no network (a connect, a bind and a send are refused), no program (`fork`, `exec`,
  `posix_spawn`), none of your files, nothing of Dot's home, `~/Library` or the keychain, no service of the system, with a
  clean environment (no token, key, cookie or address with a password) and limits on its CPU, its file size, its open files
  and its processes; the daemon watches its time, its memory (macOS has no kernel limit for it, so this is a watch that can be
  overrun by one large allocation), its output and its scratch folder, and kills its whole process group. It is an action
  like a shell line to every approval mode and to your rules, and each tool call it makes goes through the run's own gate, one
  by one, as a call of the model's does. **It fails closed:** where the sandbox cannot start Python, or a probe that checks
  that the code can use its two folders and that a file outside, a write outside, the network and a fork are refused finds it
  does not hold, `code_run` runs nothing and says why (`dotx doctor` shows it). The profile was measured on macOS 26.6.2 only.
  The one thing the code does reach is what it prints, which the model reads, and what the tools it may call answer: a code
  cannot do more than the run's own tools can, and it cannot call the tools that end the run, ask you, or start other runs.
- What Dot runs at its start is kept from a run's commands too: the login shell whose environment it reads runs its
  startup files, which a command may change, in the same sandbox, and the daemon's launchd job starts Python with `-P`,
  so a file a command left in Dot's home, the job's working directory, is never imported (run `dotx service install`
  again after an update to rewrite the job). The program the job runs is among what a command may not change: `Dot.app`
  in Dot's home, the app that starts the daemon, and the folder it is built in, are closed to a command's writes, new
  files and renames, so a command cannot put a program there and then end the daemon (launchd keeps its job and starts
  it again) to have it run outside the sandbox with your rights (item 561). Dot builds the app itself, from outside the
  sandbox, when `dotx service install` runs. The same holds for the `runtime` folder of Dot's home, where the
  removed Mac app installed Dot's package and Python (item 575): a copy of the app that is still installed runs Dot's
  Python from there at its start, outside the sandbox, so a command may not write there, or move the folder, whether it
  exists or not.
- What the sandbox does not cover: Apple Events, on which macOS decides by itself, whatever a `sandbox-exec` profile
  says. An early macOS 26 let them pass (with a rule over the Finder, the terminal apps, System Events and the rest, a
  script still drove the Finder and started an application that was not running); macOS 26.6.2 turns every one from a
  process in a sandbox away with the error -10004, also where the profile allows them (measured with Mail, the Finder and
  TextEdit on 2026-12-31, item 4462). So on that macOS an AppleScript of a run in the sandbox drives no application, and
  Dot reads the Mail app for such a run itself ([Mail and calendars](runs.md#mail-and-calendars)). Dot does not count on
  the refusal: where they pass, an AppleScript can have another application act for it, with that
  application's powers: Mail sends a message the policy asked about, a terminal app runs a line outside the sandbox. The
  Automation permission you grant is what stands in its way, and the guard's reading of the script (what it reads of a
  script that drives Mail or Messages, and what it does not, is under *The guard* above, item 561). The desktop tools
  reach a terminal app through its keys, buttons and menus as well, which the guard judges as far as it reads them
  ([Browser and computer use](browser-and-computer-use.md#computer-use) says how far). Nor a program that speaks to
  launchd or another service through its own interface rather than the programs above, and the programs Dot starts itself (its browser, the MCP
  servers) run from where they are installed: a command can change the programs installed under your account
  (Homebrew's,
  the caches of npm and uv) and your shell's startup files, which those programs and your own Terminal then run. And it
  keeps files: a key saved with `dotx auth set` or in Settings is in the key file, which it seals, while a key kept in
  the keychain (service `dot-agent`) can be read by a command through `security`, in the sandbox too, and so can
  the tokens of the accounts of Google and Microsoft signed in (service `dot-oauth`, item 422) and Dot's own vault
  (service `dot-vault`, item 621: the guard asks about a line that names it, which is what it can read of a program
  that does). An MCP server's sandbox closes them outside free mode (item 3769, above); Apple Events are as open to
  it as to a command.
- The environment of another program is open to a command as well (item 3833). Every process of your account may read it,
  and macOS does not ask the sandbox about it (measured on macOS 26.6, with every rule that could name it and with a
  profile that denies everything); only programs signed with the `restrict` flag, as Apple's own are, have theirs left
  out. So a command of a run can read, while the program runs: the keys an MCP server takes in its environment (the
  names under `env` in its settings), the token Dot hands 1Password's `op` for one call, the secrets you gave
  another chat for its commands, the variables `[shell] pass_env` lets through, what Claude Code was started with from
  your login shell, and what your own programs hold there. The guard asks about the `ps` that prints them, with
  the gaps named above; a script that reads them itself is not seen. Dot's own keys are not there, as launchd starts the daemon with none in its
  environment, nor is the password of the OpenCode server. A key you would not have a command read belongs in a server
  that signs in by itself (OAuth) or reads a file of its own.

**Typed judgments (optional, off by default).** The policy reads what a click does from the control's label, with
patterns in English and Turkish, and a few in Finnish ("Post", "Send", "Delete", "Pay now", "Paylaş", "Lähetä"…); a
label they do not know (Mastodon's "Boost", the German "Teilen") passes as an ordinary click. With `[judge] provider =
"gemini"` (the extra checker's switch on the phone's Rules page writes it and switches the judge from the next judgment
on, with no restart; the daemon also takes a phone's switch off, which the phone's Safety section sends
after one confirmation (item 3195), and reads the
`typesafe` an older app sends as `gemini`; items 255 and 3191) and `GOOGLE_API_KEY` saved (the Google AI Studio
key, in Settings › AI services or `dotx auth set GOOGLE_API_KEY`; the judge has no key row of its own), Google's Gemini
Decision 2 API is asked about such a click in
four yes/no questions (does it publish, send, pay or delete?) over the label, the role and the page's address (without
its query and fragment). A probability of at least `public_action_threshold` (0.19, set on the measurement of item 3191; a wrong
flag only asks) gives the click that flag, so the policy treats it as a click on "Post" or "Delete", and the action's
summary says so: `(judge: public_post 0.93)`. It never allows anything and never decides a step; it only adds
flags, or stops a claim early. With `[judge] second_opinion = true` (off by default) every question is asked a second
time, in a request of its own with an independent phrasing, and the two answers are read together: a click gets its flag
when either answer is at the threshold, and the summary names both and says when they disagreed (`judge: public_post
0.62/0.31 (disagreed)`), so a disagreement ends in the policy's question rather than in a silent pass; a claim is
refused only when both answers are below `target_threshold`, and a disagreement leaves it to the goal checker. It is a
paid service: one request per judged click or claim, two with a second opinion, at most `timeout_s` (5 s) each. The
thresholds were set on answers of `gemini-decision-2`, the model `[judge] model` names (item 3191: 39 click labels and
9 goal claims, each asked three times; at 0.19 every positive label passes except LinkedIn's "Compartir" at 0.05-0.07,
and true claims scored at least 0.336 against false ones at most 0.008); move them together. A missing or refused key, a
spent quota or a failed request turns it off for the wait Google names, else `[models] helper_cooldown_s`, with a note in
the timeline (none when the model is not in your plan, item 4304: that note at every cooldown said nothing new), and
meanwhile the patterns and the goal checker decide alone; a key saved in Settings turns it on again at once. `dotx doctor` shows whether it is on and has its key.
The click questions are asked in every mode, `yolo` too, where the payment, message or post they find is the run's
(item 443) and the step's record keeps the flags they raised
(item 429). Two more checks run before a model call when the judge is on. A `browser_act` that names what it expects to
see after its steps (`expect`: "the reply shows under the post") gets, above its result, the probability that the page's
text shows it and that the page is a login wall, a CAPTCHA or an error page, from one request over the page's visible
text, so the next turn starts from those numbers instead of reading the whole page. And the goal check of a run in goal
mode asks the judge first: an answer whose claim of success scores below `target_threshold` (0.15: only a clearly
false one, since a true claim it refused would keep the run from ending) is sent back with the judge's number and
without the main model's call; a clear yes and the uncertain middle go to the main model as before. The judge is
asked only while no goal check, proof check or plan hand-off has sent the run back (item 2613): every later check is
the main model's, so a sound answer the judge scores low is sent back once at most, never failed by the judge alone.

**A step's model chosen by a typed judgment (off by default).** With `[agent] step_router = true` and
`GOOGLE_API_KEY` saved, every step of a run starts with one Choice of Gemini's over the run's models, from the goal,
what the last step brought back, the failures so far and the failures in a row: a hard step goes to the first available helper of `[models] helpers`,
and the run's own model takes a step unless the helper's probability reaches `step_router_threshold` (0.6). A model that cannot take the run's tools or its
images is not offered; a routed model that cannot answer has the step asked again on the run's model. Each step another
model takes is a `step_routed` event in the run's record (item 365). It stays off until a comparison
on your runs shows less time per task at the same success: a change of model loses the prompt cache the hosted providers
keep, and a weaker model can add steps.

Whatever `[judge] provider` says, saving `GOOGLE_API_KEY` also gives the agent the `judge_items` tool (acting and
research runs; the daemon reads the key when it starts): one question about every item of a list, answered in one
request and handed back ranked, so the model reads a short ordered list instead of weighing each search hit, post, link
or file in its own words. Without levels every item gets the probability of yes to a yes/no question ("Is this post
about Python packaging?"); with two to ten ordered levels every item gets its expected level and the likeliest one.
Each item's question is its own, so the ids stay in the code and the question carries the whole meaning; a list longer
than `items_per_request` (100) goes in several requests, each bounded by `timeout_s`. The ranking is a probability, not
a fact: the decision stays with the model. The tool and the judge share one connection and one pause: an outage pauses
both for the wait Google names, else `helper_cooldown_s`; a request Gemini rejects (HTTP 400) or an answer outside its
reference is an error of Dot's code or of the model, logged with the request and shown in the timeline as `judge_error`, and pauses nothing.

**Pace on social platforms.** A click whose label posts, replies, reposts, quotes or sends ("Post", "Reply", "Repost",
"Quote", "Yeniden gönder", "Lähetä"…) is a public action; one that follows, likes or subscribes ("Follow", "Like",
"Takip et", "Beğen", "Seuraa", "Tykkää"…) is a social action, of low risk, which asks once the run has read untrusted
content. Both are counted on their site (the page's host, without `www.`), across runs and threads, in a sliding hour
and day, and nothing limits them by default: Dot posts, follows and likes as often as its task needs. An action is
counted as its step goes ahead and taken back where it surely did not happen: its step never started, or none of a
`browser_act` call's clicks was made (item 3684). `[policy.pace]`
sets limits (`public_per_hour`, `public_per_day`, `social_per_hour`, `social_per_day`, and `public_spacing_s` between
public actions, which the browser waits out; 0 removes a limit). An action past a limit that is set is refused in every
approval mode, `yolo` too, with the time the next one is allowed, and the timeline shows the refusal. The actions of
two runs on one site are judged one after the other, so the second counts the first. While a limit of public or
social actions is set, a `browser_act` call takes one public or social click at most, so that each one counts; with
none set, as by default, a call takes as many as its steps (item 266). Only the clicks the policy recognises are
counted: a post sent with a keyboard shortcut, by a script in the page (`browser_eval`) or through an API from the
shell is not. X publishes limits of its own (an
unverified account: 50 posts and 200 replies a day, 400 follows, 500 messages), and its automation rules forbid
automated likes and bulk or aggressive following, and warn that scripting its website can get an account suspended.

**Approvals.** An action that needs a yes becomes an approval: `allow? [y/N]` in the terminal, a card in the chat on the
phone. The run waits (its status is `blocked`) for up to `[policy] approval_timeout_s`; an approval nobody answers
expires and counts as a refusal (a card that asks for a secret stays on the chat instead, item 4040, and so does the question for a kept key, item 4214), but a message, a post or a release, which is kept as a card with its draft until you
say yes, in every chat (item 922, [Autonomy](autonomy.md#autonomy-approvals-goal-mode-and-the-end-of-a-run)); a run of
Dot's own initiative, which nobody watches, keeps such a step at once, and past the caps of kept steps (20 in a chat, 50
in all) it is refused, its draft kept ([Proactive](proactive.md)). A public action's question is asked outside its
site's pace, which other runs keep meanwhile. With `[policy] unanswered = "park"` a hand-off nobody answers is kept
for you instead and the run goes on without it (item 482, [Autonomy](autonomy.md#autonomy-approvals-goal-mode-and-the-end-of-a-run)); your **I did
it** on it gives the run no authority, and the words it sends restore no trust. A question whose card shows all of a
step that reaches nobody (a command, a file read or a folder listing, a page read or a web search, the use of a kept key; never one the run's
untrusted reading raised, nor one about Dot's own files) is kept too, and your **Allow once** lets the run do that exact
step once in that conversation, within `[policy] permit_hours`, after the policy decided it again (item 483). The note
you write with your answer reaches the model, and comes first (item 1140): a yes with a note does not take the step;
the run is told the note, and if it still calls for that exact step, the run does it again and it goes through once
without asking you again, unless the run read content others write since (a page, a mail), when you are asked once more
(a kept step's **Allow once** with a note tells the run to read the note before the step).
Your no stands for the rest of the run (item 456): the same action, as its
card showed it, is refused at once, with no new card, nor a question to the main model in `auto`, until you write to
the run again (a steer, the answer to its question); the policy's event records the refusal, as it does the first. Only
your no is kept, given on the phone or in the terminal: a refusal of the main model, of the eval harness and an approval
nobody answered are not; and an action whose card shows less than all of it is asked again: a kind whose card says not
what it writes or types (a file's text, a field's), and a card that cut its text (`…`, an MCP call's long arguments
among them), told a text by its length (`(42 chars)`) or masked a secret (`***`), since two actions such a card cannot
tell apart are not one. This is the default approval mode, `ask`, and `supervised` asks before every change as well; in
`auto` the questions of the policy are answered for you, and a `yolo` run asks nothing (item 443) but a payment, which
every run asks, in every mode and free mode (item 2140), and, in a run started by voice, a message, a post, a release or
a deletion (item 2652), unless an **Always allow** of yours holds (item 4368). In every mode that asks (item 429), money and credentials are
handed to you on a card in the chat, and a message or a post in your
name waits there for your yes in `supervised` and `ask`, for the main model's in `auto`. In a chat Dot opened on its
own initiative, a message, a post or a release waits for your own yes in every mode but `yolo`, `auto` too (item 850),
and free mode (below).
A question of the agent itself (`ask_user`) waits the same way when the run cannot go on without the answer (not in free mode, which asks no run's owner anything: item 1563); one it can
go on without waits on the chat while the run works, and one in a run nobody can answer during it is left for you (see
[Autonomy](autonomy.md#autonomy-approvals-goal-mode-and-the-end-of-a-run)). Its options are cards, each with
what it leads to, and the one Dot recommends is marked: a tap picks an option (one, or several when several may be
chosen; a second tap lets it go), and what you pick is sent with what you write, as one answer. Several questions page
in one panel ("1 / 3"), and its one "Submit answers" sends them all once each has an
answer or was skipped (item 2001). In the terminal you type an option's number (several, separated by
commas) or your own words. The run reads which option you chose, and whether it was the one it recommended. A line
typed in the terminal before a prompt for a decision appears (the next message of a chat, typed while the run worked)
is set aside and answers nothing, and the prompt says so; at a hand-off only Enter or a yes says that you did the step,
and any other answer skips it (item 558).

**Free mode** (item 922, `[policy] free`, Settings › Access › How Dot asks, `GET|PUT /api/policy/free`): on, no run asks
anything but a payment (item 2140: every payment waits for your yes, free mode too), in every chat and every approval
mode, from its next step: a message or mail sent for you, a public post and a release go unasked too (but in a run
started by voice, which waits for your tap before them and before a deletion, item 2652,
unless an **Always allow** of yours holds, item 4368), in your chats and in Dot's own, as a `yolo` run does; each step
is recorded with why it would have asked. A refusal still stands (a research run stays read-only, the pace of a site
holds), and so does the main model's check of a `yolo` run that read outside content when
`yolo_taint_check` is on. A step of such a run that carries a secret out of the Mac is not refused in it (item 1097:
your choice, as a command that measured a token's length was refused; in `yolo` it still is). A run that starts while it is on is told so; a field of a secret (a page's, a window's, a terminal's password
prompt) is typed as in `yolo`, and the sandbox stays as the run's own mode has it. An eval never runs in it (`eval_config`). Off, every run asks as its mode says. A phone may switch it off with one tap, and on only with its app's
confirmation (item 2125, [Phone](phone.md): the daemon cannot check how the phone confirmed); the Mac is told first.

What free mode and `yolo` guarantee, the exact exceptions and the test that keeps them: [Freedom](freedom.md).

**Messages from a channel** (item 572, [Channels](channels.md)). With iMessage on (set up in Dot Pair), a message you
send to yourself starts a run as one typed in the app does: it is yours and trusted, so the run starts untainted, in
the mode and with the approvals its chat keeps (Auto and `[policy] approvals` until you choose others in the chat's
settings). What makes it yours is where it came from: a row of Messages' database that Messages flags as sent by you
over iMessage, in a one-to-one conversation named for a number or an address you paired with a code typed back; or, when
your iPhone has another Apple ID than this Mac (item 595), a row received over iMessage from that very number or
address, in the conversation named for it. A message from anyone else, in a group, by text message or as a reaction is
never read as a command; Dot's own messages (its answers, and what it tells you on its own, item 582, whose words may be
a third party's: a mail's subject) land in the same conversation and each starts with a zero-width space (a `◆` before
item 918), which is how they are told from yours. Messages keeping that mark in its database was not seen on this Mac
when the change was made, so a row that came back without it is Dot's still when it is the words of a message Dot sent
from five seconds before to a minute after, whole or all but their last word however short, or a start of them of twenty
characters or more: Dot writes what it sends in its store before Messages has it, so that a restart in between changes
nothing, and the log says each such row (`imessage_message_let_go`). Nobody without your Apple ID can write such a row
from outside this Mac (nor one received from your paired number, which needs the Apple ID of that number: Apple
authenticates the sender), but a run of Dot can write one flagged
as sent from inside it: a message it sends through AppleScript, through keystrokes in Messages or through a tool of an
MCP server lands in that conversation flagged as yours, and Messages' database cannot tell it from yours. The guard asks
before such a send, but in `auto` the main model answers, not you, and in `yolo` nobody does, so a run that read
untrusted content could write itself a command and have it read as yours, untainted. The channel does not run it, in any
mode: a row dated in the window of a step of any run that raised `message_send` (from five minutes before the step
began, its wait for an answer included, to ten seconds after its end; a step that sends and goes on stays in its window
until it ends, about 33 minutes at the most) is told and not run, and so is a message Messages sends later than it was
written (Send Later of macOS 15), and a draft to a number or address you paired is refused. What this does not catch is
a send the guard cannot see, which raises no flag: a script of a page, a program the run wrote and then runs, a
Shortcut, a job a step left behind. A picture Dot sends with an answer (item 617) is a row of that conversation too,
flagged as yours, with a file, no words and no mark: Dot tells it from a picture of yours by its time (from five
seconds before Dot handed it to Messages to a minute after) and kind, or, for an hour, by the name of the file it sent
(item 806), and never reads it as a message. `/stop` is run
in any case, and so are the plain words `stop`, `dur` and
`durdur` when they are the whole message (item 611): they only reduce what Dot does. A row received from your paired
number or address is judged like a sent one, by the window and by Send Later: a run sends as this Mac's account,
and `[policy] sealed_paths` closes `chat.db` to its commands, but that Messages writes no received copy of what this
Mac sends to your own address cannot be shown, and if it did, a run's message would pass for yours; it costs a message
now and then, which is told and sent again. With one Apple ID Messages may keep a message to yourself as a sent row and a received row: in one chat,
with the same words and the same files' names, dated at most ten seconds apart, they are one command, and the second
is let go. Pairing someone
else's number or address gives them Dot: the code you type back shows only that it reached whoever holds the number, so
with someone else's every message they send you, and every message you send them, would be read as your command.
`GET /api/channels` says what the channel sees of Messages' database (the newest row, the cursor, the two files, the
last command and error) and when its log changed and nothing Dot reads did; it informs and decides nothing.
Approvals and questions are never answered on a channel: a line says one waits and where to answer, in Dot, so that a
channel's account, if taken, could not approve anything. While the emergency stop is engaged a
message on a channel starts no run (see Emergency stop, below). A message is read up to 4,000 characters
and 30 a minute, and one that came more than 15 minutes before Dot read it is not run: Dot says so. The pictures, PDFs and
documents a message brings are read (item 806), only from Messages' folder of attachments beside its database, as
regular files reached with no link and of at most 20 MB (200 MB for a video or a voice message, which are kept as they
came for `watch_video`, item 1213; 300 MB for all the files of a message, past which a file is not read), and handed to
the run as uploads, fenced as data; a message of files and no words runs too. A sticker or a file of no kind Dot reads
is not read: the words run, the run is told part of the message was not read, and the answer starts by saying so to you.
A row that is not words (a sticker, an app's message, a payment: rich content, which Messages marks with a bundle of its
own) is never run, and neither is a row that is only a link that Dot wrote, one into its own pages or one in a message
it sent a minute before: Messages may split the link at the end of a message of Dot's into a row of its own, which has
no mark and is flagged as yours, and it would else start a run whose answer might end with a link as well. A link of
yours that Messages splits off your words, less than 3 seconds after them, is joined to them as one command.

**The record of each step.** Every step that the policy let through keeps, with its result, what decided it (item 468):
the verdict, where it came from (one of your rules, named, the preset, the guard, the taint, supervised...), the reason,
the preset of the run, who answered when there was a question: nobody (the policy let it through), you, the review
model, or yolo, which asks nothing; whether the run was tainted when the gate decided (item 474); and the flags its
action raised (money, a credential, a message in your name...). Since item 474, a step of an OpenCode agent keeps the
same. A step refused or handed to you has its `policy` event instead, which names the rule and keeps the taint too. The
steps a browser batch takes inside one call are the batch's one record; one of them that asked has its own `policy`
event and approval.

**Emergency stop.** Any of these stops Dot from controlling the desktop:

- **Stop everything** on the phone, under the chats of the **Working** filter and in Settings (items 3905 and 4131), **Stop all** in Dot Pair, or `POST /api/failsafe` (a chat's
  own run stops with the stop button of its message box) creates the `STOP` file in the home
  directory and ends every run as an emergency stop, a run that was starting at that moment too, and the run of a `dotx` command that works in its own terminal: the command asks its
  process to end it so, which it does within a second (item 553); it closes every terminal session of a run too, so
  that what a run sent a program that has not read it yet is not typed after the stop, and what it left running there
  ends (item 683); **Release the stop** on the phone releases it
- `touch ~/Library/Application\ Support/Dot/STOP` blocks desktop control the same way, without ending a run; delete the
  file to allow it again
- while the `STOP` file exists, no schedule fires (a firing due then is skipped to its next time, saying why; a one-time
  schedule, which has no next time, waits and fires once the stop is released); a run that a schedule was starting
  when the file appeared ends as an
  emergency stop as soon as it exists; the scheduled look for plugins (one under way ends at its next plugin and stores nothing, items 711 and 712), nor the daily look at Dot's own record (one under way is cancelled; [Problems](repair.md), item 921), nor the hourly pass over the
  notes without a kind (one under way is cancelled, and what it recorded stays; item 1975), nor a long chat's note ahead
  of its next message (one being written is ended by **Stop everything**; item 4275)
- while the `STOP` file exists, no watcher looks (a stop engaged while one looks keeps the next from looking and the
  one at work from starting a run, item 683), and **a message on a channel** (iMessage, [Channels](channels.md),
  item 611) starts no run and is not queued either: a message queued starts its run when the one at work ends, stop or
  no stop. A channel is a way to start a run from away, so the same check holds it as holds the schedules and the
  watchers. Dot answers the message, once, that it is stopped and where to release it, and you send it again. What stays
  open on purpose, so that you can still reach Dot and stop it: `/stop` and the plain words `stop`, `dur` and `durdur`
  stop the run at work (read through the channel's limit of thirty messages a minute too, which a run that floods the
  chat would else keep it behind, item 683), pairing a number
  and its code go on, and what Dot tells you of a run that ended still comes
- with `[desktop] failsafe_corner = true` (the default), moving the pointer into the top-left corner of the main
  screen, the one with the menu bar, aborts the desktop step in progress, and Dot never clicks that corner (the top of
  a screen left of it or above it is not that corner, item 2528): a text typed key by key, a scroll and a drag
  look at the corner and at the `STOP` file between their events, while no key or button is held down, and end there
  (item 683); they look too at whether the run that asked for them stopped, or its tool ran out of time, and end there
  as well: stopping a run cancels its call to the desktop, but not the thread that types, which went on before item 747.
  A text typed key by key looks too at which application holds the keyboard, and ends when it is no longer the one
  the step was reviewed in (a notification clicked, a window that came forward): the rest is not typed, and the step
  fails saying part of the text may be in the field (item 2527)
- before each step of a desktop batch Dot checks that the pointer is where the previous step left it; if someone else is
  moving the mouse, the rest of the batch is not run (a check that was written but called nowhere before item 683). A
  step whose review took longer than a second (your answer, which you may give with the mouse, or the main model's)
  is not checked so, and still goes only to what was reviewed

> **The shell guardrail is best-effort; the sandbox holds only Dot's own files and what would act outside it.** Dot
> reads a shell command before it runs it and judges what it would touch: it reads the line as the shell does (quotes,
> comments, here-documents, the commands substituted into it and a comment or a here-document inside one, a `case`
> inside one, a `cd` however it is spelt, zsh's `chdir`, `cd OLD NEW`, `CDPATH` and `cdpath` included, a variable and
> what `+=` adds to it or a quote right after its name ends it with, a `~` as the `HOME` the line set, a link it makes,
> an element of zsh's `aliases` or `functions` table, judged as the line it is, braces in the command's place, which
> make several words of it, a brace sequence, a comment only where a word begins, a pipe or a connector a newline or a
> comment follows, a text given on a descriptor other than the standard input, which does not replace it, a group given
> its input at its close, zsh's table that maps a name to a program and the folders a bare name is found in, which the
> line may set (a builtin runs as itself either way), a program named by its path, and a substitution inside the
> brackets of a quoted word, judged as its own command in the places a builtin or an assignment evaluates it (a name, a
> number, an assignment) and as text where a program only takes it as text, a wrapper such as `bash -c`, `env`, `xargs`,
> `xcrun`, `uv run` or `npx -c`, zsh's `-` before a command, a `trap` and an `alias`, whose line is judged where it is
> defined, the settings and variables that make git or another program run a command line, and the line a program it
> does not know is given with `-c`, `-e` or `--command`, item 1250), compares paths, and the names of commands, without
> case and without the version a shell or an interpreter carries in its name (`RM -rf`, `SUDO` and `CURL … | SH` run the
> commands of the lower-case names on this Mac's file system, item 538; `perl5.34` is `perl`), and treats what it cannot
> read (a command named by a substitution or a pattern, `eval` of one, a setting of git it does not know, a line it
> cannot parse, a C shell's line, `csh` and `tcsh`, what a shell is given on its standard input that the line does
> not show and does not name as a file, such as another program's output, item 4249) as a destructive step outside the
> workspace, which every preset asks about. How it reads is checked against zsh itself: a test runs the lines that
> fooled it before in a real zsh whose only programs are recorders, and every recorded delete outside the workspace
> or read of a protected file must be a line a preset asks about (items 1250, 4073).
> A line longer than 16,384 characters is not read outside yolo and free mode (item 2648): the guard's time grows
> faster than a line's length on some shapes, so `shell`, `terminal_open`, a `terminal_send` whose submitted line is
> longer (with what earlier calls typed on it), `wait_until`, a command schedule and `applescript` (whose shell lines
> the guard reads; the limit is on the whole script) refuse it before reading it, and the refusal says to write its
> content to a file with `write_file` and run that file with a short line. In `supervised`, `ask` and `auto` alike
> that is a refusal of the step, not a question, so the run goes on another way. A `yolo` run and every run while free
> mode is on read such a line whole and decide it as before; for a `shell` call the daemon's log keeps how long the
> guard took on it (`shell_guard_long_line`). A line of any length whose reading runs past five seconds of the
> reading thread's own processor time is refused in every mode, yolo and free mode included (item 4251): a short
> line can nest its reading past any count of characters (an `eval` of a variable that evals twice, level on
> level), and past the limit it is not judged high and unread — which yolo and free mode would run, a payment
> behind it included — but refused before anything runs, with one plain sentence: the line is too tangled for the
> guard to check, write it as several simple ones instead. The limit is the reading thread's own time, so waiting
> does not count; a slower or busier processor takes longer over the same line, so one near the limit may be refused
> on one run and judged on another. No ordinary line comes near it (the guard's ordinary commands took 3.4 ms at
> most, measured 2026-12-25); a line read within it is judged exactly as before. A shorter line that would still
> take that long is asked about instead of read to its end: one that may give a command more than four inputs, or
> hands its shells more than four times its
> length to run (item 4073; where the line is read a second time with the variables of an `eval` filled in, a text
> handed on again in the same place counts once, item 4152).
> What git is given to write or to run is read too (item 1301): the file or folder a `git diff|log|show --output`,
> `archive -o`, `format-patch -o`, `bundle create` or `checkout-index --prefix` names is judged as a redirect to it, and
> the command line of `rebase --exec`/`-x`, `bisect run`, `submodule foreach`, `filter-branch --*-filter`, `grep -O`,
> `difftool -x` or `--upload-pack`/`--receive-pack` as the same line under `bash -c`; `git rebase -i`, `git bisect
> start` and a diff into a workspace file stay as they were. An option spelt in git's shortened form (`--out=...`) is
> not read. A path inside a workspace repository's `.git` that such an option names is judged as any workspace path.
> A program that is handed a command line by an option or a command of its own is read for it (item 1302), and the
> line is judged as the same line under `bash -c` is: `sqlite3`'s `.shell` and `.system` (in an argument, a `-cmd`
> value or on its input) and the `|command` of `.import`, `.output`, `.once` and `.read`; the shell escape of an Ex
> command given to
> `vim`, `nvim`, `vi`, `view`, `ex` with `-c`, `--cmd` or `+` (`!cmd`, `:!cmd`, `r !cmd`, `%!cmd`); the `shell-command`
> forms of Lisp given to `emacs` or `emacsclient` with `--eval`, and any other Lisp form that starts a program (asked
> about, since its program and words are not read); `tar`'s (also `gtar` and `bsdtar`) `--use-compress-program`/`-I`,
> `--to-command`, `--info-script`, `--new-volume-script`, `--rsh-command` and `--checkpoint-action=exec=`. `sqlite3`
> queries, `vim` and `emacs` without those options and ordinary `tar` use keep their verdicts. Not read: what these
> programs load or run from a file (`vim -S`, `emacs -l`, `sqlite3 .read file`, `.load`), vim's `:call system()`,
> `:terminal` and its script languages, and a `sqlite3` file written by `.output` or `.backup`.
> A command line a variable or an option hands to a program counts as the running of a program, also when a shell in it
> only reads (`sh -c id`, item 4109), unless it is one plain command that only reads: git's ssh, pager and editor
> variables, `PAGER`, `LESSOPEN`, `rsync`'s `-e`, `ssh`'s `ProxyCommand` and `LocalCommand`, `scp`'s `-S`, `sort`'s
> `--compress-program`, `man`'s `-P`, and git's `ext::` address, and a rule that names only the outer command does not
> decide such a line. A pager or editor named plainly (`GIT_PAGER=cat`, `GIT_PAGER='less -R'`, `GIT_EDITOR='code
> --wait'`, `rsync -e ssh`) keeps its verdict. A variable that makes a program load code (`BASH_ENV`, `ENV` naming a
> file, `PYTHONSTARTUP`, a library put into every program, git's config from the environment) is asked about, since what
> it loads is not read; an interpreter's options (`NODE_OPTIONS`, `PERL5OPT`, `RUBYOPT`) keep their verdict when they
> are everyday ones that load nothing (`NODE_OPTIONS=--max-old-space-size=4096`), count as loading what they name when
> that is a bare module or a file of the workspace, and are asked about in every other case: a file, or a folder `-I`
> looks in, outside the workspace, an option the guard does not know, a quoted spelling. A program that writes a file is
> judged by the file, whatever the program: `patch`, `ed`, `ex`, `openssl -out`, `split`'s prefix, the archive `tar`
> creates, and the GNU tools under their g-names (`gsed -i`, `gtee`, `gcp`) as the tools they are.
> An `awk` program (`awk`, `gawk`, `mawk`, `nawk`) is read for where it prints (item 1303): the target of the `>` or
> `>>` of a `print` or `printf` that is not one string literal (`> ENVIRON["HOME"] "/.zshrc"`, `> $1 ".txt"`, `> out`,
> also `> "dir/" $2`) is a file the guard cannot place, a destructive step outside the workspace that every preset asks
> about; so is a pipe (`|`) into a command that is not one string literal, and into a shell or an interpreter that is
> given no script (`print | "sh"`, also through a wrapper: `"env sh"`, `"exec bash"`, `"nohup sh"`, `"env -S 'sh -s'"`),
> which runs what awk prints. A literal target is judged as a redirect to it is, and a
> literal command as the line it is. A program that prints to standard output or reads files
> (`getline < file`) keeps its verdict; so does a `>` that compares. A program in a file (`awk -f`) is not read.
> A script the line downloads and then runs (`curl -o`, `wget -O` or `git clone`, then a shell, `source`, its path or an
> interpreter such as `python3`, also after a `cp`, an `mv` or a `ditto`, or on standard input: `sh < y.sh`, `cat y.sh |
> bash`) is judged as piping the download into a shell; a file named after an at sign (`curl --data-binary @file`) as
> that file; a script handed to a terminal app (`open -a Terminal`, a `.command` file) as a step outside Dot's sandbox,
> which every preset asks about (item 385), and outside yolo the sandbox refuses the opening itself (item 418). A word
> with a part only the running line knows (`~/.s$(echo sh)/id_rsa`, `~/Library/${X:-Safari}/History.db`, a variable
> filled with what a command prints) that begins as a protected location's path, or ends with the last names of one
> (`~/Documents/$(echo ..)/.ssh/id_rsa`), or climbs (`..`) beside a part it does not know (`$(pwd)/../.ssh/id_rsa`; the
> climb alone of a `cd` is no step), or is a word with more spellings, by variables and braces, than it reads (64; a
> program or a literal in quotes as dense as that asks too, since the guard cannot tell its braces from ones the shell
> spells out), and a command that reads every file under a folder that holds one (`grep -r secret ~`, `rg token
> ~/Library`, `find ~ -exec cat {} \;`, `find ~ | xargs cat` or `cat $(find ~ -name id_rsa)`, `cp -R`, `ditto`, `rsync
> -a`, `scp -r`, `tar` creating an archive or adding to one, `zip -r`, `diff -r`, `git grep` and `git diff --no-index`,
> `hdiutil create -srcfolder`, `rclone`, `aws s3 sync`, `gsutil`, `pax`, and what reads the names of a listing from its
> standard input: `cpio`, `tar -T -`, `zip -@`; a folder given as a glob that matches a protected location or one above
> it, `~/Lib*` and `/Users/*`, counts as that folder, and the GNU tools Homebrew installs as `ggrep` or `gfind` as the
> tools they are) are asked about in every preset (item 531), as a read that may reach a protected location. A command
> that runs in another folder by an option of its own (`env -C`, `git -C`, `tar -C`, `make -C`, `uv --directory`, `yarn
> --cwd`, `pnpm --dir`) has its words judged from there too (a line that moves between more than four different folders
> asks, each being read against every word): `git -C ~ diff --no-index .ssh/id_rsa /dev/null` names the key of `~/.ssh`.
> A recursive search reads the folder the line is in when it is given none, and which of its words is a folder is not
> told without each tool's options, so from a folder that holds a protected location (the home folder) it asks whatever
> folder it is given. It does not follow what a recursive command does inside the other folders it walks, nor the code
> of a script it runs, nor `git add -A` in a folder that holds one, nor the other tools that upload or copy a folder
> whole under names it does not know (it knows those of item 725 by name), nor a package published through an
> interpreter or a runner it does not unwrap (`python -m twine upload`, `pipx run twine upload`), nor a name looked up
> (`dig`, `nslookup`, `host`) that carries out what the line puts in it, nor what `openssl s_client` is given to send,
> nor a loop that reads what a search lists (`find ~ | while read f; do cat "$f"; done`), nor a path whose unknown part
> holds the protected folder's own name (`~/Documents/$(echo ../.ssh)/id_rsa`); the sandbox keeps those out of Dot's own
> files and of the sealed stores (the data of your browsers, Mail and Messages), not out of the rest of yours, and a
> shell can do more than any analysis can foresee. Treat Dot as a user of your account with the rights of your account:
> keep backups, keep the workspace for scratch work, and use `balanced` or `cautious` on a machine where a mistake would
> be expensive.
