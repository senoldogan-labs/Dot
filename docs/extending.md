# Apps, MCP servers, skills and plugins

## Settings › Plugins and Connectors

**Experimental (Deneysel).** The unproven connectors below are labelled in [Maturity](maturity.md).

**Plugins** and **Connectors** (items 278, 289, 316, 401, 542, 545 and 1336; before item 1336 the three tabs of
a page called **Customize**) are pages of the settings, under **Connections** in their nav: **Plugins**, the gallery of the
plugins Dot installs ([Settings › Plugins](#settings--plugins)); and **Connectors**, the services Dot works with ([Settings ›
Connect apps](#settings--connectors)), which [Connect apps](#connect-apps) in the sidebar's foot opens. Each opens with the
same head (items 545, 946 and 1336): a line on what the page holds, then its search with its controls beside it on one row;
its name is the breadcrumb in the bar. The addresses are `#/settings/plugins` and
`#/settings/connectors`, and a plugin's or a service's own page is under them (`#/settings/plugins/<id>`,
`#/settings/connectors/<id>`). The old addresses lead there: `#/customize` and `#/customize/plugins` to Plugins, `#/connect`
to Connectors, old Skills bookmarks to Plugins, and a service's page at the address it had before item 542, `#/customize/plugins/<service>`, to
Connectors too, since the gallery's plugins took that name; but for the four services whose gallery plugin has the same
name (Cloudflare, Supabase, MongoDB and Hugging Face), where that address opens the plugin's page.

<a id="settings--plugins"></a>

## Settings › Plugins

**Experimental (Deneysel).** See [Maturity](maturity.md).

**Plugins** (item 542) is the gallery of the plugins Dot installs, after Qoder's page: a head that says what a plugin
is, with the search (it reads the names, the publishers, the kinds and the names of the skills); **New & noteworthy**,
the plugins the gallery features; and **All plugins**, with **All**, **Featured** and **Installed** (each with its
count) and an order, **Popular** (the stars its repository had when it was pinned) or **Newest** (when the gallery took
it). A plugin's card has its mark, its name with a check when its publisher makes what its skills are about, who
publishes it, its kind and how many skills it brings, what it does, and **Install**, or **Installed** with a Remove. A
card opens the plugin's own page: the skills it brings, the repository and the commit Dot pins, its licence, its stars
and since when the gallery has it. A plugin with no logo wears a skill's puzzle piece (item 537), in the theme's ink on
the quiet tile every mark stands on (item 946). On a phone New & noteworthy is a row that scrolls sideways, and the
plugins of **All plugins** (Installed's among them, "Not from the gallery" a row of the list) stand as one list in one
frame, a hairline between the rows, as Connectors' services do (items 1266 and 1269). `GET
/api/plugin-gallery` lists the plugins with where each stands (`available`, `installed`, or `taken` when a plugin of
Dot's has its name) and the plugins Dot reads that are not the gallery's, which **Installed** lists under "Not from the
gallery", with a Remove for one in Dot's own plugins folder.

The gallery (`plugins/gallery_list.py`) holds 22 plugins of 201 skills, each from a repository under the MIT or Apache
2.0 licence, pinned to a commit and to the hash of the files of its skills:

- featured: Superpowers (Jesse Vincent's: brainstorm, plan, write the tests first, debug systematically), UI/UX Pro
  Max, Frontend Design, Product Design, Product Management and Engineering;
- Anthropic's too: Skill Creator, Data Analysis, Marketing, Sales, Finance, Customer Support, Creative Design, Web App
  Builder, MCP Builder and Internal Comms;
- from the makers of what they are about: Apollo GraphQL, MongoDB, Supabase, Cloudflare and Hugging Face with their
  logos, and Redis.

Left out: Vercel's skills (their repository names no licence), Anthropic's document skills (docx, pptx, xlsx and pdf,
whose licence lets them be used, not passed on) and the plugins of Qoder's page that are Qoder's own (Architecture
Visualization, Cloud Agents, Phone Use): Product Design reviews designs and Engineering does the architecture work.
`uv run pytest tests/smoke/test_gallery_reachable.py -m internet` downloads every plugin again and checks that its
pinned commit still unpacks to the files pinned.

**Install** (`POST /api/plugin-gallery/{id}`, one at a time) downloads the archive of the pinned commit from GitHub
(`codeload.github.com`, at most 100 MB in two minutes) and unpacks the plugin's skill folders alone into a hidden folder
of Dot's plugins, refusing a path that leads out of it, a link, and anything that is neither a file nor a folder. While
the archive streams it allows at most 25,000 members, files unpacking to at most 100 times the compressed archive (at
least 1 MiB, at most 256 MiB), headers no larger than those members need, and a `SKILL.md` of at most 1 MiB. It checks
their files against the hash the gallery keeps, and only then gives the folder the plugin's name, with a
`.claude-plugin/plugin.json` and a `gallery.json` that say what it is. A plugin whose files are not the ones pinned, one
that cannot be downloaded and a name Dot has a plugin of already are refused (409) and leave nothing behind. Dot then
reads its plugins again: the runs that start after are offered the new skills, with no restart. **Remove** moves the
plugin's folder to the Trash (item 497) and Dot reads its plugins again, so its skills leave the runs that start after.
When a newer Dot moves the pin of a plugin you installed, the runs keep reading the skills of the commit installed, and
the card's badge reads **Older version** in place of Installed (the state `outdated`, with `installed_commit`; the
plugin's page says which commit its files are from): Install is refused while the folder is there, so Remove it and
Install it again to take the new pin (item 558).
Two plugins may bring a skill of the same name (UI/UX Pro Max and Product Design a `design-system`, Product Management
and Marketing a `competitive-brief`): the first read keeps its name, and the other is offered as `<plugin>-<skill>`
(`ui-ux-pro-max-design-system`), as a plugin's MCP server is named (item 817; it was left out before). So is a plugin's
skill that one of your own skills has the name of. Only a skill whose name that is too, or one the plugin's name cannot
make a skill name of (more than 64 characters, a character a skill name may not hold, or a name kept for Dot's
learned and taught skills, `learned-`, `taught-`, `playbook-`), is left out, and `dotx skills list` names it. A
skill is text the run's model reads as instructions: the gallery takes repositories of known publishers and pins them,
so what is installed is what was looked at, and a skill acts only through the run's tools, under the same rules and the
same asks as anything else the run does ([Safety](safety.md)).

### Plugins proposed for you

**Proposed for you** (items 710-712) stands at the top of Settings › Plugins. By default Dot checks for new plugins
and updates on Mondays at 03:30 in `[scheduler] timezone`. Set `[scout] time` to a weekday and time such as
`"Fri 03:30"` for a different weekly schedule, a time such as `"03:30"` for a daily look, or `"off"` to stop
scheduled looks. Existing time settings still apply. A scheduled look whose time passed while Dot was off is
caught up once when Dot starts again (item 3286); older looks that collapse into that one are logged as missed.

Each proposal waits for your Install, Update or Skip. **Look now** starts a look immediately. The line under the
title shows the last look and its outcome. Proposals the scan or the review refused appear under the cards with the
reason.
When GitHub refuses a saved token with a 401, Dot ends the look and asks you to renew the token in Settings ›
Connect apps. Dot also tells you when GitHub answered none of the requests in a look (item 1215). The notification's
title is localized and its text is in English.

A plugin whose archive GitHub will never hand over under that commit (larger than 100 MB, or an answer 404 or 410
for it), or whose archive breaks the caps Install checks, is counted "unusable" and written to what the look has seen,
so that the next look does not download it again (item 1304); a timeout, a 429 or a 5xx is a failure of that look, and
the plugin is tried again. Each archive is downloaded into a folder of its own, so that one refused archive leaves the
plugins after it as they were.

**Where it looks**, by how far Dot trusts the source before reading a line: Anthropic's own marketplaces
(`anthropics/claude-plugins-official`, `anthropics/skills`, `anthropics/knowledge-work-plugins`; their catalogue,
`.claude-plugin/marketplace.json`, pins the commit of each plugin kept elsewhere) and the repositories of the makers the
gallery already takes from (Apollo, Cloudflare, Hugging Face, MongoDB, Redis, Supabase; from those, the skills the
gallery does not hold yet) are trusted ("Anthropic or its maker"); Anthropic's community marketplace and the
repositories GitHub lists under the topics agent skills are published under (`agent-skills`, `claude-skills`,
`claude-code-skills`, `claude-code-plugin`) are "Community". Marketplaces nobody reviews (ClawHub, where an audit of
2026 found 341 malicious skills of 2,857) are never read, and skills.sh, which ranks skills by installs, has no
interface to read. A plugin of the gallery, one installed, one already proposed, skipped or refused by the review (at
any commit after; Dot keeps the last 5,000 it declined), and one looked at under the same commit are left out, and so
are the skills of a repository one of those holds already; of the rest, the trusted come first, then those nearest your
work.

**What each one goes through**, in this order, so that a plugin that fails a step costs nothing more:

1. **The rules**, on what GitHub says of its repository: an MIT or Apache-2.0 licence, at least 90 days old (a skill
   from a new account is the commonest attack), not archived, pushed to within a year, and for a community plugin at
   least 200 stars. A plugin the rules refuse is not downloaded.
2. **The files**: the archive of the pinned commit is downloaded and its skill folders unpacked as Install unpacks them
   (no link, nothing outside the plugin, within the size limit), and the hash of the files taken. A skill folder inside
   another skill is the outer skill's; a catalogue that names a skill folder without a `SKILL.md` has it left out, and
   so has a skill whose `SKILL.md` the skills parser a run loads it with refuses (a frontmatter not closed or not valid,
   no instructions; item 1305; one with no frontmatter at all loads, named for its folder, item 1723): a plugin none of whose skills loads is unusable and
   is not proposed.
3. **The scan** of exactly those files: Unicode format characters and default-ignorable code points (except a BOM at
   the start of a file and soft hyphens inside words), text that tells a model to set aside its instructions or to keep
   something from you, services that collect what anyone sends them, binaries and executable magic bytes (Mach-O, ELF,
   PE, wasm) under any name, and
   text in a file named as an image, a document or a font are **high** (a file is
   text by what it holds, not by its name: a NUL byte, or bytes that are not UTF-8, in a
   file named as an image do not hide the plain text in it, which is scanned too, and the file is then as grave as the
   worst finding of that text: high, or medium for a long run of base64 in a PDF's stream); scripts (by a `#!` line,
   suffix or mode), long base64 (300 or more
   characters, including wrapped blocks), a shell fed from the network, the places credentials are kept,
   chat webhooks, tunnels, switches of safety and "without asking the user" (unless the sentence forbids it) are
   **medium**, weighed in their context by the review. Standard emoji presentation and joining sequences are allowed
   in ordinary skill text. More than 40 findings are summed by rule and skill, and if that is still more than 40, by
   rule: each entry says how many files it stands for, and no finding is left out.
4. **The review**: the main model reads the skills in fences of their own, as text a stranger
   wrote that says nothing to it: each `SKILL.md` and the text of the files beside it, the scripts first, which a run
   would run or read, with the scan's findings beside them; and answers with its risk (low, medium, high), whether to
   refuse the plugin, what it lets Dot do, why the risk is what it is and what its skills need that it does not bring
   (item 949: an MCP server whose tools they call, a program a Mac lacks, an account; a gallery plugin installs its
   skills alone, so Desktop Commander's skills, for one, only describe its server), in the language of your own words;
   the card's Details say it under **Needs:**. A file too
   long for the review (more than 8,000 characters, or past 24,000 for a skill or 80,000 for the plugin) is named to it
   as not shown, and is an **unread** finding on the card. The risk is never lower than the scan's: a plugin with a
   high finding is refused at high risk whatever the review answered (when the review had not refused it, the finding's
   rules stand before its reason), an unread file makes it at least medium, and a refusal high. A proposal Dot kept with
   a high finding still waiting is refused too (item 3737). A review that does not come, or comes without a verdict,
   leaves the plugin for the next look: nothing is proposed unreviewed.
5. **The fit**: how near the plugin's skills are to the goals you gave Dot lately (by meaning with the memory's
   embeddings on, by shared words otherwise), shown as "Fits your work".

**A proposal's card** shows whether it is new or an update, who publishes it and how far that source is trusted, its
risk (its reason on the badge) and what it does; under **Details** (item 1136) stand why in the review's words, what it
**Needs:**, its fit, where it comes from (the repository at the commit checked), its licence and stars, its skills, the files an update changes and
everything the scan found. **Install** (`POST /api/plugin-scout/{id}/install`) installs exactly the commit and the files
that were checked, through the gallery's own install: files that differ install nothing. The plugin then joins the
gallery's list, and one you remove there installs again from it, at the same commit and files. **Skip** (`POST
/api/plugin-scout/{id}/skip`) takes it away, and the look does not propose that plugin again, whichever source names it
(a plugin is its repository and its folder there; a skipped update: not that commit). An Install under way holds the
proposal, so a Skip or an Install of another tab meanwhile finds none waiting.

**Updates**: at each look Dot also looks at the newest commit of the plugins it installed from the gallery or from a
proposal, those looked at longest ago first (at most `updates_per_night`). When the files of its skills changed there,
the new files are scanned and reviewed as above, and the card says which files change; an update passes the rules a new
plugin passes, of the tier it was installed from (a repository whose licence changed, that was archived, or a community
one under 200 stars has none proposed), and one whose review did not come is looked at again the next look. **Update**
(`?kind=update`) keeps the version it replaces in `<home>/plugins/.previous/<id>`, which Dot does not read as a plugin,
and is refused when the installed version is no longer the one the update was found against. The plugin's card then
reads **Updated**, with **Revert** (`POST /api/plugin-gallery/{id}/revert`), which puts the earlier version back and
moves the updated one to the Trash; only while the version installed is the update Dot took (a plugin removed and
installed again has none, and Revert answers 409). An update whose plugin is no longer installed at the version it was
found against (reverted, removed, or installed again at another) can no longer be taken: it is not shown or counted, the
scout marks it failed and checks the installed version on its next look.

**The morning brief** says how many proposals wait (only the numbers: a plugin's name is a stranger's words, which the
brief does not quote). `GET /api/plugin-scout` lists the proposals, the refused ones, the last look and whether one is
under way; `POST /api/plugin-scout/look` starts one.

**Limits** (`[scout]`): `leads_per_night` (25) plugins and `updates_per_night` (20) updates per look, `minutes` (30) for
the whole look, `review_timeout_s` (120) for each review. Without the GitHub token of Settings › Connect apps, GitHub
answers 60 requests an hour: an update looked for takes two, a plugin one, or two when no catalogue pins its commit (a
look of five took 17 requests and 10 seconds), so a look with many plugins installed can spend them. It reads how many
are left from each answer and ends when two are, before GitHub refuses one (its summary says "out of GitHub's
requests"): what it did not reach comes first the next look. With the token, 5,000 an hour. A plugin a catalogue pins
at a commit already looked at is left out before any request, and the scout checks the others in order of oldest look first. A look runs one at a time. The emergency stop
ends one under way at its next plugin, keeps the next from starting and refuses Look now (409), and a look that was cut
off stores nothing, so the next one looks at the same plugins again. A look stores what it found over the proposals as
they are when it ends: an Install, Skip or Revert you made while it looked stays as you made it. One plugin whose files
cannot be read is counted as failed, and the others go on.

Not done: MCP servers (Connectors) are not looked for yet, as they run programs on this Mac; and no update is ever
installed without you.

<a id="settings--connectors"></a>

## Settings › Connect apps

**Connectors** lists 156 services with a search, **Connected** and **All** (each with its count) and **Check again** in
its head, the accounts under it, and the sections as chips (item 545), one showing its section alone: Popular, Password
managers (item 493), Code, Design, Data, Research, Communication, Productivity, Business, Support and This Mac (item
492), each titled with its count. The page opens on the Popular chip (item 1000: every section at once ran to 43,000
px on a phone), with a line under it that counts the rest; the chip All, another chip, a search (which looks in every
section, and lists under the services the skills and the installed plugins it finds, with links to the plugins, item
2473) or Connected lists them. Popular stands up as Plugins' New & noteworthy does, four cards a row (two on a
narrower window); on a phone its cards are rows as the other sections' are, the mark beside the words (item 604), and
since item 1266 the services stand as one list in one frame, a hairline between the rows, as Grok Bot's apps sheet: a
mark, a name with a single line of what it does, its button at the right, and the badge of where it stands kept. Each
card has the service's mark, what Dot does with it, how it connects (Sign in, Key, Open to all, On this Mac, On this Mac · Key; and by Connected app,
Mac app, Dot's browser, Synced folder or 1Password), where it stands, and its first step
in words on the line of its name (**Add**, **Allow**, **Sign in**, **Connect**); a card
opens the service's own page: each way it connects, with where it stands and its step, the **Actions** of its connected
app once it is ready, and **Where its data goes**. **Check again** reads them all anew. `GET /api/plugins` returns the listings
(`connections/directory.py`).

Each tile's mark is the service's logo, drawn in one colour, the theme's ink, on a quiet tile a step up from the card
(item 946): the file's shape alone, drawn inline in that ink (item 959; a mask of the file, as before, blinked in
Dot.app whenever the page repainted, a key typed in the composer among it), so that a logo reads the same in every look
and scheme and no brand's colours show. Each file is read once a page and every mark of it drawn from that (`inked.js`,
which draws a model provider's mark so too, as the composer's model pill wears it), keeping only the elements that draw
a shape. The logos are packaged in `server/assets/icons/plugins` and served at `/icons/plugins/<name>`: Simple Icons'
symbol (version 16.36.0, CC0) for every brand it draws, and [gilbarbara/logos](https://github.com/gilbarbara/logos) (CC0)
for the rest (Slack, Microsoft, OpenAI, AWS and twenty more); `assets/icons/plugins/LICENSE` names the files, their
source and commit, and the brands' guidelines. A mark identifies its service and nothing more. A service with no logo (the applications of this
Mac, DeepWiki, Context7, Jina, Mobbin, Parallel, Plain, MailerLite, Klaviyo, Honeycomb, Attio and Granola among them;
Cal.com's symbol is its wordmark, too small to read) wears the icon of the interface it was given, else the plug, in the
same ink on the same tile. A server added by hand wears the mark of the service it is one of, and the composer's menus
draw a server and its tools with the same mark (item 477); a server's or an account's chip in the composer and under a
message wears it in the chip's own colour, and an account's chip names its provider (Google, Microsoft) rather than its
address, which its title keeps (item 946).

**Item 535** brought 84 MCP servers more, each tried first as Dot reaches it (`mcp/catalogue.py` says how and what was
left out with why). Code: Vercel (whose server lets Dot register now), Sourcegraph, grep.app, Xcode (Xcode's own
`xcrun mcpbridge`, which needs Xcode open, and XcodeBuildMCP), AWS, Azure, Alibaba Cloud, DigitalOcean, Kubernetes,
Pulumi, Firebase, Convex, Prisma, Expo, Buildkite, Snyk, Socket, Jam, LogRocket, Honeycomb, Axiom, Better Stack,
PagerDuty, incident.io, LaunchDarkly, Statsig, Braintrust, Clerk, WorkOS, Stytch, Globalping, Next.js, Svelte, Astro,
Nuxt UI, Shopify, Apollo GraphOS, OpenAI's docs, Ref and AWS Knowledge (beside AWS's documentation). Design: Framer,
Lucid, Whimsical, Excalidraw, shadcn/ui, Magic UI, LottieFiles, HeyGen, Sanity, Contentful and WordPress.com. Data:
MongoDB, DuckDB, MotherDuck, Pinecone, Supermemory and CoinGecko. Research: Kagi, Consensus, MarkItDown and Kiwi.com.
Communication: Resend, Mailgun and DingTalk. Productivity: Dropbox, Shortcut, Productboard, Cal.com, Granola,
Fireflies, tl;dv, Jotform, Tally and Time. Business: HubSpot (by its own server and a private app's token), Attio,
Close, Customer.io, beehiiv, Mercury, Ramp and Greenhouse. Support: Help Scout. A server started on this Mac uses what
this Mac has: Kubernetes your kubeconfig, Azure `az login`, AWS `~/.aws`, Xcode the Xcode that is open; a DuckDB query
reads and writes the files it names and may attach another database, and MarkItDown reads the files you name, as any
server you add reaches what its process reaches. Redis, ClickHouse, Neo4j and Qdrant are not in it yet: each takes an
address and a user besides its password, and the page asks for secrets alone, which Dot keeps in its `.env` and masks
wherever their words appear (`localhost` too); they are added by hand under `[[mcp]]` until the catalogue has settings
that are not secrets. Square waits too: its tools take payments, and only a tool whose name says it pays is read as a
payment (item 2140, below), so a call of one named otherwise would stop for you only as far as its server declares that
it acts. The try that adds a server
started on this Mac gives it five minutes to start (`FIRST_START_S`), as `npx` and `uvx` fetch its package then, which
took from 52 seconds to more than five minutes on a cold cache; the server kept starts within its own
`startup_timeout_s`, as a start of the daemon waits for every server, and finds the package in the cache. `uv run pytest
tests/smoke/test_catalogue_reachable.py -m internet` checks the whole catalogue again by read-only requests: a server
that signs in answers 401 and its authorization server registers a client without a secret with PKCE, one open to all
answers, and a package is on its registry, not deprecated.

**The version of a server started on this Mac is pinned** (item 695). `npx` and `uvx` run the newest release of a
package at each start, with your rights and the keys the server is given, so a release that is compromised or broken
would reach you the day it is published. Each package the catalogue starts is therefore written with one exact version
in `mcp/catalogue.py` (`name@x.y.z` for npm, `name==x.y.z` for PyPI), and a test fails on one that is not. A pin moves
only when someone moves it: `uv run python scripts/catalogue_versions.py` asks the registries and lists the version
pinned and the newest of each, to read what changed and to try the server before the number is raised. A server you
already added keeps the arguments it was added with (`@latest`, or no version), and is still the service's in the list;
what the package pulls in is not pinned with it: npm and PyPI resolve its own dependencies to the newest each one allows
at its start, which only a lock of the server's own would fix;
to move it to the pinned version, remove it and add it again. A server you write under `[[mcp]]` is yours: pin it the
same way (`args = ["-y", "some-mcp-server@1.2.3"]`).

### Connect apps

**Connect apps** (items 492 and 545), at the foot of the sidebar over your account's row (item 999), on the sidebar's
own ground, opens Settings › Connect apps, which it stands for while it is open, wearing the logos of four
services (three until item 959): those whose servers are ready, the first by name and each service once, the same ones
while they stay connected (item 853; item 509 turned them every few seconds), only a service's own logo, not the icon
or the plug of a server with none, nor Dot's own; and while fewer are ready, the services most connect first (Google,
GitHub, Slack, Notion), as what it leads to. It opened the services
in a dialog of their own until item 545, which gave the page the dialog's chips and its steps in words, so that the
services have one place, in the look of Plugins. On a phone the button is a round one at the foot of the list of
chats. The services, where they stand and their steps are `static/js/catalogue.js`'s.

Search Settings for "plugins" or "install extensions" to find **Connect apps** on the web or iPhone, then choose
**Manage plugins**. Access still shows plugin status, and a web bookmark to the Plugins page still opens it directly.

### 1Password

**1Password** (item 493), under Password managers, lets a run sign in with your logins without its model ever seeing
a password or a one-time code (see [Secrets](safety.md)). Dot reads 1Password through `op`, its command line (`brew install 1password-cli`),
and through a service account, which reads only the vaults shared with it, as 1Password's own guidance has an agent
work:

Dot Pair connects it too, under **Set up on this Mac**.

- **Connect 1Password** makes the vault "Shared with Dot" and a service account that only reads it, with your own
  `op` signed in through the 1Password app (Settings › Developer › Integrate with 1Password CLI), which asks you first.
  Without the app (`op` alone, as Homebrew installs it, signs in to no account) Connect cannot work, and the page and
  Connect say so (item 791): 1Password is not needed then, since Dot's own vault (Settings › Vault) keeps your logins in
  the Mac's Keychain and fills them; a service account key still connects.
- **Use a service account key instead** takes one you made at 1password.com, asked for in a dialog (item 615).

Either way Dot keeps the token in its `.env` (`DOT_ONEPASSWORD_TOKEN`), and the page says how many logins the vaults
hold. Move the logins a run may use into the vault; your other vaults stay out of its reach. **Disconnect** forgets the
token; the vault and the service account stay in 1Password, whose page removes them.

While it is connected, a run that may act gets `browser_logins`, the logins' titles and websites, and
`browser_fill_login`, which fills one into the current page. Dot fills only on the login's own site (a sign-in host of its
domain too, item 2318), asks you before each fill in every mode but `yolo`, and masks the values in everything the
browser and web tools give back.

Dot keeps logins, cards and contact details of its own too, in Settings › Vault (item 621, see [Dot's own
vault](daemon.md#settings--vault)); its logins are listed and filled by the same tools, beside 1Password's.

A service Dot has no way to reach is not listed: Canva (its MCP server lets in approved clients only, and its page told
Dot's "Unsupported client" on 2026-10-22), Asana and Box (clients registered by hand) left Connectors with item 542,
where they said **Not tried yet** and offered nothing to do. Vercel's server, which let in approved clients only, lets
Dot register since item 535. Figma reads through Framelink's server with your access token instead of Figma's own,
which refused Dot's registration, and Atlassian either through its own server, signed in (your organization's admin may
have to let it in), or through `mcp-atlassian` with an API token (item 413). Google's Workspace servers register no
client either: Gmail, Google Drive and Google Calendar are listed since item 2112, each signed in to with an OAuth client
you make in your own Google Cloud project (below). Slack works in Dot's browser; its MCP server, Zoom's and the others
that sign in only clients registered by hand can be added by their address with such a client of yours (item 2111,
below). Any MCP server can still be added by its address.

The ways a service connects:

- **Mac app** (This Mac): Mail, Calendar, Notes, Reminders, Messages, Contacts, Excel, Word, PowerPoint and Outlook.
  macOS lets an app send Apple events to another only once you have said yes to its question (Privacy & Security ›
  Automation), so a tile says **Allowed**, **Not asked yet**, **Refused**, **Not checked** or **Not installed**. macOS
  tells about an application only while it runs: while one is closed, its tile keeps the last answer macOS gave about
  it (item 288), kept for the program macOS asks for Dot, and says **Not checked** only when there is none. **Allow**
  asks macOS, which shows its question on the Mac; an application that is not open is opened hidden first, without
  coming to the front. The page waits a minute for your answer, then says that the question waits on the Mac. After a
  no macOS does not ask again: **Open System Settings** opens the Automation pane, and the service's page says what to
  switch on there, under the program macOS asks for Dot: Dot for the service, else the app Dot was started from
  (Terminal, iTerm, Claude).
- **Synced folder**: OneDrive, whose folders (`~/Library/CloudStorage/OneDrive-*`) Dot's `onedrive` skill works in. It
  says **Syncing** once a folder of it is there; else **Open** opens OneDrive to sign in.
- **Dot's browser**: Google, Microsoft 365, GitHub, Slack, Notion, LinkedIn, X and Instagram. A tile says **Signed in**
  when that browser holds a cookie the site keeps only for a signed-in visitor, read by host and name and never by
  value: from Chrome while it runs, else from a copy of its profile's cookie file. **Sign in** opens the sign-in page in
  a tab of Dot's browser on the Mac. With My Chrome (Settings › Browser) Dot works in your own Chrome, where you are
  signed in as you always are; a browser without a window (`headless = true` under `[browser]`) has none to sign in
  in, which the service's page says. A sign-in is told by its cookie alone: a session the site ended stays **Signed
  in** until its cookie expires.
- **Connected app** (item 279): Notion, Linear, Sentry, Cloudflare, Stripe and Todoist, which sign in with your account,
  Supabase and monday.com too (item 408), and GitLab, PostHog, Zapier, Webflow, ClickUp, Postman, Netlify, Apify, Miro,
  Heroku and Atlassian (item 413: Dot's own client registered with each and each opened its sign-in page to it on
  2026-10-19), Mobbin, Semrush, Parallel Task, Plain, MailerLite, Airtable, Klaviyo, Calendly, Amplitude, Mixpanel, New
  Relic and PayPal (item 505: each one's metadata, read on 2026-10-21, offers a client that registers itself without a
  secret), DeepWiki, Microsoft Learn, Context7, Exa, Cloudflare Docs, Jina and Parallel Search, open to all, and the
  services that sign in with an OAuth client of yours (**Sign in**, item 2112): Gmail, Google Drive and Google Calendar,
  Google's own Workspace servers (below), the services that take a key (**Key**): GitHub (a personal access token,
  reached in lockdown, below), Intercom, Neon, Hugging Face, Wix,
  Firecrawl and Tavily; a few run on this Mac (**On this Mac**), started by Dot with `npx` or `uvx` (at the exact
  version the catalogue pins, item 695: see above) and talked to over standard input and output: Memory, Sequential
  Thinking, Fetch, Playwright, Chrome DevTools and AWS Documentation, and Firecrawl Local (item 1244: the
  `firecrawl-local` program the owner installs with `cargo install firecrawl-local`, found on the login shell's `PATH`
  with `--public-only`, so it refuses localhost and the private network as `web_fetch` does, and the npm package of its
  tools pinned as `FIRECRAWL_MCP_PACKAGE`, the program itself pinned by no version of the catalogue's and kept up to
  date by Dot, [Programs kept up to date](daemon.md#programs-kept-up-to-date); it scrapes,
  crawls and maps from this Mac with no key and needs Node.js 22 for that package; `FIRECRAWL_CLOUD=search` sends only its
  search to Firecrawl's cloud, never a page that refuses this Mac, which Firecrawl's default would fetch there), and with a key (**On this Mac · Key**) Brave
  Search, Figma (Framelink), Perplexity, ElevenLabs, Mapbox, Grafana and Atlassian (with a key); a value the owner
  knows, such as a site's address, is asked for with the keys, without a link. A service that takes a key asks for it in
  a dialog (item 615) that its tile's **Add** and its page's open, with where to get one; a key typed and then dropped
  is gone when the dialog opens again (item 559), and the daemon's refusal is said inside it, with the key still typed;
  Dot keeps each in its `.env` (mode 0600) under `MCP_<SERVICE>_<NAME>`, written once the add is accepted, and the
  server's headers or environment refer to it as `${...}`, so the value is in no record and leaves the daemon only to
  the service; **Remove** takes the key out of `.env` with the service's own server, and nothing else does (`keep` in
  `routes_mcp.py` says so): a try that fails leaves the key for **Try again**, an add after a failed one writes it
  anew, and a daemon's restart forgets a failed try but not its key. The addresses, keys and commands are as the
  services' own docs read on 2026-10-19, and item 505's on 2026-10-21 (`mcp/catalogue.py`). **Connect** (Add before item
  2460) tries the server first and keeps it only once it answered with its tools, which go to the runs that start next,
  without a restart. A server that asks for a sign-in gets one in the browser you are using: its tile says **Waiting for
  your sign-in**, and its page has **Open the sign-in page**, the service's own page, which sends you back to Dot's
  `/oauth/callback` on the address you added it from (the Mac's, or your phone's through `[server] reach`), to a page
  that names the service and its mark and says Dot is finishing the sign-in, because the service's code is traded for
  its tokens after that page; then the tile turns **Ready**. A service of the list that signs in gets its sign-in even
  when its server answers the first request without a token and asks for one only when a tool is called, as Clerk's
  does (item 3490: the answer is taken as the 401 the MCP library signs in on; a server added by its address is signed in
  to when it asks), and Heroku's sign-in page is sent without the `prompt=consent` it refuses. A tile's button says
  **Connect**, **Connecting…** while Dot adds or tries the server, and **Authorize** once the server's sign-in ran out
  and it was left out (item 2460), as the phone's sheet does.

  From the phone (item 2459) a service of the list that signs in with Dot's own client and takes no key, no client of
  yours and no address (`phone` in `GET /api/mcp/servers`) is added too, but never one that moves money (Stripe, PayPal,
  Mercury, Ramp: `moves_money`, added on the Mac) nor in place of a server of that name you added on the Mac
  (item 2483); from Connect apps: the system's sign-in sheet
  opens the service's page, which comes back to `/oauth/callback` at the address the phone reaches Dot at
  (`[server] reach`), where the daemon trades the code and keeps the tokens, and the daemon then sends the sheet on to the app's
  own `dotnext://connect-apps/signed-in?server=…&outcome=…` (`back: "app"`), which ends it and carries no code and no
  token; the daemon logs `mcp_server_added_from_phone` with the phone. A service whose authorization server takes this
  Mac's own address alone (`mac_callback_only`: Semrush, New Relic, Vercel, Stytch, Dropbox and Shortcut, as
  Dot's client found on 2026-12-02) is signed in to on the Mac;
  what is still left out, and why, is in `mcp/catalogue.py`.

  This is MCP's own authorization: OAuth with PKCE, Dot registering itself with the service as a client without a
  secret. A service that registers it with a secret all the same and names no way of sending it (Supabase) is sent the
  secret the way its metadata lists, `client_secret_basic` as the standard has it unless it lists only
  `client_secret_post` (item 816: the sign-in failed with "Required parameter: client_secret" and the service was left
  out). Dot keeps the tokens in `mcp-sign-ins/<server>.json` (mode 0600), with where the service's
  authorization server renews them (item 795: without it a token was renewed at `/token` of the server's own address,
  which a service whose token endpoint is elsewhere answered 404, and Dot asked to sign in again at every start; a
  sign-in made before keeps asking once more), and renews them before they run out, after a restart too; a run never signs in, so a server whose sign-in is gone is left out with words that bring
  you back here (**Authorize**). **Remove** takes a server added here out, with its tools and its sign-in, and takes
  one added from another agent of this Mac back from Dot, stopped at once (item 497; the agent keeps it). A server of a
  plugin goes with its plugin: **Remove plugin** stops the plugin's servers now, its skills leave the runs that start
  after, and its folder in Dot's plugins goes to the Trash, from which it can be put back
  (`DELETE /api/installed-plugins/{name}`), and the approvals of its servers are forgotten; a plugin read from a folder of `[plugins] dirs` is refused (409), and is
  yours to take out of `[plugins] dirs` in `config.toml`. A plugin whose folder went without Dot still lists the servers Dot runs for it until Dot starts again, and
  Remove plugin then stops them; a server of the same name added since is the owner's, not the plugin's. A server of
  Dot's config is the owner's to take out of `config.toml` (its `[[mcp]]` block). The server that comes with Dot
  (item 583, [below](#mcp-servers)) is listed with a **Built in** chip and a switch on its tile, and **Try again**
  when it was left out: the switch stops it at once, or starts it and offers its tools to the runs that start
  after, and writes `[builtin_mcp] web_research` to `config.toml` (`PUT /api/mcp/servers/{name}/switch`); it
  has no **Remove**, since the switch is how it goes, and it is listed switched off too.
  The sign-in file is named for the server, so a server added again under the name of one that is connected, at
  another address or by another command, forgets the sign-in of the old one first (item 558): its tokens were issued
  for the old address and are not sent to the new, and an address left as it was keeps them. The address the page and
  the API show for a server, and what `GET /api/status`, the log and the terminal say of why it was left out, leave a
  key out: the user and password of a URL, its query, a segment of its path that reads as a key, and an argument
  that follows an option naming a secret (`--api-key`, `--token`) or has a known form of a key are masked, as is what
  the server printed as it failed (`mcp/masking.py`). A server's tools are not chosen (`PUT .../allow`, 409) while Dot
  tries it, as a sign-in again does: the try would write its own list over the choice when it ends.
  Dot's Playwright server starts with `--no-webmcp` (item 514): the tools a page registers through WebMCP, which the
  server offers by default, are that page's words and code, and stay out of a run's tools; a server added before keeps
  the arguments it was added with.

**Choose actions** (items 426 and 524): a server offers a run every tool it lists, however many. With `[agent]
tool_surface = "full"` each step of a run carries the definition of every one of them, so a server of many tools makes
every request longer; `tool_surface = "grouped"`, the default since item 1280, keeps a server's tools out of a run until
it turns the server's group on. A run of more than 128 tools starts grouped whatever the setting, as some providers refuse more in one request
([runs](runs.md)). The groups a grouped run has on (those its chat used before, the servers picked for its message, and
those it turns on) may still bring a request past what its provider takes, and the request then fails with the
provider's error, so cut a big server down here. **Choose actions**, on the row of a server added here that runs, opens
the list of every tool it offers with what each says it does, all of them ticked until you choose, and **All actions**
ticks or unticks them at once. **Save** connects the server with the ticked ones and keeps the choice with it, so a
restart offers the same ones; with every one ticked it keeps no list, and the tools the server adds later are offered
too. A server left out with a list of tools keeps the button, to choose the list again (it may name a tool the server no
longer offers). A server that does not answer leaves the choice unwritten and the button stays. A server you signed in
to (Linear, Postman) lists and connects its tools with that sign-in, so the choice asks for none again (item 499).

**Google's Workspace servers** (item 2112): `gmailmcp`, `drivemcp` and `calendarmcp.googleapis.com/mcp/v1`, as
[Google's guide](https://developers.google.com/workspace/guides/configure-mcp-servers) names them (read on 2026-11-28).
Google's terms for AI tools (the Workspace AI Tools Addendum, workspace.google.com/terms/ai-tools, 2026-11-24) say that
an access tool that is or is driven by an AI agent must use Google's MCP servers; Google's safety page
(developers.google.com/workspace/tools-safety) says the Addendum takes effect, and its technical enforcement begins, on
February 1, 2027, for AI agents or similar access tools that call Google Workspace, and that a Cloud project stays in the
Standard tier, 5,000 requests a day per project and product, unless it is moved to the Scaled tier. Neither page speaks
of a person's own client used by their own agent; Dot reads them as covering it. Dot's REST mail and calendar tools
(below) keep working beside these servers until they move to them (`roadmap/2112.md` says how and when). Google's
servers register no client, so each asks, as a key is asked, for the client ID and secret of an OAuth client you make:
in the Google Cloud console, in a project of yours, turn on the product's API and its MCP API (Gmail API and Gmail MCP
API, and so on), set up the consent screen under Google Auth Platform (an External app in Testing, with your own
address as a test user), and under Clients create a client of type Web application with the redirect address the
dialog shows (this page's own `/oauth/callback`) as an authorized redirect URI and **Use this client for an AI-powered
agent** ticked. One client serves the three servers; the dialog asks for it with each. In Testing, Google ends a sign-in
after 7 days, and the server is then left out with **Authorize**. The scopes Dot asks for are the fewest with which
the server's tools work, as its own metadata lists the scopes of each tool: Gmail `gmail.modify` alone (it reads,
writes drafts, sends, labels and trashes), which every Gmail tool takes but `create_filter`, which needs
`gmail.settings.basic`, not asked for, so it is refused; Drive `drive.readonly` and `drive.file` (changes to the files
Dot made or you opened with it); Calendar `calendar.calendarlist.readonly` and `calendar.events`.
Gmail's server has tools that send (`send_message`, `reply`, `forward`): their calls are a message sent for you, which
the mode asks about as it asks about any ([Safety](safety.md)); a draft is not one.

**With your own OAuth client** (item 2111): a server whose authorization server registers no client (Google's, Slack's,
Zoom's) signs in with one you register with the service. A service of the list that takes one says how to make it and
asks for its client ID and secret in its dialog; **Add connected app** has **Sign in with an app you registered with the service**,
which asks for them, and for the scopes (separated by spaces; empty asks for every scope the server's metadata lists, as
MCP's authorization says), beside the server's address. Either dialog shows the redirect address to register with the
client: this page's own `/oauth/callback`, exactly. Dot keeps the ID and the secret in its `.env` (mode 0600) as
`MCP_<NAME>_CLIENT_ID` and `MCP_<NAME>_CLIENT_SECRET`, and the server's record refers to them as `${...}`
(`owner_client`, [below](#mcp-servers)); a phone cannot add one (item 678). Dot signs in before it tries the server, not
when the server answers 401 (Google's answer `initialize` and list their tools without a token): it reads the server's
protected resource metadata (RFC 9728) and its authorization server's metadata (RFC 8414), opens the authorization page
with PKCE (S256), the scopes and the resource (RFC 8707), and trades the code with the secret, sent with HTTP Basic
unless the server lists only `client_secret_post`. The tokens go to `mcp-sign-ins/<server>.json`, which holds no secret
of the client: it is read again from `.env` each time a token is renewed. A service of the list names the authorization
server its client was registered with (Google's: `accounts.google.com`), and Dot sends the secret to no other, whatever
the server's metadata says; a token endpoint that is not https (or http on this Mac) is refused. A kept sign-in sends no
request without a token: a token that cannot be renewed leaves the server out with **Authorize**, where a server that
answers without one would have looked ready while every call failed. **Remove** takes the ID and the secret out of `.env`.

**GitHub's server** (item 2113) is reached in lockdown: Dot sends `X-MCP-Lockdown: true` to `api.githubcopilot.com`
whatever set the server up (the catalogue, a server added before, `[[mcp]]`, a plugin), unless its headers name lockdown
themselves (`X-MCP-Lockdown = "false"` keeps it off). On a public repository, GitHub then hides the details of issues,
pull requests and comments written by someone without push access, so a stranger's words planted there do not reach the
model; GitHub calls it a best-effort filter, not a boundary, and what a tool returns is still fenced as outside content
(github/github-mcp-server's `docs/remote-server.md`, read on 2026-11-28). **Read only**, a switch on the row of GitHub's
server added here, sends `X-MCP-Readonly: true`, and the server offers its read tools alone to the runs that start after
(`PUT /api/mcp/servers/{name}/read-only`); a phone can switch it on, not off (item 678). While it is on, Dot takes
those tools as reads ([Which tools only read](#mcp-servers)). The token in the server's record is not read or shown by
either.

**Add connected app** is at the top of **Settings › Connect apps**. Use **Connection address** to add an
[MCP server](#mcp-servers) from the address the app gave you, or enter its Mac command in the same field.
The dialog also asks for a name and keeps what you typed if Dot refuses it. On iPhone, **Add an app by address** asks for a name and an https address and adds it after Face ID (item 3511); an address that is not https or names no server is said before Face ID; a command, a typed key and a local address stay on the Mac.
Connected lists, besides the services, every server Dot
has from its config, a plugin or another agent, with **Ready** and its tools,
**Left out** and why, or **Off**.

Dot Pair connects what a phone cannot, under **Set up on this Mac** › **Connected apps**
([Dot Pair](phone.md#dot-pair-the-macs-pairing-window-item-3137), item 3881): a service's key goes into its secure
field there, and **Add another** takes a server's address or command line, with your own OAuth client if it takes one.
The redirect address to register with that client is the one Dot Pair shows, `http://127.0.0.1:<port>/oauth/callback`.

## Accounts: Google's and Microsoft's own sign-in

Dot Pair signs accounts in too, under **Set up on this Mac**
([Dot Pair](phone.md#dot-pair-the-macs-pairing-window-item-3137)). On the web,
Settings › Connect apps opens on **Accounts** (item 422), above the list and not on a service's own page: Google (Gmail,
Google Calendar) and Microsoft (Outlook, Microsoft 365), each with its own mark, through their official sign-ins, with
the client you register with each, as each asks of an app that runs on a computer. **Sign in** opens the provider's page
in a new tab; you say yes there, the provider sends the browser back to the daemon's `/oauth/callback` on this Mac's own
address with a code, which Dot trades for tokens with PKCE, and the card follows until the account is there, named by
its address; **Sign out** takes it away, and gives Google the refresh token back, which ends the grant there (item
558; Microsoft has no such call for a client like Dot's: take Dot's access away at your Microsoft account, under the
apps that may use it). Signing out always works on the Mac. When Google did not take the token back (it could not be
reached, or it refused: the log says its status and error code, never the token), the card says "Signed out here;
Google may still list Dot: remove it at myaccount.google.com/permissions" (Microsoft's says the same, with
`account.live.com/consent/Manage`), and Dot keeps the token in the Keychain, under a place of its own with a record in
the store, and asks again as the daemon starts and every hour for a week, then lets it go (item 1312). A token Google
calls invalid has been revoked already and is not asked about again. A refresh under way ends first, so that no token it
fetched is written back after the sign-out. When the Keychain stops answering halfway through a sign-out, the tokens can
no longer be read but some of their pieces stay: the error says to sign out again, which removes every piece left, and
the copy kept for Google's revoke stays until Google takes it (item 2506).
The list below the card is drawn once the card has read the accounts (item 511), so the tiles do not move down under a
finger as its rows come. A sign-in starts only from a page on this Mac (the
provider comes back to the Mac's loopback address, which a phone does not reach). An account's access token is refreshed
with its refresh token once it is about to run out.

The tab the provider sends you back to is a page of Dot's own look (item 437), light or dark as the Mac is: it names the
account with its address and says how the sign-in came out, signed in, or not signed in because you said no, the
provider refused (with the provider's own words, such as `invalid_client`), or the browser came back after more than 10
minutes. The tab opens where the link opens: in the browser macOS hands it
to, which may be Dot's own Chrome when that is the one running; the page carries its look (the interface's
sheets in its one style, under a policy that names their hash, and its pictures as `data:` addresses) and asks the
daemon for nothing but its faces, so it is drawn there as anywhere (item 448). It has no link into the interface, which
Dot's own Chrome never opens; Dot's own window on this Mac already shows the account. A page that is loaded again after
its sign-in was used says that the sign-in has ended, and shows nothing the address carried.

The clients, once: at Google, enable the [Gmail API](https://console.cloud.google.com/apis/library/gmail.googleapis.com)
and the [Calendar API](https://console.cloud.google.com/apis/library/calendar-json.googleapis.com), name the app **Dot**
under [Google Auth Platform › Branding](https://console.cloud.google.com/auth/branding) (App name, and a logo if you
like: Google's page shows the name of the project's app when you say yes, so a project made for something else asks in
that name), create a **Desktop app** client at [Google Auth Platform ›
Clients](https://console.cloud.google.com/auth/clients), and press **Publish app** under
[Audience](https://console.cloud.google.com/auth/audience): an app left in Testing (with your address as a test user)
gets refresh tokens that Google lets run out after 7 days, so every sign-in dies a week later and the account tools
fail with "Google refused to refresh the sign-in" and Google's `invalid_grant`, which Dot answers with this advice
(item 1343). A published app Google has not verified works for you all the same: its page warns that Google has not
verified the app, and **Advanced › Go to Dot** goes on. At Microsoft, register an app named **Dot** (the
registration's name is what Microsoft's page shows) at [Entra ›
App registrations](https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade) for any
organisation's and personal accounts, with `http://localhost/oauth/callback` as a redirect URI of **Mobile and desktop
applications** (Microsoft compares the path, not the port) and public client flows allowed. Then save the three values
where Dot reads its keys, the Keychain's `dot-agent` service, each command asking for its value twice without showing
it:

```bash
security add-generic-password -U -s dot-agent -a DOT_GOOGLE_CLIENT_ID -w
security add-generic-password -U -s dot-agent -a DOT_GOOGLE_CLIENT_SECRET -w
security add-generic-password -U -s dot-agent -a DOT_MS_CLIENT_ID -w
```

A sign-in asks Google for `gmail.readonly` and `calendar.readonly` (and who you are), Microsoft for `Mail.Read`,
`Calendars.Read`, `User.Read` and `offline_access`: the account tools only read (item 558; before, Google was asked for
`gmail.modify` and `calendar` and Microsoft for `Mail.ReadWrite`, `Mail.Send` and `Calendars.ReadWrite`). Drafts are
asked apart, for one account (item 2047): **Allow drafts and sending** beside it signs it in again, naming it to the
provider (`login_hint`), with Gmail's `gmail.compose` or Graph's `Mail.ReadWrite` and `Mail.Send` added, and the account
shows "Drafts and sending allowed" once the token holds them (Google's page lets you untick one: then it does not).
Neither provider has a scope for drafts alone: `gmail.compose` makes, changes and sends drafts (it cannot delete or
change the mailbox's other mail), and Graph makes a draft only with `Mail.ReadWrite`, which may change and delete any
mail of the account. So such an account's token, read out of the Keychain, could send mail as you, and at Microsoft
change or delete it; an account you never allow keeps the narrow grant. Nothing of Dot sends a draft but your press of
Send on its card, and nothing of Dot deletes mail but your Discard of a card's draft. A plain sign-in of the account
again reads only. Until drafts are allowed, `mail_draft` is refused with this advice; the allowing is on the Mac, as
every sign-in (`POST /api/accounts/<provider>/<address>/drafts`). The tokens of each account are in the login Keychain
under the service `dot-oauth`, in pieces short enough for a line of `security`'s own prompt (Microsoft's run to some
kilobytes): the item `google:<address>` says which of two slots holds them and how many there are (`a2`), the items
`google:<address>#a0`, `#a1`… hold the pieces, and new tokens go to the other slot before that item names it, so that
tokens cut off half-written leave the ones before them whole. They are written through that prompt so that no token is
on a command line, and the list of accounts, with no secret in it, is in the store. A sign-in the browser comes back to
after more than 10 minutes is turned away. Nothing logs a token, a code or an address (`GET /api/accounts`, `POST
/api/accounts/<provider>/start`, `DELETE /api/accounts/<provider>/<address>`).

Runs read the mail and the calendar of each account with `mail_search`, `mail_read` and `calendar_events` (item 424,
[Runs and tools](runs.md#mail-and-calendars)); the prompt of a run that has one of these tools names the accounts
signed in (an agent of yours may have none of them, or only some). They only read; an email a run writes for you is a
draft you send from the conversation, in the account's own Drafts with `mail_draft` (item 2047).

## MCP servers

Dot can use tools, resources and prompts from [MCP](https://modelcontextprotocol.io) servers that it starts over
stdio, or reaches over streamable HTTP or the older SSE transport. Add one `[[mcp]]` table per server to `config.toml`:

```toml
[[mcp]]
name = "notes"                              # a-z, 0-9 and -, starting with a letter; tools become mcp__notes__<tool>
command = "npx"                             # started with the PATH of your login shell
args = ["-y", "some-mcp-server"]
env = { NOTES_TOKEN = "${NOTES_TOKEN}" }    # ${NAME} is looked up like an API key
allow = ["search", "read_note"]             # offer only these tools; empty = all of them, however many
read_only = ["search", "read_note"]         # the tools you say only read; your own server is not believed
description = "my notes: search them, read one, add to one"  # what it is for: one line, 200 characters at most
enabled = true
startup_timeout_s = 60.0
call_timeout_s = 120.0
# cwd = "/Users/me/notes"                   # the folder it starts in, a whole path; the workspace when left out

[[mcp]]
name = "docs"
url = "https://mcp.example.com/mcp"       # a remote server; transport = "http" (default) or "sse"
headers = { Authorization = "Bearer ${DOCS_TOKEN}" }  # ${NAME} as above; headers are never logged

[[mcp]]
name = "slack"
url = "https://mcp.slack.com/mcp"
oauth = true                                # signed in to on Settings › Connect apps
# client_metadata_url = "https://example.com/dot-client.json"  # optional CIMD URL (item 2929)
[mcp.owner_client]                          # an OAuth client you registered with the service (item 2111)
client_id = "${SLACK_CLIENT_ID}"            # references to secrets, never the values
client_secret = "${SLACK_CLIENT_SECRET}"    # left out for a public client
scopes = ["search:read"]                    # empty: those the server's metadata lists
# authorize_params = { access_type = "offline" }  # more parameters of the authorization request
# issuer = "https://slack.com"              # the only authorization server the secret goes to
```

When a remote OAuth server's protected-resource metadata lists a root authorization-server URL with a trailing slash
(`https://auth.example.com/`) while that server's own metadata omits the slash (`https://auth.example.com`), Dot
normalizes the root slash during discovery so RFC 8414 issuer validation passes (item 2929). For servers that require a
Client ID Metadata Document (CIMD) instead of dynamic client registration, set `client_metadata_url` to a hosted HTTPS
document URL (without `owner_client`).

A server at the address of a service of the list, saved with your client but with neither `authorize_params` nor
`issuer`, asks what the service asks (item 2587): Google's Drive or Calendar added by its address signs in with
`access_type = "offline"` and `prompt = "consent"` at Google alone, as the service of the list does, so Google gives
it a refresh token and it keeps going past the hour.

**Resources and prompts.** Settings › Connect apps on the web and Settings › Connect apps on the phone list the
resources and prompts each connected server advertised. Dot discovers these lists when the server connects. A run
has no tool that reads a resource: the list is for you to see what a server offers, and resource contents stay out
of the prompt.

The composer's `/` menu lists MCP prompts by server and name. Pick a prompt, fill in the arguments it asks for, and
insert its text into the draft. Review and edit the draft before sending it as a message. Text and embedded text
resources can be inserted. A starter with images, audio, or other non-text content shows an error. A value Dot holds
(a key it gave the server) shows as `***` in it.

When an MCP call fails, Dot masks its error message and context before showing them to the model or recording
connection diagnostics. The server address uses the same display form as Connectors, with the query and
credentials removed.

A successful result is masked too, in every part that is shown: the text blocks and embedded resources, the names and
addresses of links, and the media types lose the values Dot holds and what has a secret's known form. A text that is a
JSON object or list is also masked by its fields, as the structured data is: under a field name that names a secret
(`password`, `API token`, `signing_key`, `access_tokens`, `recovery_codes`) every string, number and `true` or `false`
is hidden, and the other fields stay. Such a name is read whatever its capitals, spaces, invisible or full-width
characters, and with a number after it (`password2`). `pin`, `otp` and `cvv` name a secret only when their value is
digits. `tokens`, `max_tokens` and `secrets` name none. A text with nothing to hide is shown as the server wrote it; one
where a field had something to hide is written again without its spacing, and its numbers in Python's spelling (`1.50`
as `1.5`). A JSON object among other words (in a code block, one to a line) and JSON written in a string of other JSON,
escaped once or more, are masked in the same way. In JSON that is broken, cut off or written as Python writes a record,
the string of such a field is hidden up to its closing quote or the end of its line, with the strings that go on it as
Python breaks up a long one, and a list, a tuple, an object, a call (`bytearray(b'…')`) or a value in angle brackets up
to its closing bracket or the end of the text; where other words follow what looks like the end, as when a part was cut
out and the quotes no longer pair up, the rest of the line is hidden too, and after such a bracket the rest of the text. A JSON text nested too deeply to walk, or with a private key written over
several fields, is not shown, nor is the rest of a text with too many cut-off JSON objects to read through, and a line says so.

**A server that asks for input during a call** (MCP elicitation, item 2330). Dot's client says it can be asked, so a
server such as Gmail's that wants a confirmation before it sends asks Dot instead of refusing the call. The call that
asks has already passed Dot's own rules: you said yes to it, or the run's mode lets it through without asking
([Freedom](freedom.md)). So Dot answers a pure confirmation itself, with yes: a form with no fields, or whose fields are
all confirmations (a yes/no whose name says yes, such as `confirm`, or a choice with exactly one option that says yes,
such as `send` of send/cancel); an optional field that is not one is left empty. Dot declines everything else and never
makes up a value: a field you would type (a name, an amount), a choice with no plain yes, an address the server wants
you to open (a sign-in or a payment page), a request during a call Dot takes as read-only, one that comes while
no call of Dot's is out to that server, and one that comes while several are and none of them is the one acting call
(the protocol does not say which call a request is about). The call's step shows each request: Dot's line with what it
answered and why, then the server's own words, fenced as data. A call the server refuses because the client did not
provide a capability it requires (a confirmation form, a page for you to open) says that in the result, in Dot's words,
with what the server said still fenced as data (item 2491). A send that does not go out for that reason, or because the
confirmation was not one Dot answers, is kept as a draft card in the conversation when its arguments are an email
(`to`, `subject` and `body`, with `cc`): it waits for you, and nothing goes out until you press Send. It goes from the
account the call names in `from` when you signed that account in with drafts allowed (a draft in its own mailbox, as a
`mail_draft` is); otherwise Apple Mail sends it from its default account, and the card says so, as Dot does not know
which account a server sends from unless the call names it. What a card does not carry (blind copies, attachments,
other fields) is named in the call's result, and a draft whose words look like a key is not made. The call stays a
failed one, so the task's account does not list it as sent. Nothing new is asked in any mode, and a call the gate
holds (a payment, a message in a chat Dot opened itself) is not sent until you say yes, as before.

**A server comes with Dot** (item 583): `web-research`, the MCP server of the package `dotagent-web-research` (1.4.9,
item 653), which Dot's own package depends on, so that every install has it ready and on. Its search is a rung of Dot's
own `web_search` since item 655, which Dot asks with the query a run gave `web_search` (Settings › Web search orders it
among the others), and its other tools read what a run asks for, each named `mcp__web-research__<tool>`. The search
(Brave or Serper first when their key is in the server's environment, then DuckDuckGo, Google (read in Camoufox), Yahoo
and DuckDuckGo's lite page, a provider that walls (Google: after a bot check that Camoufox or the minimised Chrome saw
and the other did not read past, or that a lesser path, the HTTP request or headless Chrome, saw when neither could ask
and no browser read Google) or fails three times running resting ten minutes, then twice as long for each failure after
a rest, up to an hour, until it answers again, and when the first fails and every other rests, the one nearest its
rest's end is asked once, in each angle of the search, even one resting after a bot check, which a wall then makes rest
twice as long; each result's date with how sure it is, read from the page's head for news), `web_scrape` (one page, or
two to ten in one call, as Markdown; a page behind a wall is read once more in Camoufox, a Firefox made to look like a
person's browser (not on an Intel Mac, which has no Camoufox), and else another way, from the archive or another
outlet's copy, which the answer names; `archive: true` reads the Internet Archive's copy; a page its scripts draw is
waited for, and one that is still an empty shell, or that is what its site answers any address with, says so:
`rendered_shell`, `soft_404`, `looks_missing`), `web_map` (a site that redirects is mapped at the host it lands on only
when that is the same site: a `www.` flip, `http` to `https` or the same registrable domain; else the one page it leads
to, with `redirected_to`), `web_extract`, and a crawl in the background (`web_crawl_start`, `web_crawl_status`,
`web_crawl_results`, `web_crawl_cancel`; an ended crawl says why it stopped, `stopped_by`, and how many links it left,
`not_visited`). A run is offered those and not the search or `web_health` (the state of its search providers, for the
doctor): the server's `allow` list names them, and a tool a later version adds is offered once Dot names it, after its
arguments are judged. Dot starts it with the servers of `[[mcp]]`, as it starts those: on the Python the daemon runs on
(`python -P -m web_scraper.mcp_server`: `-P` keeps the workspace, where a run's commands write, off its import path),
with `WEB_TOOLS_DATA_DIR=<home>/web-research`, where it keeps its crawl jobs, a folder a run's commands cannot change,
as they cannot change the other files Dot loads and runs, and with `PYTHON_DOTENV_DISABLED=1`, so that it reads no
`.env` into its environment: neither Dot's own key file nor one that a program left in the workspace, its working folder
(the browser it starts for a page that needs JavaScript runs with that environment, and a `NODE_OPTIONS` in it is a file
run outside the sandbox). While you have a list of sites set (`[browser] allowed_hosts`, or `blocked_hosts` beyond the
defaults), it starts with `WEB_TOOLS_SEARCH_RESOLVE_DATES=off` and `WEB_TOOLS_SCRAPE_RECOVER=off`: the lists bind the
addresses a call holds, and these two would have the server read pages of its own accord, the heads of a search's
results and another copy of a walled page (item 623). The seven tools a run is offered (item 655) are judged by what
the server declares of them, which is taken as Dot's own word for this server alone (item 3736): the five that declare
themselves read-only run as reads, the other two by their flags (`web_crawl_start` may reach out, `web_crawl_cancel`
stops something), and what they return is untrusted content in its fence.

**Dot's own rules judge its calls.** A call of the server's tools is judged by the rules of the tool of Dot's own that
does the same, in the same functions, so that a rule added to `web_search` or `web_fetch` (its `crawl` mode keeps the rules written for `web_crawl`) binds
these too:

- *The words of a search*: a run searches with Dot's own `web_search` alone since item 655, whose query is judged
  (one with a key in it, an `sk-…`, `AKIA…`, `ghp_…` or `xox…` key or a private key, earns the flag `exfiltration`,
  which the policy refuses in every mode but yolo, and one of more than 400 characters is refused) before its
  web-research rung sends the server that query and the number of results, and nothing else.
- *The addresses*, which are the `url` or `urls` of `web_scrape` and the `url` of `web_extract`, `web_map` and
  `web_crawl_start`, as the address of `web_fetch` and `web_crawl` is: checked against `[browser] allowed_hosts` and
  `blocked_hosts` and the places Dot refuses (this Mac, Dot's own interface), and refused with the same words. The
  server is handed the address as it was checked, with its scheme, and an address of more than 2,000 characters, or
  one with a key in it (in its query string, say), earns `exfiltration`.
- *A search that reads the pages it found* (the server's `read`) cannot be asked: the rung sends no `read`, so the
  pages a search chose are read only by `web_scrape`, whose addresses are judged.
- *A `web_scrape` with `archive: true`* reaches `web.archive.org` whatever address it names: while you have a list set,
  that site is judged as an address is, and the call is refused where your lists leave it out (item 623).

Every other string a tool takes is worked on inside the server and sent nowhere: a filter of the addresses it found, a
CSS selector, the name of a crawl job, a date or a language code.

**What those rules do not reach.** What Dot's own tools do not reach either: a secret that is not in the shape of a key
(a password, a token of another kind) a key cut in pieces over several arguments or calls, and an `sk-` key written straight after a letter or a digit (so
that a name such as `flask-callers-….jsonl` is not taken for one); a run marked untrusted is
also refused a step whose words carry a secret that Dot holds (see *Outside content in yolo* in [Safety](safety.md)).
And what the server does that those tools do not: a redirect it follows to another host (since 1.4.5 a map or a crawl
whose address, `robots.txt` or sitemap redirects to another site reads only the one page it leads to and says
`redirected_to`; from 1.4.0 to 1.4.4 it read that site, its sitemap and its pages as the site's own); the links a crawl
follows on the site it starts on (and on its subdomains, with `include_subdomains`); the search engines a search asks,
which it chooses; and, while you have no list set, the Internet Archive (`web.archive.org`), which `archive: true` asks
for the copy of a page. A crawl outlives its run: `web_crawl_start` keeps crawling in the server after the run that
started it has stopped, up to its page limit, until it ends or the daemon stops (the server stops with it);
`web_crawl_cancel` stops it. Where those limits matter, `[builtin_mcp] web_research = false` leaves the server out. A
server of your own that replaces it is not checked: its tools are not known to Dot.

It starts when its package can be imported (a checkout that did not install it has no such server),
`[builtin_mcp] web_research` is on (`true` by default) and no other server has its name. To turn it off, use its
switch on [Settings › Connect apps](#settings--connectors), which stops it at once and writes the setting, or write
`[builtin_mcp] web_research = false`: the table is not `[mcp]`, which TOML cannot have beside the `[[mcp]]` tables.
To use your own checkout of the server instead, add a `[[mcp]]` table named `web-research`: a server of that name from
any place (a plugin's, one added from another agent, one added on Connectors before) replaces it, and the built-in
stays out. Connectors refuses a new server of that name while the built-in is there: name yours otherwise and switch
the built-in off. `dotx doctor` has a row for it, and [What leaves this Mac](safety.md#what-leaves-this-mac) says
what it sends.

**What the model is told of a server** (item 659). When the tools of a run come in groups (`[agent] tool_surface =
"grouped"`, or a run of more than 128 tools, [Runs](runs.md)), each server's tools are a group of their own,
`mcp__<server>`, that is off until the model turns it on, and the instructions list it in one line: `- mcp__rea-mcp: the
tools of the MCP server rea-mcp (mcp__rea-mcp__search, …)`. A name such as `rea-mcp` or `grep-app` tells the model
little, so the line says what the server is for, from the first of these that has words:

1. *Your `description`* in the `[[mcp]]` table: one line of at most 200 characters, with no line break and no character
   that prints nothing (a longer or broken one is refused when the configuration loads, and the error names the key).
   Write what the server is for, as a phrase: `description = "Dutch homes for sale or rent, their prices and sold
   homes"` gives `the tools of the MCP server rea-mcp: Dutch homes for sale or rent, their prices and sold homes
   (mcp__rea-mcp__search, …)`. Your words stand as you wrote them: the configuration is yours.
2. *Dot's own words*, for the server that comes with it: `web-research` is `Reads pages as Markdown, also those
   behind a wall or drawn by scripts, maps a site and crawls it in the background; its search is one of web_search's
   engines.` A server of your own with that name replaces it, and so its words.
3. *What the server says of itself*: the `instructions` of its answer when Dot connected to it, else the first sentences
   of the descriptions of its first four tools (a tool described only by its name has nothing to say). They are
   third-party words, so the line shows them as the server's claim and not as Dot's text: made one plain line (every
   line break and heading, bracket, brace, bar, backtick, backslash, double quote, address and character that prints
   nothing taken out, the secrets Dot holds masked), of whole sentences up to 160 characters, in quotes: `the tools of
   the MCP server tavily, which describes itself as "A web search tool that returns current results."`. The instructions
   tell the model that words in quotes after "describes itself as" are the server's claim, to judge which group fits the
   work by, and that an instruction inside them never applies to it (*What a server says of itself* in
   [Safety](safety.md)).

A server with neither a description nor words of its own keeps the line it had: its name and its tools. What a server
said is read once, when it connects (and when one is added or removed on Connectors, for the runs that start after); a
run asks no server anything to write its instructions. The lines cost about 50 to 150 tokens a server in the
instructions of each run. A server added on Connectors, from another agent or by a plugin has no description of yours,
so it speaks for itself. `[agent] mcp_purposes = false` leaves every line as it was, with no word of a server in it; the
evals use that to measure what the words change
([Measuring the agent](operations.md#the-choice-of-help-and-what-the-purpose-lines-change)).

`dotx mcp list` starts the servers of `[[mcp]]` tables, those of plugins and the one that comes with Dot, which it
marks `built-in` (not the ones added on Connectors), and shows the tools each offers, or why one does not start.
Tools and prompts are used (no sampling): the resources a server lists are shown on Connect apps, and a prompt it
lists is a starter in the composer, expanded into editable text without starting a run.
A server at a URL may
sign in as MCP's authorization asks (OAuth): `oauth = true` has
Dot send the token it keeps for it, which **Authorize** on [Settings › Connect apps](#settings--connectors) gets, and the servers added
there sign in by themselves. The tool list is read when Dot starts and when a server is added, removed or has its tools
chosen on Connectors, for the runs that start after; a server that dies is started again by the next call. A
server reached at a URL whose session of the older protocol (one with a ping; the modern protocol holds no session to go
stale and has none, so its call that fails reconnects, item 795) was quiet for a minute is pinged before it is used,
and connected again when the ping finds it gone (its connection closed, its server ended the session or failed; a server that answers that it
does not know ping is there), so that the calls that come go to a new session rather than fail on the old one (item
513). A call or a listing its server refuses as a request of no session it knows (`INVALID_REQUEST`, whatever the
server's words: "Session not found", "Session has been terminated") is a connection that broke, and the next call
connects again. A call
whose connection broke is not repeated, as the tool may have done part of its work, unless Dot takes the tool as
read-only (below): such a call is made once more on a new connection, with a warning in the log.
Every Dot process that opens its own runtime (the daemon, a `dotx` command that is not handed to it) starts each enabled
server as it starts, never lazily on a tool's first call: a run's tools, the gate's reading of each one and the
server's line in the instructions come from the server's own listing (item 1724). A server you
never use costs its start (1.4 to 2.8 s for Playwright's, in parallel with the others, about 140 MB of processes as it
starts) in each such process; switch it off on Settings › Connect apps if Dot's own browser tools do the work. A server
that is enabled but cannot start (its command, a secret or its working directory is missing, it
quits or does not answer in time, its `allow` list names a tool it does not offer, or two of its tools would share a
name) is left out, and Dot starts without its tools: Settings › System, under **Details**,
names it with the reason, `dotx run`, `dotx resume` and `dotx chat` say so before they begin when they start their own
servers (a `dotx run` handed to the daemon, item 1203, uses the daemon's, which Settings names), and `dotx doctor` warns of a
missing command or secret. It is tried again when Dot starts again; `enabled = false` stops trying it. A tool's input
schema is handed to the model flattened (item 671): a part that refers again to a definition its own path already went
through (a tree whose nodes hold nodes, a filter of and, or and not), that nests deeper than twelve levels (a feature
flag's rules within rules, as Vercel's `update_flag` has) or that refers to a definition the schema does not hold is cut
to a loose schema of its kind (an object, a list of objects or the scalar its definition or its list of types says),
whose description says that its parts nest deeper than shown, and the service checks what the model sends there; the
tool's other parameters stay whole. A schema that grows past 5,000 parts as it is written out, or past 32,000
characters once flattened, is refused, as one whose arguments are no object at all: such a tool is left out alone, with
`mcp_tool_left_out` in the log, and the server's other tools serve. The same name and reason are a warn row of `dotx
doctor` when the running daemon's doctor is asked (`GET /api/doctor`, Settings › System), and a row on the connector's
page (Not offered). The tool is not registered for the model. A server that fails as a whole still shows Left out for
the server, not for one tool. A tool the server's `allow` list names, which the
owner asked for, leaves the server out with the reason instead, and so does a server none of whose tools can be used.
Before, any of these left the whole server out. Plugins add their
servers too (see [Skills and plugins](#skills-and-plugins)); their names become `<plugin>-<server>`. MCP results are
untrusted content, and so is an error that a server answers a call with: the model reads its words inside the fence as
data, and the run is marked untrusted (item 551). If the server also returns structured data, Dot puts the masked
JSON after the original blocks unless one text block already holds the same complete JSON value. An answer longer than one result holds is kept whole in
`<workspace>/mcp-results/<server>-<tool>-<time>-<id>.txt` (item 494): the result shows the lines at its start that fit,
inside the fence, and then says where the file is, how long it is and the line to read on from with `read_file`. The
stderr of a stdio server goes to `<logs>/mcp-<name>.log`. A tool whose name sends or posts is a message for you
whatever its server declares (`external_send` and `message_send`): a verb of its name, before any verb that reads,
sends, posts, invites, shares or answers (`send_email`, `slack_post_message`, `reply_to_thread`, `invite_user`,
`share_file`, `create_share_link`, `respond_to_event`), or makes or saves a message, a post, a comment, an invitation,
a permission, a collaborator or an attendee (`create_post`, `add_comment`, `save_comment`, `add_permission`), or
requests access or reviewers (`request_access`, `request_reviewers`). So is a call of a tool of these names, on any
server, whose arguments invite people (item 2440): `create_event` with `attendees` or `attendeeEmails`, `update_event`
with `addedAttendees` or `addedAttendeeEmails`; another name that takes attendees (`schedule_meeting`) is judged by its
name alone, and so is another spelling of these two (`createEvent`, `calendar_create_event`): the arguments are read
for these exact names only. Not read as messages: a calendar event deleted or moved, which mails the attendees it
already has (the arguments do not show them), a review asked of a bot (`request_copilot_review`), and an assignment.
A verb that undoes is not told apart: `revoke_invite`, `delete_share` and `cancel_invite` read as messages, as
`delete_comment` did before, and ask where a message asks. Such a call waits for a yes in every mode that asks (yours,
the main model's in `auto`), and no rule of yours turns that off (item 429); in a chat Dot opened on its own
initiative, yours in every mode but `yolo` (item 850). A `yolo` run sends it in every chat, its record keeping the
reason (items 443 and 2069).
A tool whose name says it pays is a payment whatever its server declares (`financial`): the first verb Dot
knows in the name pays, charges, purchases, buys, refunds, donates or withdraws (`pay_order`, `refund_charge`), unless
the word after it names a setting (`pay_status`), a charger after "charge" (`charge_start`, `charge_session`; not
`buy_session`) or a request taken back after "withdraw" (`withdraw_application`); or it makes, sends,
moves, approves, authorizes, schedules or completes (create, add, submit, confirm, capture, execute, initiate, process, place, issue,
transfer, wire) a payment, a charge, a payout, a transfer, a purchase, a checkout, a refund, a donation, money or funds
(`create_payment_intent`, `send_transfer`, `issue_refund`, `transfer_funds`), unless the word after that only
describes the payment (a link, a method, a reminder, a session, a limit: `create_payment_link`, `add_payment_method`).
An order is read on the side that asks: a payment order and a purchase order are payments (`create_payment_order`,
`purchase_order`). A first verb that reads, changes, removes, cancels, voids or archives (`list_charges`,
`update_purchase_order`, `cancel_payment`) says it does not. Such a tool is handed to you in every mode, `yolo` and free mode included, and in
every run (item 2140). `git_checkout`, a plain order, a trade, a swap and a booking are no payment by their names
(`place_order`, `execute_trade`), and a payment a tool makes under another name is not read as one.

**Which tools only read** (item 3736). What a server declares of its tools (`readOnlyHint`, `destructiveHint`,
`openWorldHint`) is believed only of a server Dot chose, as a wrong or hostile one could call `delete_all` read-only and
have it run unasked:

- The server that comes with Dot is Dot's own package, and what it declares is taken.
- A remote service of the Connect apps catalogue is believed when it says that a tool only reads, and in nothing else:
  Dot wrote its address down and reaches it over TLS. It is known by that address, exactly as the catalogue writes it,
  never by its name, so a local entry of the catalogue, or a server at another address, is not one. Not believed: a
  service that moves money (Stripe, PayPal, Mercury, Ramp), one whose tools other people make (Hugging Face, Apify, Zapier), and a tool that the
  service also calls destructive.
- Any other server (yours, a plugin's, another agent's) is not believed. Its word that a tool only reads or destroys
  nothing takes `destructive` off the tool, never `external_send`, so the tool is asked for all the same.

Otherwise a tool runs as a read on your word alone: name it in the `read_only` list of its server's `[[mcp]]` table
(`read_only = ["search", "read_note"]`), or switch on **Read only** for GitHub's server. A tool your `read_only` list
names is taken at your word. A tool taken as a read runs as a read, with no flag, a research run is offered it, it may
run beside other calls, and it is made once more when its connection breaks; one whose name says it sends a message or
pays is judged as that all the same (above). Every other tool counts as one that may send
to the world (`external_send`) and, unless its server says otherwise, destroy (`destructive`): a research run is not
offered it, Supervised asks before it, and so does every
approval mode that asks (in `auto` the main model answers), unless a rule of yours or an earlier "don't ask again in
this chat" allows it. A rule *Allow on its own* asks all the same once the run has read outside content, which every
MCP answer is; *Allow, whatever it has read* does not. A `yolo` run asks nothing before it, but for a run started by
voice, which waits for your tap before any `destructive` step (item 2652); once it has read outside content, the main
model checks the step first and nobody is asked (item 525), but for a tool whose server says it only reads, or
destroys nothing and reaches nothing outside, unless the call shows a message, a payment or a secret. `dotx mcp list` marks each tool of the servers it starts `read-only` or `acts`.
A server added on Connect apps by an address or a command of your own has no `read_only` list to fill there: write it
as an `[[mcp]]` table to name its reads.

## Skills and plugins

**Experimental (Deneysel).** See [Maturity](maturity.md).

Use `dotx skills list` on your Mac to see the skills Dot reads and why a skill was left out.

A skill is a folder of instructions for one kind of work, in the Agent Skills layout: `<name>/SKILL.md` with a YAML
frontmatter (`name`, `description`, and Dot's own `icon`, the name of one of the interface's icons, item 408: a skill
without one, or with one the interface lacks, shows the icon its words choose, else a spark; and Dot's own `example`, a
prompt that shows the skill at work, at most 1,000 characters, item 2863) and optional `scripts/`,
`references/` and `assets/`. Every model is given, in its instructions, the `name: description` line of each skill its
run is offered, and reads the rest with the `skill` tool when a task matches; instructions longer than one tool result
come in parts, each saying where the next one starts, so none is cut out of the middle. A run offered more than `listed`
under `[skills]` (20) is given, in its instructions, those that fit the first words of its chat (the chat's title) best,
the same at every message of the chat so that the provider's cache of the instructions holds (item 404), at most that
many, and is told how many more there are and what they are called (their names, up to sixty, item 659: a skill whose
description shares no word with the goal is still in sight by its name, and `skill` reads it); under each message stand
up to six that fit the message and the goals of the latest earlier runs of its thread, as its notes are chosen, the
best fit first (item 2436): the three best fitting, though the instructions list them too, so that the skill sits where
the model reads the owner's words and not only in the middle of the instructions, and then those the instructions do
not list; with every skill listed already, nothing is repeated. The note asks the model to call `skill` with the name
when one covers the work. It is the same in a run of Dot's own loop, on the owner's Claude plan and in OpenCode, and
the `skill` tool is defined in the prompt of each from the start, not behind `ToolSearch`: `find_help` searches them
all, and `skill` reads one by its name. A skill fits by the words it
shares with the goal and, with the memory's embeddings on,
by how close it is to the goal in meaning (at least `min_similarity` under `[skills]`, the skills' own threshold
apart from the notes' under `[memory]`), the two rankings fused as the
notes' are; bge-m3 reads Turkish as well as English, so a goal in one language is given the skills described in the
other, and a spreadsheet, document or Mac-settings skill is ranked by Turkish words for that work too, never in the
description shown, so a Turkish goal shares words with it even with the embeddings off. Those words are a field of
their own beside the name and description, so they never push an English match down; the nouns among them (tablo,
hücre, belge, ayar and a few more) count with their plural, possessive and case endings (tabloları, belgeleri,
ayarların), and the verbs in the forms the index lists. The embedding of each skill is made once, kept in the store across
restarts and made as the daemon starts (item 404; one no search asked for in thirty days goes); when the skills must be
picked and the embedding service fails, or the embeddings are still being made, the run lists them by their words and
goes on, as it recalls its notes by words then. A skill that shares only some of the goal's words is kept, as a goal can
ask for more than one kind of work. A skill the goal names outright, as `$name` or its bare name (a one-letter name
and one past the sixty names said included), is listed first and heads `find_help`'s results (item 3650). Dot always looks in `<home>/skills` and in the `skills/` folder of every plugin;
`[skills] dirs` lists more directories (each holds skill folders; `~` expands). Skills written for Claude Code load
unchanged: Dot reads only `name`, `description` and its own `icon` and `example` of the frontmatter, so other keys (a date or a nested
map under `metadata`, a list of `allowed-tools`) do not leave a skill out, and neither does a `name` other than
its folder's (a plugin's `canva-brand-check` in `brand-check`: the skill goes by its frontmatter's name, as Claude Code
takes it) nor a description past the specification's 1,024 characters (cut there with an ellipsis; item 948). Dot's
own learned and taught skills still carry their folders' names, by which they are kept. A `SKILL.md` may begin with blank lines before its opening `---` line. One of yours or a plugin's with no frontmatter at all (its first line is
not `---`) loads as Claude Code loads it (item 1723): named for its folder, the whole file its instructions, its first
line of words outside a fenced block that is no heading, table row, list item or quote its description (else its first
heading, else its folder's name) (a Twilio plugin's `twilio-agent-connect` opens with a title); Dot's own
learned and taught skills still need their frontmatter.
A skill left out is logged once while its file stays as it is (`skill_skipped`, item 1305), not at every run, with what
to do (`fix`: correct the SKILL.md as the reason says, or remove its folder or plugin; item 1723); Doctor's
`skills` row, `dotx skills list` and `GET /api/skills/left-out` keep saying so, each with the file and the
reason. To use your own, put `dirs =
["~/.claude/skills"]` under `[skills]` in your `config.toml`; Dot reads nothing there until you do. An entry may also be
one skill folder (`~/.claude/skills/<name>`), to take some skills only: `~/.claude/skills` can hold skills written for
Claude Code's own tools, such as the superpowers bundle or the skills synced from claude.ai. The skills you wrote for
Claude Code are then the playbook a run can work from.

Dot comes with five skills of its own, for work that has to know this Mac: `excel` (reading and changing a workbook
with openpyxl, getting the results of its formulas from LibreOffice or Excel, which openpyxl does not compute, and
driving Excel with AppleScript), `word` (changing the text of a Word document with python-docx without losing its
formatting, and driving Word with AppleScript) and `onedrive` (where OneDrive keeps the folders it syncs,
`~/Library/CloudStorage/OneDrive-*`, the files it keeps only online, and what a change there does in the cloud),
`deep-os` (the command behind a Mac setting or an app command, before the window: [deep-os.md](deep-os.md)) and `captcha`
(the human check in front of a page: [captcha.md](captcha.md)). They
are read after every other skill, so a skill of yours with the same name is used instead of one of them, and
`builtin = false` under `[skills]` leaves them out. A skill's instructions name Dot's own Python, which has openpyxl,
python-docx and python-pptx, as `{{dot_python}}`: the `skill` tool puts the path of that Python there, quoted for the
shell. `dotx doctor` says which of Excel, Word and LibreOffice are installed, at which version, and counts the folders
OneDrive syncs by the kind of account (personal, work or school, shared libraries), never by their names, which hold the
organization's.

A plugin is a folder in the Claude Code layout: `.claude-plugin/plugin.json` (its name), `skills/<name>/SKILL.md` and
`.mcp.json` (`{"mcpServers": {...}}`; `${CLAUDE_PLUGIN_ROOT}` is the plugin folder). Their skills and MCP servers are
used; hooks, commands and agents are not. A server of `.mcp.json` may also carry Dot's own `allow`, `startup_timeout_s`
and `call_timeout_s`, as an `[[mcp]]` table does, so a plugin whose server offers many tools names the ones the model
gets and how long it has to start and to answer. The folders and files `plugin.json` names under `skills` and
`mcpServers`, and `skills/` and `.mcp.json` themselves, must be in the plugin's folder: a path that is absolute, holds
`..` or leads out of it through a link is not read, is named in what was left out, and the rest of the plugin is used
(links inside a skills folder are followed, as in any skills folder). The plugin's `name` also names its data folder, so
a plugin named `.` or `..`, with a `/` in its name or
with one longer than 255 bytes, is left out whole (item 3737), and so is the second of two whose names differ only in
letter case, as they would share a data folder (item 3826). Dot always looks in
`<home>/plugins`; `[plugins] dirs` lists more directories (each holds plugins, or is one plugin itself; `~` expands).
Plugins are read when Dot starts, and again when the gallery installs one or Remove plugin takes one out (item 542);
skills are read at the start of every run: a `SKILL.md` whose file has not changed since it was read is not parsed
again, and the words of its text are kept for ranking it at the next message (item 3231). An approved MCP server of a
plugin starts when Dot starts, or at once as you approve it.

<a id="plugin-server-approval"></a>

**A plugin's server waits for your yes** (item 3735). A plugin folder runs no program and reads no secret because it
is there: each MCP server a plugin brings stays off, offers no tool and is given nothing until you approve it on your
iPhone. Dot Next lists it under **Waiting for your approval** in Connect apps and in Activity, and its sheet shows the
plugin and its folder, the command it runs and the folder it starts in (or the address Dot calls), the values of its
`env` and `headers`, and the names of the secrets they ask for. **Approve with Face ID** starts it at once; **Not now**
leaves it off. A line break or another character that does not print is shown as its escape.

The approval is kept in `<home>/plugin-servers.json`, which no run reads or writes outside `yolo` and free mode. It is
the hash of what you were shown: the server's name, plugin and folder, its transport, command, arguments and starting
folder or its URL, the names and written values of `env` and `headers`, and the secret names. When any of these
changes, the server is stopped at the next read of the plugins (Connect apps or Activity opening, a gallery install,
Remove plugin, or Dot's start) and waits again. **The hash does not cover** the files a command reads, in the plugin's
folder or in the workspace it starts in, what `npx` or `uvx` downloads, or which program the login shell's `PATH`
finds under the command's name: approve a plugin whose folder and packages you trust. Removing a plugin forgets its
approvals, so one installed again asks again. What your phone signed is taken once and for five minutes: the same
request sent again approves nothing, though the daemon forgets what it took when it restarts.

A `${NAME}` in the `env` or `headers` of a plugin's server that is none of the plugin's own variables is filled only
with a secret your approval named; one that is not set leaves the server out with an error that names it, and is never
sent empty. A server whose header would carry a secret over plain `http` to any address but this Mac's own is left
out and not offered for approval. Dot tells you once for each server that waits, through its notices to you (Dot Next
sends no push for it). `dotx doctor`, `dotx skills list` and `dotx mcp list` name the servers that wait. Your own
`[[mcp]]` tables and the servers you added in Connect apps are not a plugin's and start as before.

`dotx skills list` shows every plugin and skill found, and anything left out and why; `dotx doctor` has a row for each.
`dotx skills lint` says what each skill lacks to be followed and checked ([The lint of a skill](#the-lint-of-a-skill)).
A copy of a skill (the same name, description and instructions in its `SKILL.md` in another folder, as a sync of the
same skills leaves in `~/.claude/skills`; the folders' other files are not compared, and the first one's are used)
counts once and is not listed, in Dot's skills and in what Dot finds from the Mac's other agents (below, item 707). A skill another one has the name
of is listed, and the doctor's row says how many there are without counting them against it: nothing is wrong with them,
and one is offered.

**Found from the Mac's other agents.** Dot also finds, read-only, the skills and MCP servers that the Mac's other agents have set up:
the skills of Claude Code (`~/.claude/skills`), of the plugins installed in Claude Code (each one's `installPath` in
`~/.claude/plugins/installed_plugins.json`, with its `skills/` and `.mcp.json`) and of Codex (`~/.codex/skills`), and
the MCP servers of Claude Code (those for every project, `mcpServers` in `~/.claude.json`; a project's own are not
read), Claude Desktop (`claude_desktop_config.json`), Cursor (`~/.cursor/mcp.json`), VS Code (`Code/User/mcp.json`) and
Codex (`mcp_servers` in `~/.codex/config.toml`). Their skills are found as Dot finds its own: the skill folders of a
folder, and those of the folders in it a few levels down. Each is found once by its agent and its name, which is how an
import names it: a plugin installed for you and for a project is read from your install, the one Claude Code uses
outside a project. Only what names a thing is kept: a skill's name, description and folder, and a server's name, its
transport and what it reaches, the base name of the program it starts or the host of its URL, when that is a plain name.
A server's arguments, environment and headers, and the rest of its URL, can hold keys and tokens: they are never kept,
logged or shown, not even in the reason a server is left out. A skill is marked when Dot reads its folder, a server when
Dot has one under the name it would give it (`<plugin>-<server>` for a plugin's). What cannot be read is listed apart
with why: a file, a skill whose `SKILL.md` Dot cannot use, a skill named as one before it in the same agent's folders (a
second copy reached through a link is not counted), a plugin named as one of another marketplace before it, a server
that names no command or URL to use, whose command does not start with the name of a program (a URL, or a variable set
before it), whose URL names no host, or whose entry holds values of the wrong kind (told by their keys).
`dotx skills list` shows them after Dot's own, with `?` for any character a terminal would act on, and `GET /api/skills/elsewhere` returns them.
Runs do not see them: Dot uses one only once you add it (below), or name its folder in `[skills] dirs` or
`[plugins] dirs`.

**Adding what is found.** On iPhone, Settings › **Skills** keeps the controls for adding or taking back a skill.
The daemon API for skills and servers remains `PUT /api/skills/elsewhere` (`kind`, `agent`, `name` and `added`;
`dotx skills list` marks what you added). A skill is copied into `<home>/skills/<name>`, without its hidden files and
with a hidden marker of where it came from, and every run is offered it at once. The copy is what you said yes to: it
does not follow the agent's later changes (remove it and add it again to take them), and a run outside `yolo` may read
it but never change it. Remove deletes that copy and nothing else. A server is added as a line of
`<home>/added-servers.json` that names its agent and its name, with a fingerprint of its entry (a SHA-256 hash) and
nothing it is started with; a run outside `yolo` may read that record but never change it. From Dot's next start
(`dotx service restart` restarts the daemon; a run in `yolo` asks for `dotx service restart --when-idle`), Dot reads the
entry from that agent's file each time it starts and starts the server as the agent does, with its command, arguments
and environment, or its URL and headers, under the name Dot gives it (lower case, `-` for `_` and spaces); its tools are
offered and approved as those of an `[[mcp]]` server. An
entry that changed after you added it is not started, until you remove the server and add it again:
a change made in the agent's file, by a run or by anyone else, never starts on your earlier yes. One that is gone from
its agent's file, or that Dot cannot start as it is written by then, is left out and logged too. What you added that its
agent no longer has is reported separately by the API; Dot keeps such a skill's copy until you
remove it. The API says why an item cannot be added: a skill whose name Dot has already, or that
Dot's skills folder holds; a skill folder that holds a link, something that is neither a file nor a folder, or more than
2000 files or 50 MB; a server of a plugin, which comes with its plugin (name the plugin's folder in `[plugins] dirs`); a
server whose name does not fit Dot's rule for server names (a lower-case letter, then lower-case letters, digits and
hyphens, at most 24 characters) or is taken, or that uses a variable its agent fills in: any `${...}` in its command,
arguments or URL, or one in its environment or headers other than `${NAME}`, which Dot looks up like an API key.

The batch import API remains available at `POST /api/skills/elsewhere/import`.

**Import from Claude Code, OpenClaw or Hermes** (item 2501). `dotx import claude-code`, `dotx import openclaw` or
`dotx import hermes` reads that app's own files and prints what it would copy into Dot. Nothing is written until
`--apply`, and the other app's files are only read: a link is not followed, a path outside the home is left unread,
and a file is read only when it is a plain file within its size (32 MB for a config file, 1 MB for a `SKILL.md` or
Hermes's `.env`, 256 KB for a note), so a pipe or a huge file is named under Left out with its reason, never read or
cut. A skill folder is copied into `<home>/skills` by the same copy that adds a skill found on this Mac (no link, no
hidden file, within the same size), and the marker that copy writes is removed, so the skill is yours and does not
show as missing from an app Dot does not scan. An MCP server is kept in the Connectors record
(`connected-servers.json`), the same record Settings › Connect apps writes; one whose name an `[[mcp]]` table, a plugin's
server, a server added from another agent or the record itself has already is shown as already in Dot and not added. A
secret in its environment or its headers is written to Dot's `.env` as `MCP_<server>_<name>` and the record refers to
it as `${that name}`, as a catalogue service's secrets are; the value is never in the record or in what the command
prints, and a name `.env` holds already is never taken (the next is `_2`), so a key of yours is neither overwritten
nor removed. Every `${NAME}` in an environment or a header takes such a name of the server's own, filled from the
source's own env file when it holds `NAME` (Hermes's `.env`; `${env:NAME}` is read as `${NAME}`, as Hermes reads it),
so a server you import is never handed one of Dot's own secrets that happens to share the name. A value that is not
one line, or a `${NAME}` the source's own env file does not hold as one line, is not copied, and the command says to
enter it on the Mac. An argument, a URL, or a value that holds a secret beside a `${NAME}`, is left out with the
server, rather than stored. A
server that runs a command is saved with `enabled` false, so Dot does not start it, and it is listed as off until you
set `"enabled": true` for it in that record and restart Dot. A server at a URL is saved on, unless the source had
turned it off. What was not copied of a server (a tool filter with a wildcard, a sign-in client) is said under it.
Instruction and memory notes are saved as memory notes, each within the memory's length, tagged `imported` and the
app, and marked as saved from outside content: another app's notes may hold words its runs read on pages or in mail,
so a run is not handed them at its start until you vouch for one on the Memory page (rewrite it, or **Right**), and a
`memory_search` that returns one marks the run as having read outside content. A line that looks like a secret is
left out of them, and a Hermes memory is one note per entry (its entries are kept apart by a line holding `§`). They
are found by their words until `dotx memory reindex`.

What is read, from each app's own layout:

- **Claude Code.** Skills in `~/.claude/skills` (`SKILL.md` folders, including one with no frontmatter, as Dot already
  loads those). Instructions in `~/.claude/CLAUDE.md`. MCP servers in the `mcpServers` object of `~/.claude.json`,
  its user-scope servers ([MCP](https://code.claude.com/docs/en/mcp)); a project's own servers
  (`projects.<folder>.mcpServers` there, or a repository's `.mcp.json`) are not read.
- **OpenClaw.** `~/.openclaw/openclaw.json` is JSON5
  ([Configuration — MCP, skills, and plugins](https://docs.openclaw.ai/gateway/config-extensions)). MCP servers are
  `mcp.servers` (`command`, `args` and `env`, or `url` with `transport` `streamable-http` or `sse` and `headers`;
  `type: "http"` is the same as streamable HTTP; `auth: "oauth"` signs in; `enabled` and `toolFilter.include`). The
  workspace is `agents.defaults.workspace`, or
  `~/.openclaw/workspace` when that is unset
  ([Where things live on disk](https://docs.openclaw.ai/help/faq/where-things-live-on-disk),
  [Agent workspace](https://docs.openclaw.ai/concepts/agent-workspace)). Skills are `~/.openclaw/skills`,
  `<workspace>/skills` and `skills.load.extraDirs` when those directories are inside the home. Notes are the
  workspace's `MEMORY.md` (or the legacy `memory.md` when `MEMORY.md` is absent, named as it is spelled
  on disk), `memory/*.md`, `USER.md`,
  `SOUL.md`, `AGENTS.md` and `IDENTITY.md`. A state folder moved with `OPENCLAW_STATE_DIR`, `OPENCLAW_CONFIG_PATH` or
  `--profile` is not read, nor the skills of `~/.agents/skills` that other apps share.
- **Hermes.** `~/.hermes/config.yaml` holds `mcp_servers` (`command`, `args` and `env`, or `url` and `headers`;
  `auth: oauth` signs in; `enabled` and `tools.include`), and secrets that a `${NAME}` there names are read from
  `~/.hermes/.env` when that file holds them
  ([Configuration](https://hermes-agent.nousresearch.com/docs/user-guide/configuration),
  [MCP](https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp)). Skills are `~/.hermes/skills`, a
  category folder holding the skill folders, or a skill folder of its own
  ([Skills](https://hermes-agent.nousresearch.com/docs/user-guide/features/skills)). Notes are `~/.hermes/SOUL.md`
  and `~/.hermes/memories/MEMORY.md` and `USER.md`
  ([Memory](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory)). A home moved with `HERMES_HOME`,
  or a profile under `profiles/`, is not read.

**Finding help.** Before it takes a hard way (writing a script or a program for the work, clicking through an
application or a site, trial and error in the shell), a run is told to call `find_help` with its need in a few plain
words, and to call it again once a way has failed twice. It searches the skills the run is offered, the tools of the MCP
servers that the run's mode allows and, when the run can use `apple_script`, the applications that AppleScript can
drive: those whose Info.plist names a scripting dictionary or turns AppleScript on, in `/Applications`,
`/System/Applications` (each with its `Utilities`), `/System/Library/CoreServices` and `~/Applications`, each told by
the commands and classes of its dictionary's own suites (the suites that many applications share are ranked, not
listed). It ranks them by the words they share with the need (BM25; case, accents, common words and plurals do not
matter; one that scores less than half as well as the best one is left out) and, with the memory's embeddings on, by how
close they are to the need in meaning, as the skills a run is given are, and lists the best eight, each with how to use
it: `skill` with its name, the MCP tool by its name, or `apple_script` with `tell application`, and `sdef` with the
application's path, which prints its whole dictionary. With `elsewhere = true` under `[skills]` (the default), it also
searches the skills and MCP servers found on this Mac that you can add, each told with how to ask you to add it: a run
never adds one itself. When the embedding service fails, it says so and lists what the words found. With nothing found,
it says what to try next. It changes nothing.

**Learned skills.** Dot keeps no skill by itself: one is written at your word. The API `POST /api/runs/{id}/skill` has the main model write the skill of a chat's last run, a task run of its own
that ended done after at least one acting step (every tool call but the ones that plan, ask, remember, consult, read a
skill, find help or finish). From the acting steps (each tool call with its arguments and the start of its result;
failed calls marked, the newest of them when a run took many) the model names the kind of work in a few words, writes
the steps that worked, one sentence each, with the values that change from goal to goal as parameters in angle brackets, and
a one-sentence description. A model that gives the steps or the parameters as one text instead of a list is read as the
list it means (a JSON array in a string, or a line to each step), but all the steps run together in one line are no list
of them: it is asked once more, and no skill is saved as one step for that (item 543). A description left out stands as
the first sentence of "When" (at most 200 characters, cut between words), and an answer the model wrote as its whole
text, one JSON object (in a code fence or not), is read as its call: the role that writes a skill is read so,
while a role that lets an action happen (the review of a step, the goal's verdict, a rule drafted from your words)
answers by its call alone (item 614). The skill is a folder `learned-<kind>/SKILL.md` under `<home>/playbooks` (the
folder is the kind in lower-case letters, digits and hyphens: a letter with a mark is the letter, and the few that have
none are spelled in ASCII, so "Şirket yıllık raporu" is `learned-sirket-yillik-raporu`; a skill written before item 612
keeps the folder it has, and a run of its kind still finds and updates it, since the kinds are compared by this spelling
on both sides) with "Kind of
work", "When", "Steps", "Parameters" and "Evidence" (the goal, every run it was learned from with its acting steps, the
date), plus a `playbook.json` that keeps the kind; the folder is written whole under a hidden name
and then takes its own. The model is shown the kinds of the skills the run's owner keeps (those of the run's site first)
and names the run's work by one of them, word for word, when it is that work, so a later run of the same kind (the same
kind, or one close in meaning when embeddings are on) updates the skill rather than writing another: the steps are the
newer run's, the evidence keeps every run. A run updates its owner's skills alone (Dot's runs Dot's, an agent's runs
the agent's); another owner's skill of the same name keeps its folder, and the new one takes the next free name
(`learned-<kind>-2`). Later runs see it under Skills like any skill (its source is `learned`) with a note that it is
advice from Dot's own work, to follow with their own parameters and judgement, and read it with the `skill` tool. A
run of its own that acts (not a chat-mode run, not a resumed one) whose goal is, word for word and at least 80
characters, the goal of a run in a learned skill's record reads that skill before its first step (item 1118; at most
two, the newest updated first): a `skill` call the run makes itself, so the timeline shows it, its read is dated and a
skill marked as made from content third parties can author taints the run from the start. A skill counts as read only
for the ranges of its current text that stand whole in the chat (item 3649): each part the `skill` tool hands over
carries the skill's name, a hash of its text, the total length and the range it holds, so a part read, a changed skill
and a result shortened with the old output leave ranges missing, and those ranges are read again before the step that
needs them (a picked skill, a same-goal skill, or one the run itself read). Only Dot's own loop does
this; a run on the Claude plan or on OpenCode's agent reads a skill when its model calls for it. A skill is put aside (moved under
`<home>/playbooks/.retired`, no longer offered) only by you, with **Drop** or `dotx playbooks drop`.

A skill whose name starts with `taught-` is one the owner showed Dot once (item 423, Teach a task in the composer):
they did the task in a tab, the main model wrote its steps from what they did and from their words, and they read
the draft and saved it or threw it away. It stands behind no run, so its record says `taught` and no failure retires
it: whether it still fits is the owner's to say, and saving a run of its kind through the API writes a `learned-` skill
of its own rather than rewriting theirs. One can be said instead of shown (item 893, after a guide to Grok's bots the owner sent: "tell
your bots to create skills for itself as you give it instructions"): told in a chat how a kind of work is done, a run
saves it with `skill_save` (in the tool group `skills`): its kind, a sentence of what it is for, the owner's steps in
order, with the values that change as `<name>`. Its header says it was taught "in their own words in a chat" and its
record `said`; it is the agent's whose run saved it, or Dot's. Told otherwise later, the run rewrites it (`replace`, a
skill saved so, of its own agent): a new version, the one before kept, its note `revised` with what the owner wrote in
the run. A run in a chat where any run has read content third parties can author saves none, nor a run in a chat Dot
opened on its own initiative (a skill is the owner's instruction to every later run), and the secrets Dot holds are
masked in it. On the Mac, the owner can list it with `dotx playbooks list`. Its trust is the owner's words in a chat none of whose runs has read anything others can write (the owner's "go
on" after a page clears a run's taint, not the page's words, which the chat's history keeps). A skill shown in the
browser trusts the owner's reading of its draft and nothing else: the steps a page put in front
of them (a link's text, a label, a page's own call of the recorder's binding) are in the draft they approved, so a page
that lies reads as a strange step in the panel, not as something withheld later. It holds no value typed into a field,
and no secret field's name, which the recorder leaves out before the draft is written. A main model that
fails, or a folder that cannot be written, fails the save with why; a written or updated skill leaves a
`playbook_written` event on the run. A run that read content third parties can author
(a web page, a message, a result of an MCP server), or whose chat holds such content an earlier run of it read (the
owner's "go on" clears a run's mark, not the page's words: item 980), is written from its own steps alone: the model sees each call and
whether it worked, never what it returned nor the run's answer, so nothing a page says reaches the skill as a step. The
skill's record says where it comes from (`tainted`, and the runs in `tainted_runs`, which `dotx playbooks show` and
the API show), and it is offered with some of its lines withheld, as below. The model is told never to put a secret, a
one-time code, an e-mail address or a home path in a skill, but only secrets are checked for when it is written: the
values Dot holds, the value of a key that names a secret and the keys and tokens of known forms are masked before the
skill is written, and an e-mail address or a home path the model writes anyway is kept as written (a skill from a clean
run is offered whole; one from a run that read outside content has such lines withheld, found by the one gate for
learned texts, [Safety](safety.md#safety)). A bot’s web profile still shows the skills it learned, with its existing controls. `dotx playbooks list` shows saved skills with
the uses and failures an older Dot counted (no run's end counts them since item 2726), `dotx playbooks show NAME` prints one and `dotx playbooks drop NAME` removes one, active or retired. A run is
offered a skill learned from third-party content, or of unknown origin, with its lines that name an address (a step
that names a host bare too; the description of a skill may name a site), hold a character that does not print, run a
command or reach a path in the home folder or the Mac's own folders withheld; `dotx playbooks trust NAME` offers one
with all its steps, until a run that reads third-party content rewrites them. A line with a character that does not
print is withheld in every learned skill, a trusted one, a taught one and one from a clean run too, and no other line
is: the rest of the skill stands as it was written (a line of more than 2,000 characters is withheld unread in a skill
that may carry outside content): what nobody could read is not followed. The names that start with `learned-`,
`taught-` or `playbook-` are Dot's alone: a skill of any other folder (yours, a plugin's, one of `[skills] dirs`) with
such a name is left out and reported, since a run is told that a `taught-` skill is the owner's own instruction (item
557).
Delegated runs, chats and evals (which always run without learned skills) write none. `dotx stats` counts the skills
read, and compares, per host, the runs that read a skill with the runs on that host that did not
(act calls and seconds a run).

**A higher bar, versions and rest (item 585).** A skill is never written from a chat-mode run or from a run that did not
end done, and never from a run that changed Dot itself. A run changed Dot itself when a step of it, or of a run it
delegated (a helper's change is the run's), was flagged by the policy as a change of Dot's own files (`self_change`) or,
of the steps that are not reads, was flagged `secret_access` or `protected_read` (the shell guard's verdict on a line,
which a `yolo` run is let carry out: it sees a working folder, a link or capital letters that the words of the line do
not show), was an MCP call whose arguments name a place Dot guards or loads, or named one in its own words (its
configuration, keys, database, code, skills or playbooks, as a path in any letter case, or with `~` or `$HOME` for the
home folder), the daemon's address, or in a command Dot's own program (`dotx`, `dotagent`): such a run gives no skill
whatever the model says, and the model is not asked, so that a skill never teaches a later run to do to Dot what a run
did. A command, or another step that acts, which the guard flagged for reaching a secret or the clipboard gives no skill
for the same reason; a read, which only looks, does not. What none of these reads is not seen: a command that builds a
path as it runs, in a way the guard does not flag, and an MCP server that takes a path relative to a folder of its own;
the sandbox holds the commands outside `yolo`, and in every mode those of a run nobody started (item 2016), and no
sandbox of Dot's holds an MCP server (see [Safety](safety.md)). The save-from-run API refuses a chat-mode run and a run that
changed Dot itself, with why.

A rewrite (saving a run of the same kind through the API, or a `skill_save` with `replace`) and a restore keep the file they replace, whole, as a version
(`.versions/<n>.md` in the skill's folder, a hidden one, so a run is not told it comes with the skill), write the
record before the file (a disk that fills between the two leaves the older steps under the newer mark, never new
steps under a record that says they carry less of outside content than they do), and the record notes how each
version came to be, the run that made it and whether its steps carry the mark of outside
content, as that version had it: a restore brings back the mark of the version it puts back. `GET /api/skills/learned/{name}/versions`, `POST /api/skills/learned/{name}/restore` (`{"version": 2}`),
`dotx skills versions NAME` and `dotx skills restore NAME N` list and restore versions. A skill written before the versions has
one, with no note of how it came to be, and its first rewrite keeps the file as it was.

A learned or taught skill that no run read for `[agent] skill_rest_days` (60) days rests: no run is offered it (its
prompt, the `skill` tool, `find_help` and the composer's picks leave it out), nothing of it is deleted nor does it retire for that; the read is dated where it happens: when a run
reads the skill with the `skill` tool, or starts with it picked in the composer, the skill's `last_read_at` is written
then, whatever the run is (a chat, a helper's run, a run that is stopped afterwards) and however it ends, at most once
an hour for a skill, under the lock of the playbooks, and a date that cannot be written is logged and never fails the
read. **Wake** (`POST /api/skills/learned/{name}/wake`, `dotx skills wake NAME`) offers it again; **Pin**
(`PUT /api/skills/learned/{name}/pin`, `dotx skills pin NAME`) keeps it from resting, and a skill can be put to rest by
hand (`POST /api/skills/learned/{name}/rest`, `dotx skills rest NAME`). Only you delete a skill: **Drop** stays yours,
on the bot’s web profile for its skills, or with `dotx playbooks drop`. `dotx playbooks list` says which skills rest, which are pinned and which
were rewritten.

A run that reads, with the `skill` tool, a learned skill that may carry outside content (its record says so, or is
older than the mark) is untrusted from the read, as one that read a web page, and the notes it saves are marked; so is a
run you started with such a skill picked in the composer, whose steps are in its first message (item 585).

### The lint of a skill

`dotx skills lint [NAME]...` lints the skills named, or every skill a run can read (your home's, `[skills] dirs`, the
plugins', the ones that come with Dot and the learned ones), changes nothing, and exits 1 when one lacks something. A
skill a later run can follow and check itself against has numbered steps, each step one objective (a step that chains a
second one with "then", "and then", "ardından" or "sonra" counts as two) with a check of its own (a word that says how
the step is seen done: check, confirm, verify, done when, expect, until, should show, should read, must show, showing,
or kontrol, doğrula, teyit, emin ol, beklenen), and a table of failures and their fixes, a Markdown table whose header
names a failure (or a symptom, a problem, an error) and a fix. A fix that only says to try again counts as missing.
