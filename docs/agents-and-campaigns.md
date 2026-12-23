# Bots

## Bots

**The Bots page** has two tabs: **Bots** lists Dot, your bots and your group chats together, with the ready-made bots
and teams below. **Orders** shows the work orders. The last tab is kept in this browser. **New bot** stands beside the tabs; **New team**, **Import a bot**, **Ready-made bots** and **Handoffs** are under
the "…" next to it. **Ready-made bots** (item 2327), the sidebar's bots menu and the new-bot dialog's **Start from a
ready-made bot** lead to `#/settings/agents?ready=bots`: the Bots part with the single ready-made bots shown and
scrolled into sight; the iPhone app has them under Settings › Agents too.

**The instructions writer** (item 2150) writes a bot's instructions for you: **Write instructions** under the
instructions of the new-bot dialog, of the bot editor and of the iPhone app's new bot, or **Create** with the
instructions left empty, sends the bot's name, its role line, what you said it should do (in the editor, what the
instructions box holds) and the actions it may use to the main model in one question (`POST /api/agents/instructions`,
nothing saved; a default model that answers only as its own agent, as one of Zen's free models does, cannot write it, and the writer says so). The answer is an instruction set in your language: its role and goal, its scope (what it does and never
does), the actions it should use and when (only those it has), numbered steps each with a check, how it reports, when it
asks you (before money, credentials, public posts, messages in your name, privileges or system settings, where Dot
stops for your approval anyway, so it never claims a power it lacks) and a table of failures and their fixes. The draft
is read by the skill lint (item 2090): one that lacks a check on a step or the failures table is sent back once with what
it lacks, and what the second still lacks is said under the box. The draft stands in the box to be read and edited, a
press writes it again, and the bot is saved with the text as you left it, at the next Create or Save. The prompt is one
versioned constant (`dotagent.agent.instructions_writer`, its version in the answer), and the daemon's log says each
draft's model, calls and tokens (`bot_instructions_written`; a draft for a bot with every action sends about 4,800
tokens).

A bot is a profile you make for a kind of work: a name, a role in one line, instructions, and bounds for its runs (a
reasoning level, approvals, the actions it may use (its tools); each left out takes the configured one, and **All actions**,
over the actions' boxes, means every tool, any added later too: a bot with every tool opens with every box ticked,
every box ticked saves as every tool, a bot that names each tool there is keeps them named through a save until you
tick All actions yourself, and none ticked is refused, item 512) and a look: a shape, a rest expression and a colour of
the character (see the design system); a bot has no model of its own (item 2734): its runs take the model chosen in
the chat's box, else Dot's main model; the look is picked in the editor's Look field with a moving preview, worn as a still face
wherever the bot shows, and until you choose one the shape and colour its id's hue gives it (`PUT
/api/agents/{id}/look` sets the look alone; Dot's own is the "Dot's look" card of Settings › General, kept by the daemon
for every browser: its face and **Change**, which opens the picker and Save). The sidebar puts Dot first, then your bots and group chats in one list; **New
bot** opens the editor; a bot's page greets with its face and role, takes a message for it ("Message Scout") and
keeps Edit and Delete in the bar. A bot is one conversation (item 1233, the owner's word of
2026-11-19 after Grok Bot, whose bots are each one ongoing chat: "a bot has one purpose, and its chat is used all the
time"): its home chat is the newest of the chats that are its own — each chat a message to it reached, which the daemon
binds to it (`threads.agent_id`), staying its own whichever run comes last in it, a message you send there going to
that bot alone — or, for a bot the owner chatted with before that binding existed, the newest chat of yours with
it, whose latest run is the bot's (the daemon names it, `home`
in `GET /api/agents` and `GET /api/agents/{id}`, not one a routine, a watcher, Dot's initiative, a lead's work order
or the bots' work among themselves started, nor a team's), its row in the
bots' menu of the sidebar opens that chat, and its page's box goes on in it
(item 898): to the run at work while there is one, as a steer (item 2772; a run a `dotx` command drives takes none, and the message waits in its chat's queue), and the
chat opens. **Start fresh** in the page's "…" (item
2609; it read New chat until then) is the one way to leave the conversation, on the web and the phone alike (a bot has
one chat, so nothing says New chat): the daemon's pointer moves (below), the way back hides, and the next message
starts the bot's new main chat.
**The main chat** (item 2608, the owner's "one chat per bot" of 2026-12-02): the daemon stores each bot's conversation,
Dot's too, as its main chat, a pointer per bot (`main_chat:<id>` in the key/value table, Dot's id `dot`), so the chat a bot
opens on stays the same while newer chats come. At the daemon's start a bot with no pointer gets its home chat as the
rule above names it; a bot with none gets the owner's first new chat with it (from the pages, the phone or `dotx run`;
never a lane, a team's chat, a routine's or a helper's), in the write that starts its first run. `home` in `GET
/api/agents` and `GET /api/agents/{id}` is that chat, and each chat of every list says whose main chat it is
(`main_of`, an agent's id or `dot`; an optional field of the phone's sync, so an older app still reads the list).
`POST /api/agents/{id}/fresh` is **Start fresh**: the pointer names no chat, and nothing is deleted. The chat it
leaves keeps its runs, words and their marks, and stays in the lists, the search and its link; the bot opens on an
empty chat, and the owner's next message to it starts its new main chat. A main chat deleted leaves the bot with none
the same way: an older chat is not taken for it, and the menu's row and the open page name none. A pointer counts only
while its chat is still the bot's: a chat of Dot's bound to an agent by a message to it is passed over for Dot,
whose home chat stands until its next new chat. With no chat yet, the row opens
the page, whose first message starts the conversation. In a chat with a bot, its name in the bar opens its page
(item 1234), where its role, routines and what it learned are. The box of that page has the home's Mode, Model, Reasoning and Options
pickers (item 426), starting from the bot's own reasoning level and approvals (the model starts on Dot's main one), not what this
browser has chosen for the home's box; the mode starts on Auto, as the home's does, the message's words settling it, and
`/auto`, `/task`, `/chat` and `/research` name one (item 513); the mode, model, reasoning level and approvals chosen
there go with that message, in place of the bot's own for that run, and leave the home's choices as they were. Fast
mode and goal mode are the home's own, shared with it in this browser: the bot has no bounds for them, and turning one
on there turns it on in the home's box too. The home composer offers a Bot menu once a bot exists, Dot by default. A bot made with **Create bot** meets
you at once (item 993, `POST /api/agents/<id>/welcome` with the language your browser reads): its first chat opens
with a message of the bot's own, in your language (item 1962): who it is, what it will do for you from its role and
instructions, and the one question whose answer it needs most to start. It is one answer on the main model whose goal
asks it to call no tool (the bot keeps its tools; only that sentence holds it), so it is there within seconds, on
the web page and on the phone; the goal Dot gives that meeting (a run of source `welcome`, in a chat named after the
bot) is not drawn as a message of yours, nor taken as your instruction by a reviewer, in that run or a later one of
its chat, since it holds the bot's name and role, which a run may have written. A bot that has had a chat has met
you already (409).
A run of a bot opens its system prompt with the bot's own section ("You are Scout, an agent the owner made: ..."
and your instructions), ahead of Dot's rules, which still hold; its tools are the ones the bot names plus finishing,
asking you and turning tool groups on, and the tools of an MCP server you pick for its message, or picked for an earlier
message of its chat (item 415): your pick widens the bot's bounds for that chat; a server the model only called does
not. A bot with neither `shell` nor `terminal_open` is told in its prompt that no command runs in its run, and to do
that work with the tools it names (item 936): Dot's ways of working name the shell first. A run it delegates a part to (`delegate`) is bound to the bot's tools too, without the servers picked for a
message, and carries the bot's id (item 553). Ask the delegated run to end with a `Verification:` section: the
command or check it ran and the answer. A report without one, or with one that holds no check (a word or two,
"none"), is marked as a claim (item 1065), so the sender does not close a plan
step on trust alone. The run's page names the bot in the bar's breadcrumb, with its badge, the name a link to its page (items 1234 and 1329); its rows in
the sidebar wear its face (items 1327 and 2256), and it has a row of its own among the sidebar's Bots (item 2256) and those on the home's Today strip the face. A routine can run as one of your bots (its **Bot** in Settings › Scheduled tasks, item
462; see [Memory and schedules](memory-and-schedules.md)). Deleting a bot leaves its chats, its notes and its
learned skills to Dot, and switches its routines off ("switched off: its agent was deleted"), as Dot's with no bot
named, so that none goes on firing with every tool; one you switch on again runs as Dot, or as the bot you then pick
in its form. The dialog says how many of them it switches off: the ones on. A message you queued for it goes with it
(item 899): it would start as Dot. A bot with a run at work is not deleted (409: stop its run first, or it would go on
as Dot's own), and its open work orders are cancelled when it is ("cancelled: its agent was deleted"), not left
working for a bot that is gone. No bot takes Dot's name, nor the name of another bot (read without regard to case, to the
spaces around it or to a page's escapes), made by you, renamed, imported or made by a run (item 2717): the Bots page, a
rename and an import answer 422 saying to choose another name, and the tool says the same, since a message to a name
reaches the oldest bot that has it. A bot stored before with a name another has loads and is listed as any other, a
message to that name reaches the older one, and the editor saves it under its own name and refuses only a rename to a
name that is taken. A run's bot is not made with
a secret Dot holds in its words: they are masked (item 899), and the card that asks you whether to make one shows its
tools, what it never does and its instructions, not its name and role alone. The bar of a bot's page names the bot
as the page's heading, as the tab does ("Scout · Bots · Dot"), and holds one **…** (item 993) with **Edit**,
**Export**, **Pause** (or **Resume**) and **Delete**. Edit opens the editor at the top of the page, not
where the greeting stood. **Pause** (item 465; `POST /api/agents/<id>/pause`, and `/resume`) keeps the
bot's routines from starting anything by themselves until **Resume**: the list and the page say "Paused", and its
routines' rows "<name> is paused" on their one line (see [Memory and schedules](memory-and-schedules.md)). What you send the bot, **Run
now** of one of its routines and the messages of other bots still reach it, and runs already working go on, each with
its Stop. Saving the bot in the editor, or a restart, keeps the pause; Dot is paused by switching its routines off.

On the web, a bot’s profile shows its status, the connected apps and skills it can use, and its recent chats; choose
a chat to open that exact conversation. The phone's profile leaves those out and keeps every chat behind Chats (item
3505). Open **Advanced** to get to instructions, approvals and tool settings.

The Bots tab and the phone's home use one order (item 2721). Dot stays first. Pinned bots and group chats follow in pin
order, then the ones that need you, are working or have an unread chat, then the rest. In both unpinned tiers the latest
activity comes first. The web sidebar has no such section (item 2780): its bots and group chats are rows of the one list
of the chats, newest first by their newest chat, each with its face, the pinned ones under Pinned first; its row menu
pins or unpins a bot or group in this browser without changing a chat's own pin. Hidden bots and group chats (the menu's
Hide or a swipe on the row, item 2880) stand under the sidebar's one **Hidden** fold, at the very bottom, with the chats
you hid. A bot that exists only as a member of a team (a team has it, and it has no chat of its own with you, however
the bot and the team were made) has no row of its own in the sidebar or on the
phone's home (items 2892 and 3808; `GET /api/agents` says `team_only`, one rule in `team_only_agents`): you reach it inside its
team, on the team's page and among its members, and it stays on the Bots page and in Settings › Agents. One
you chat with and one you took out of its last team keep their rows; one that waits on you shows too, and on the phone
one you pinned or with something unread. As on the phone, a bot's
routine, initiative, team hand-off and review chats do not make its row say "Working…" or show the unread dot, and a
blocked one of them counts as "Needs you" only while a question waits.

The Bots tab shows both kinds of cards in one grid, with two to four across where they fit and one on a narrow phone.
A bot keeps its face, name and role. A group chat keeps its bots' faces, its name and purpose. A card names its newest
chat and how long ago it moved, or says that it has none. **Add ready-made bots** below the list still lets you switch
between ready-made teams and individual bots. Dot's card names Dot's newest chat of its own (item 633): one that is not a bot's or a team's,
which their own cards name. How long ago keeps up with the clock while the page stays open, and the list is read again
when a run starts or ends. The card is the way to the bot's page, and says "Paused" and "Made by Dot" as the page
does; Dot's opens the chats.

A bot can start from a template (item 315). **Single bots** shows Dot's own fifteen under **Dot's own**: Sales
Outbound, Talent Scout, Paid
Media, Expense Manager, Product Performance, Bug Reproduction, Account Health, Chief of Staff, Reviewer, Research Desk,
Competitor Watch, Release QA, Copy Editor, Design Critic and Social Media, each with
its face, its role, what it needs of the Mac and
the routine it suggests. **Use template** makes the bot and opens its page; it is then a bot like any other, to
change in the editor. Twelve templates first ask what their bot's first run would otherwise have to ask you (item
876), three questions at most (Sales Outbound: whom you sell to, what you offer them, where; Release QA: which
address, which test account by its name, which steps must always work): your answers go at the end of the bot's
instructions, each after its question, under "What the owner told you when making you"; a blank one is left out, and
**Skip** makes the bot as the template has it. An answer that holds a secret is refused, as in a bot's file (a
password is asked for when it is needed). Paid Media, Expense Manager and Design Critic ask nothing and make
the bot in one click. Every template names the tools its role leans on (item 425), and its card counts them under
**Actions** (a 40 px row to tap on a phone) and lists the names a click below it, a tool this home does not have (its
group off in the configuration, or its app not here) struck through with the reason; the bot one of Dot's own makes,
alone or in a ready team, has every tool all the same (a catalogue bot has only the actions its card lists, below; item 2242, your word of 2026-11-30: every bot has all of Dot's rights until
you narrow them on its page). Every template's instructions also say that what
leaves the Mac for a person is a draft for you to send (`draft_message`, see [Drafts](runs.md#drafts)). Sales Outbound,
Talent Scout, Paid Media, Product Performance, Research Desk, Competitor Watch, Release QA and Design Critic name the
web, Dot's Chrome, files, memory, plans, pages and `draft_message`, none of which drives Mail, Messages or a terminal; a
Send pressed on a web page is an external send, under your approvals. Copy Editor names the same without the web and
Chrome. Social Media (item 2359) names what Research Desk does and `show_cards`: it shows each day's posts and replies for your accounts as post cards' drafts ([Runs](runs.md)); it posts nothing itself. Chief of Staff and Account Health add `apple_script`, the way into Mail and Calendar. Expense Manager adds it
with `shell` for the folders the receipts sit in; Bug Reproduction and Reviewer run things, so they name the shell and
the terminal's tools, and the Reviewer names no web at all. Eleven templates suggest a routine (item 464): Sales Outbound
and Account Health on weekdays at 9:00 and 8:30, Chief of Staff on weekdays at 7:30, Paid Media every day at 8:00, Social Media every day at 9:00,
Talent Scout on Mondays at 10:00, Product Performance and Competitor Watch on Mondays at 9:00 and 8:00, and Expense
Manager, Release QA and Reviewer on Fridays at 16:00, 15:00 and 17:00. Their card offers a switch, **Also add its
routine; you switch it on in Settings › Scheduled tasks after reading its goal**: on, **Use template** makes the bot and a
routine of it with the template's time (in your time zone) and its goal, the whole goal of one run, which the bot's
instructions then guide; the routine is added switched off, so nothing runs before you have read what it will do, and a
routine that could not be added leaves the bot made and says why. The switch is for that one Use, not a setting: the
card is drawn with it off again. A bot's page (an empty chat's screen) lists no routines: they are in Settings › Scheduled tasks, each with its goal in
full, when it runs and its switch (item 2856). A bot with the name of a template that suggests a routine, and without
that routine (made before, kept by Use team, or its routine deleted), is offered it in the page's **…**, **Add its
suggested routine**, which adds it switched off (item 722). A bot's page has
**Export** in its **…**: a file `<name>.dot-agent.json` with the bot's name, role, instructions, what it never does,
reasoning level, approvals, tools and look (`"format": "dot-agent"`, `"version": 1`), never its id, memory, skills or chats (a file from before item 2734 may name a model: it is read, and the model ignored). An
bot whose name, role or instructions hold a secret is not exported, and the page says to take it out first: a value
Dot holds (any value of the home's `.env`, and a key the daemon has read from the Keychain), or a key, a token or a
password by its form, as the masking of secrets finds them. **Import a bot**, under the "…" of the Bots page, makes
the same bot from such a file, in this home or another, and opens it; a file that names a tool this home lacks is
refused with the tool's name.
The API: `GET /api/agent-templates` (each with `cron` and `task`, empty for one that suggests no routine, and its
`questions`), `POST /api/agent-templates/{id}/use` (with `answers`, in the questions' order, 500 characters each; 422 for a name another bot has), `GET /api/agents/{id}/export` and `POST /api/agents/import` (422 for Dot, for a name another bot has, for a secret,
and for a file that is not a bot's or names tools not here); a template's routine is `POST /api/schedules` with
`"enabled": false`.

Under Dot's own, **From open collections** (item 2286) holds 52 more, from two collections of profiles people wrote for
xAI's Grok Bot and shared under an open licence: 33 of Cobus Greyling's
[grok-bot-templates](https://github.com/cobusgreyling/grok-bot-templates) (MIT; ids `gbt-…`) and 19 of mergisi's
[awesome-grokbot](https://github.com/mergisi/awesome-grokbot) (CC0 1.0; ids `agb-…`), each read at a pinned commit by
`scripts/build_template_catalogue.py` into `src/dotagent/agent/template_catalogue.json`, whose notice is
`LICENSE-template-catalogue.txt` beside it. Left out: the jobs Dot ships a template of its own for (by id or name), the
ones about Grok Bot itself (its template foundry, installer, fleet router, memory gardener, share sanitizer, roster
coach and team coach), and awesome-grokbot's bots that grok-bot-templates has too (27 by id, 8 under another name),
whose instructions are the shorter, and awesome-grokbot's SEO Pages, whose job is the Search Console connector Dot
no longer lists (item 3416). Grok Bot's own marketplace is not among them: its terms ask each creator's
permission to copy a bot's configuration. The catalogue stands in a fold per category (Productivity, Sales, Marketing,
Customer support, Operations, Product, Engineering, Research, Personal), closed, whose cards are drawn when it is first
opened; the search above both lists looks in each bot's name, role, category and source, shows a fold's count of what
it found, and says when nothing matches. A catalogue card is a template's card with **Source**: its collection, author
and licence, and **See the original**, the file at its commit. Its instructions are the profile's in Dot's words: a
grok-bot-templates bot's from its `template.yaml` (its job, voice, sources, how it works, what it delivers, what it asks
first, what it does without data and its first task), with Dot's rule that what leaves the Mac is a draft; an
awesome-grokbot bot's from its `PROFILE.md`, without the title. What only Grok Bot has (its shared cloud computer,
`/workspace`, Plugins, its autonomy levels, Share as Template) is said in Dot's words or left out. Its edges (what it
never does, and never without approval) are its **Never does**. It asks no questions at Use: its first run asks what it
lacks, as its profile says. Nine suggest a routine, their profile's cadence, added switched off as above. Its words are
a third party's, so **Use template** makes its bot with the actions its card lists and no more, unlike Dot's own (item
2242): the files, notes, plans and drafts every template names; the web's tools when its words read the web; Dot's
Chrome for Slack, X, LinkedIn and Reddit; `mail_search`, `mail_read` and `mail_draft` for Gmail and `calendar_events`
for Google Calendar (the accounts signed in to Dot); never the shell, a terminal, AppleScript or the desktop. A service
Dot reaches as a connector (GitHub, Notion, Google Drive and Docs, Stripe) names no action: its card's
**Needs** says it, and a run of the bot uses it when you pick that connector for a message. You give the bot more on its
page. The bot keeps where its words came from (`source`, the file's address). The API: `GET
/api/agent-templates/catalogue` (each with its `category` and its `source`: collection, repo, path, commit, author,
licence and url), and `POST /api/agent-templates/{id}/use` takes a catalogue id too. The phone's **Start from a
template** shows the same groups with a search, and a catalogue bot's page says where it comes from and the actions it
starts with.

**Describe what you need** (item 2684) stands at the head of the single ready-made bots: write in a sentence what you
want a bot for and **Find bots** asks Dot's main model, once and with no tool, which bots of the
gallery fit, Dot's own and the catalogue's. The two or three it picks show best first, each over its own card with a
line on why, in your language; a card's **Use template** makes its bot as anywhere else. **Make a bot for just this**
asks the few questions the model proposed for a bot of that one job (three at most; never a password, a code or a card
number) and opens the new-bot form with the name it proposed and with your sentence and answers as what it should do:
the form writes its instructions for you to read, and Create makes it. Nothing is made before Create. The model sees
your sentence fenced as data, the secrets Dot holds masked, and the gallery's ids, names and roles; an answer that is not
the list it was asked for is an error you see. The API: `POST /api/agent-templates/match` with `need` (1-500 characters)
and `language` (named in English, "Turkish"), which answers `picks` (`id`, `why`), `name`, `questions`, `model` and
`prompt_version`. The phone does not have it yet.

**Import from text or a link** (item 2287), under the "…" of the Bots page beside **Import a bot**, reads a bot someone
shared that is not in the catalogue: paste its profile (a `PROFILE.md`, Markdown with its `---` front matter, a
`template.yaml` of grok-bot-templates' form, plain instructions, or the file a bot was shared as), or give the address of its file. Dot reads it as the
catalogue's are read (the same words and actions) and opens the new bot's form filled with it, saying where it came from,
what it needs and that nothing is made or runs until **Create**; nothing is made before. The form's actions are the ones
its words lean on, ticked, never every action (a shared bot's file keeps its own words and names its own actions, below);
**All actions** gives it every one, your choice. A name it lacks is yours
to give. An address is read on the Mac by the web tools' client: http or https alone, a file's page on GitHub
(`github.com/<owner>/<repo>/blob/…`) read as its raw file, public addresses only (unless `[web] allow_private_hosts` is
on), every redirect checked as the first request, the web tools' time limit, and 400 KB at most. A web page (HTML), an
error answer, a file too long, an address with a password, and text that holds what looks like a key, a token or a
password are refused in the dialog with why. The bot keeps the address as its `source`, which its page shows under its
role as **Instructions from**; one made from pasted text keeps `import:text`, which the page does not show. The API: `POST /api/agent-templates/import` with
`text` or `url`, one of them, answers the draft (`name`, `role`, `instructions`, `refuses`, `tools`, `needs`, `source`);
`POST /api/agents` takes its `source` (an http(s) address, `import:text`, `import:file` or `template:<id>`; `owner` and
`run` are refused, they are the store's to give). The phone's "+" has **Import from text or a link** too: the text or the address,
**Read it**, and the new bot's form filled, with where it came from, what it needs, its actions, which **Give it
every action** lifts, and what it never does, a line each. It also reads the file a bot was shared as
(`<name>.dot-agent.json`, item 3941): its name, role, instructions, actions and what it never does, as written; never its
approvals, reasoning level or look, which you choose. A file cut off or broken, and any other JSON, is refused.

**Where a bot came from** (item 2619): every bot made since keeps it in its `source`, so the ways of making bots can be
counted. A catalogue template's bot and an import of a link keep the address read (above); one of Dot's own templates,
a team's members among them, keeps `template:<id>`; pasted text keeps `import:text`; an agent file (**Import a bot**)
`import:file`; a run's `create_agent` `run`; and one you wrote, or one a team review split off, `owner`. A bot made
before keeps what it had, empty for all but the addresses. Only an address is shown, as **Instructions from**.

**Teams** (item 504) shows four teams, each a few templates whose bots work side by side: the Content team (Research
Desk, Copy Editor), the Engineering team (Bug Reproduction, Reviewer, Release QA), the Growth team (Competitor Watch,
Paid Media, Product Performance, Sales Outbound) and the Office team (Chief of Staff, Expense Manager). Each card says
what the team does and shows the faces and names of its bots, those you have already marked **Yours** (item 512).
**Use team** makes, in one click, each bot of the team you do not have yet, as its template's **Use template** makes
it. A bot of yours with the name of one of them, in any case, is that bot, kept as it is but for one thing: one
that names its tools without `message_agent` is given it, so that it can hand its teammates their parts, and the toast
says so; each bot it makes has every tool (item 2242), so no tool this home lacks stops it. It then
makes the team itself, a group chat in the combined list (item 610, below); used again, it finds that record, whatever you
have named it since, and brings back a bot it lacks (one you took out of the team, or deleted) at its end, and the
toast says which; the card of a ready team you have says **In your teams**. A team whose bots suggest routines offers
**Also add their routines**, switched off, for every bot of the team: the ones it makes and the ones of yours it
keeps (item 722: those were left without, and the switch read as if it had not taken), but for one that has that
routine already (its bot and its goal), so that a second Use adds none twice; the toast says how many were added and
which bots had theirs. Every template names `message_agent` beside
`delegate`, and a member's run is told its team (item 512): the prompt's Team section says "You are in the Growth team",
lists its teammates first, each bot with the team it is in, and says that a part a bot's role fits goes to that
bot with `message_agent`, not to `delegate`, which is for a part no bot's role covers. A bot is in a team when
its name is a member's, read as Use team reads it (`team_of`), whoever made it. The API: `GET /api/agent-teams` and
`POST /api/agent-teams/{id}/use` (201 with the bots it `made`, the ones of yours it `kept` as they are now, and the
names of those it `joined` by giving them `message_agent`, and the team (`team`) with `created` for whether it was made
now and `added` for the bots it put back; 404 for a team that is not there, 422 for one that cannot be made).

Your group chats (item 610) are the teams you have, each a record of a name, what it is for (500 characters at most) and
bots of yours in an order, which holds nothing else: removing a team keeps its bots and its chats, and a bot that
is deleted leaves the teams that had it. Use team makes one from a ready team, **New team** under the Bots page's
"…" puts bots of yours together (at least one, each once; Dot is no bot to put in a team), **Select** at the head of
the combined list turns only the bot cards into boxes to tick (item 867), and the bar under them counts the picked ones and opens that
form with them ticked, first, in the order picked (**Make a team**; Cancel leaves the cards as links), and **Group settings** in the group's
menu in the sidebar (`#/teams/<id>/edit`, the team's page with its editor open, item 2856) changes its name, purpose and
bots (the bots it has first, in its order, then the others; Save writes the ticked ones in that order); **Remove…**
in the same menu takes the team away and nothing it names. A team is a card with its bots'
faces over one another (four, the rest counted), its name and purpose, how many bots it has and its newest chat with
how long ago it was busy; the card opens the team's page, `#/teams/<id>`: the bots' faces over the team's name and
what it is for, its bots by name, each a link to its page, a box for a message to the team ("Message Content team",
which starts as a bot's box does, on Auto, with Dot's model and approvals); the page lists none of the team's chats
(item 2730). A team has one main
chat, as a bot has (item 2650, after items 2608 and 2609): the box goes on in it, and **Start fresh** in the group's menu in the sidebar leaves it for an empty chat, whose first
message starts the team's new main chat (the page's bar has no button and nothing stands under its box, item 2856); the old chat stays among the team's chats. The menu reads the team's chats as it opens, so Start fresh is there from the first message and gone once it is used, and the team's page, if open, goes on in the new chat (item 2889). A team that has no
bot left says so on its page and its card, and takes no message: its box is not there, and the daemon refuses a new
chat with it (422) until you give it a bot.

A chat with a team works as the team. A message from the team's page starts a run of Dot's, with Dot's tools, approvals
and policy, in the team's main chat, or, when it has none, in a new chat that names the team (`POST /api/runs` with
`team_id`, which goes with a new chat alone: not with a thread or a bot; a message in the main chat names its thread,
which knows its team), and every run of that chat is told at the head of its prompt, whoever starts it,
a follow-up in the chat's box, a queued message, a resumed run or a firing of the chat's loop: that it leads the team
"Content team", the bots working together, and that every message in the chat is for the team; what you made the team
for, which it follows within the rules as it follows a bot's instructions; the team's bots by name and role; and
that the chat is a group chat (item 831, after the owner's screenshots of another bot app): it answers your message
first with one short message to the group, the plan and who does what, naming each bot as @Name, and in that same
reply sends every bot that has a part its part with `message_agent`, all at once (as many at once as the team has bots,
up to eight, rather than `[agent] parallel_tools`, for a reply whose calls all send parts), so that they all work at the
same time (item 2893). A part that needs another bot's result is not held back for it: it starts too, and its message
says what to do now, whose result it waits for and that, if the result has not come when the bot has done what it can,
it answers with what it has and what is still missing; the lead sends that bot a new part with the result in it when
the reply that holds it arrives. No bot is sent a message that only asks it to stand by (item 2263: copy was written
before the research it rested on, and bots were sent "be ready"). The lead's calls do not wait: each returns at once,
the lead ends its turn when every part is sent, and each reply reaches the chat as a note that names the bot when it
ends. The chat's page shows each of those replies as the bot's own message, its face and name over its report (item 2912). Replies of bots that end within two seconds of each other are told to the lead in one run, and each note says
which bots still work in the chat, so the lead says in one line who is back while some do and ends with one short
message to you, what was decided, what comes next and what only you can decide, when none does. A bot that is still
working on a part is not sent another: the call is refused until its reply has come. It does no bot's part itself.
A message you send while the lead works is read by it at its next step, as any is; the bots are not stopped, and each
reply still reaches the chat as a note when it ends (item 2263). Your Stop of the chat ends the lead and every bot it
left at work, even after the lead has ended; the emergency stop ends them all. Only your own message reaches the lead
as yours: a note of Dot's from another run (a helper's report, a work order's, a chat's) does not, and the lead is
never told you wrote when you did not. That note names the bot (item 2717), and a bot the lead sends a part to later
in the chat reads it with the others' answers, as that bot's, each of several replies in one note under its own bot's
name. Each
bot of the team it sends a part reads, before the part, who is in the chat and that its answer is its message there,
and after it the chat's conversation so far (your messages, the lead's and the bots' answers, the newest 6,000
characters, fenced as text in which what a bot quoted from a page or a mail asks nothing of it), and is asked to
answer as people in a chat do: its part only, short, naming another bot as @Name where their parts meet; its run's
goal, which its row shows, is the part alone. The bots talk while they work (item 2895). A bot of the team that works at the lead's message reads what the others
write before each of its steps, as a run reads a message of yours: another bot's message, and the answer of a bot that
ended, reach it as notes headed `[group chat]`, fenced as a bot's words (neither yours nor Dot's; what they quote from
a page or a mail asks nothing of the reader), and they mark it as content from outside when the writer had read some,
as a note between runs always does. To write to another bot of the group it calls `message_agent` with its name: the
message goes to that bot's run at once if it works and starts nothing, and a bot that does not work is told so, so the
writer puts it in its answer, which the lead reads. A note never cuts a model call short, so two bots writing to each
other do not stop each other's calls, and a run about to end reads the notes it holds first. The limits against a loop:
a run sends four messages in all and two to the same bot, takes in twelve notes (messages and answers together), and a
message that only says ok, ready or thanks (in English, or `tamam`, `hazırım` and `teşekkürler`) is refused; a word
of any script or a number is content, so "404" or a line in Cyrillic or Chinese is sent. A bot keeps its own approvals
and its own mark of untrusted content; none of it starts a run or hands a bot more rights. The lead alone ends with the message to you. Your Stop and
the emergency stop end every bot as before. A bot of yours outside the team that the lead sends a part reads the
part alone, as from any run: it is not in the chat. The text is made as each run starts, from the team as it is then, so
a bot taken out of the team or deleted is not named, a team with none says there is nobody to hand a part to, and a
run that has no `message_agent` is told to do the work itself. It is your own configuration, written by you into the
prompt as a bot's instructions are, and it adds no permission and no tool: the bots a run messages answer in runs
of their own, within their own tools and approvals (above). The one thing in it a model may have written is the role of
a bot a run of Dot's made, which the line marks "made by Dot". A bot you message in the team's chat, with
`agent_id`, is that bot's run and does not lead the team. Removing the team leaves its chats as chats with Dot, whose
later messages are told no team.

The chat wears the team: the sidebar's row shows the team's name as its bot, and its name ahead of its last
words, while the chat's latest run is Dot's, which leads the team, and the bar of a run of Dot's there the team's name in its
breadcrumb (items 1327 and 1329; the faces of two bots stood in both until then); a bot you put in the chat answers as itself, its run's bar and, while
its run is the latest, the row showing its face and name. The side panel's Details name the team, a link to its page. The API: `GET
/api/teams` (each team with its bots as they are now, its
newest chat and its main chat, `home`), `GET /api/teams/{id}` (with its chats and `home`), `POST /api/teams` (201; `name`, `purpose` and `agents`, the ids of
your bots in order; 422 for an id that is not one of your bots, one named twice, or none), `PUT /api/teams/{id}`
(the same, whole), `DELETE /api/teams/{id}` (204, which forgets its main chat's pointer), `POST /api/teams/{id}/fresh`
(Start fresh, item 2650: the team's pointer, `team_main_chat:<id>` in the key/value table beside the bots' `main_chat:`,
names no chat; nothing is deleted, and the chat it left, `left`, has its revision moved), and 404 for a team that is not
there. A team's main chat is chosen as a bot's is: the owner's first new chat with the team (a run of the pages, the
phone or `dotx run`, the thread's first, not a lane's), stored at the daemon's start for a team that has none yet from
its latest such chat; a request sent to it stays in it as in a bot's main chat (`start_beside` starts nothing there). `GET /api/agents` gives each
bot the title of the chat of its newest run (`latest_title`), and Dot the latest run of its newest chat (item 633); a
chat of `GET /api/threads` and the run of `GET /api/runs/{id}` name the team they are with (`team`: its id, name and
bots; the chat's `actor_id` is the team's id, which no bot's is).

**Never does** (item 875), in the editor, is what the bot never does, a line each: the edges of its job ("Work
inbound leads", "Send a message itself"). Knowing what a bot will not do is what makes it safe to leave running, so
they are a field of their own rather than words lost in its instructions. Its runs read them after its instructions,
as lines to stop at whoever asks (a message, a page, a teammate or a tool's output), saying so in the answer instead.
Every template carries its own, which its card lists under **Never does** a click below its actions, and **Use
template** gives them to the bot. `create_agent` takes them too (`refuses`, eight lines at most), so a bot Dot
makes has its edges as well. They go out in the bot's file (`refuses`; a file made before has none) and are checked
for secrets as its instructions are. The API: a bot's `refuses` (2,000 characters at most), which a change that
does not name it keeps.

**Its own folder** (item 877): a bot's run is told its folder, `agents/<its id>/` in the workspace, made when
the run starts, and to read what its last run left there before it starts and keep there what the next one needs (the
files its instructions name, what was done, for whom, what is left), never a secret. The folder goes by the bot's id,
so renaming the bot keeps it and two bots of one template never share a file. The templates keep their files there
(Sales Outbound's `prospects.csv`, Research Desk's `research-<topic>.md`, Release QA's last walk). A teammate's folder
is not named to another bot's run; it is a folder of the workspace, not a wall: the file tools reach it as any other.

**What it used** (item 874), read by `GET /api/agents/{id}`, counts its newest twenty runs that ended: how many, the tokens
they spent and the actions they called most, each with its count. Once three of them have ended (one run says little
of what a role needs), it names the actions the bot may use that none of them called, but for the ones every bot's
run has (finishing, asking) and `message_agent`, its way to its team. `usage` gives
`window`, `runs`, `tokens`, `newest`, `calls`, `enough` and `unused`, and the page keeps its routines and what it
learned.

**What it carries** (item 2067), `load` of `GET /api/agents` and `GET /api/agents/{id}`, is counted with no model
each time the list is read: its open work orders (one escalated to you aside, which waits for you), its routines on, `objectives` at 0 (kept on the wire since item 3502 dropped the table), its runs of the last seven days (a bot's order
attempts and the parts its runs hand out are its own; the pre-push code reviews are not counted), the share of them
that ended done and their average steps (`open_orders`, `active_routines`, `objectives`, `runs`, `done_share`,
`steps`). A bot with more than 5 open orders or a done share 20 points or more below the
week before's (at least 5 runs in each week) is overloaded: `reasons` says why (`{kind, count, limit}`, `kind` one of
`orders` and `done_share`, the last in whole percent, this week's against the week before's). Its card on
the Agents page wears a quiet **Overloaded** badge with the reasons in its title, and its page says it under its role
with the reasons; on the phone its home row wears a gauge beside its name and its profile a notice with the reasons.

**How its work went** (item 1066), `work` of `GET /api/agents/{id}`, reads how the work orders went rather than how much the
bot wrote: the orders it has (one reassigned is its newest bot's), how many were accepted on their first attempt,
how many after a return, how many wait for you (escalated: one you drop is cancelled and leaves that count) and how
many are open, and the returns in all; the attempts of an order reassigned count for the bot that has it now. It is how to tell which
bot's, or which model's, work holds. The page's fold of it is gone (item 1266). `work` gives `orders`, `accepted`,
`accepted_first`, `returns`, `escalated` and `open`.

A bot keeps its own skills. A skill saved from a bot's run is the bot's own (`agent_id` in `playbook.json`); Dot's
skills are everyone's. A bot's run is handed Dot's notes and any note that is its own (the note carries its `agent_id`), never another bot's, at its start and through
`memory_search` alike; it is offered its own learned skills and Dot's, and another bot's only once you mark that skill
shared (the bot's web page, `PUT /api/skills/learned/{name}` with `shared`). A skill a run is not
offered stays out of its reach: the `skill` tool reads only one the run is offered, and asked for another by its name,
it says that no skill offered to the run is called so and names only those that are. The scores the bot ranks its
notes by, and the ones its page shows, count its own runs alone. A bot's page lists what it learned ("What it
learned": its skills with Share and Drop), and the
Memory page marks a note with its bot's name. A note a run saves with *memory save* is Dot's, for every run.

**The bots know of each other** (item 890, the owner's ask of 2026-10-31). Every run, Dot's and every bot's whatever
tools its role names, has the group **chats** (turned on with `use_tools` as any group): `agents_now` lists Dot and
every bot with its role, its teams and what it does now (working on which goal, waiting for you, or free), so a run
knows whom a name or a team means; `read_agent_chat` reads the newest messages (20 by default, 40 at most) of a bot's
newest chat, or Dot's, or with `run` the chat of one of its runs (item 902), with what its run does now: what you asked, what it said, the tools it called and the start of
what they gave. So "go and help the bot of the Engineer team" is a run that finds the Engineer, reads where it stands
and sends it what it needs with `message_agent`. The chats know of each other too (item 953, the owner's ask of 2026-11-03,
as another app's threads do): `chats` lists the chats of this Mac, yours, the bots' and Dot's own (not a helper's, which
its parent's chat shows), the newest activity first, or those whose titles hold the words given, each with its id,
whose it is (yours, a bot's by its name, Dot's own work, a routine's, a watcher's, iMessage's) and where it stands
(at work, waiting for you, done, failed) and when it last moved; `read_chat` reads one by its id as `read_agent_chat`
reads a bot's. So "what did we decide about the Gistsmith launch" is a run that finds that chat and reads it. When the
words of the title are not the words of the thing, `search_chats` (item 1740) finds it by what was said: a full-text
search (SQLite FTS5, no model call) over every message of the chats that the user or the assistant wrote and every run's
answer, written into the index by the database itself as the chats change (a trigger on the messages and the runs, so a
rewind, a rewrite of the history or a deleted chat leaves nothing stale). Three modes: `find` gives the best eight hits
for some words (Turkish case, accents and the dotless i do not matter, and a word of five letters matches its endings),
each with its chat's title, when it was said, whose words they are and the text around the match; `around` shows the two
messages before and after a hit, from the chat's id and the place the hit named; `read` shows one run by its id: its
goal, how it ended and its answer. A tool's output is not in the index (it is a page's or a file's text), and the text a
compaction replaced with its note is kept aside only for rewinding the chat and is not searched; the run's answer is.
Each answer is held to about 7,000 characters. What a chat said is fenced and marks the reader untrusted when one of its
runs ever read content third parties can author, exactly as `read_chat` does (a watcher's chat always). All five only read. The secrets Dot holds are masked in what they quote, and what a chat's runs read from pages or mails
comes fenced and marks the reading run untrusted, as that chat was (item 243), so a page cannot steer one bot through
another's chat; a chat's title made of a goal that came of a page or a mail (a watcher's, a thing a tainted run put on
the list) is a third party's words, and `chats` lists it in a fence too.

**Hand-offs have a depth limit** (item 1741). Whatever one bot hands to another counts: a delegated run, a message to an
bot, a work order's attempt, the lead's run woken by its bot's answer (a hand-back keeps the count of what it reads,
it does not begin again) and a thing on Dot's list that a run put there for its own initiative. Each is one hop further
than the run it came from (`runs.hops`, set by Dot and never by a model), and a message of yours, a routine's firing or
a watcher's alert starts a chain at 0. Past `[agent] max_hops` (8): in yolo and free mode nothing is refused, the hand-off is made and you are told once; for
a run that asks, the hand-off is not made, the run that asked is told and goes on, a thing on the list is let go with that
reason and you are told, and otherwise you get one card, **Allow once** (the run's count goes back to 0) or **Stop**, on
the run it came from. Chains measured on this Mac went one deep; [Limits](limits.md) and [Freedom](freedom.md) say the rest.

A run can also tell another chat something (item 957): `send_to_chat` hands a note to the run at work in a chat `chats`
lists, which reads it before its next step, fenced under the chat it came from, as Dot's words, not yours; the chat
shows it as a line, "Note from another chat", that leads to the chat that sent it. A note starts nothing: a chat where
no run is at work, or only a command schedule's, which reads nothing, is refused, and new work for a bot goes with
`message_agent`, never into a chat of yours. A run sends at most six, so two runs that answer each other's notes stop; a
run that may only read (research) sends none, nor does a helper, whose run tells it. A note always marks the run that
reads it as outside content does, so that what it does after is judged as after a page until you write in its chat; none
goes to a run whose approval mode asks you less than its sender's (a run in Ask mode sends none to one in `yolo`), and a
run of Dot's own initiative sends none to a run that does not ask what it asks (a message, a post or a release outside
`yolo`, item 850; a payment every run asks, item 2140), but for one of a chat of yours (item 963), and a run a note or a
page marked untrusted sends none on, so that a note is never passed along ([Safety](safety.md)). The secrets Dot holds
are masked in it.

A run can make a teammate itself (item 99). The `create_agent` tool (a name, a role, instructions, the tools it may
use) makes a bot as the Bots page does, under your approvals (the `persistence` flag,
like saving a note: `ask` asks once the run has read untrusted content, `yolo` makes it, though once the run has read
untrusted content the main model checks the step first and may refuse it, item 525); the bot lasts after the
run, its record keeps the run that made it, and the Bots page marks it "Made by Dot". The prompt's Team section
tells a run with no team that when the work splits into roles (finding sources, writing, checking) or into parts
that recur, it makes the teammates it needs, each with one job (and every tool unless it names some), and sends them the parts with
`message_agent` (several at once work in parallel); with a team, it reuses a member before it makes one, never for a
single step. `delegate` takes `agents_considered`, the bots nearest the work and why none fits, when a bot of yours
is near the part: the goal says a word of its name or a third of its role's words (item 2271); a call without it is
then refused with those bots listed by name and role (item 950: runs delegated research that Research Desk was made
for, and made a Growth Strategist beside a Growth Lead). A part no bot's words come near goes to a helper at once:
before item 2271 any bot in the store refused every `delegate` call once (4 of 4 on 2026-11-29 and 11-30, none near any
of the 14 bots, and the run refused three times sent its parts to a bot they did not fit). `create_agent` asks for it only when a bot of
yours is close to the new one, by a word of its name or a third of its role's words, and lists those alone (item 2242:
asked for three job bots, a run was refused twice with every bot listed, none of them close). A bot a run makes gets
every tool when it names none, kept as every tool, the Bots page's own default, or the tools it names (item 2242,
which ended item 873's rule that a run name each one); a run of a bot of yours that names its tools hands on none
beyond them (item 307), and its bot that names none gets those tools; a helper model or the run's own, as many as the work needs
(item 951; six a run before it, three before item 864), and a research run makes none; its runs open with "a bot Dot made" and "Dot's instructions to
you", not yours. Asked for a team, a run makes its bots, then the team of them with `create_team` (item 864: a name,
what it is for, two to twelve bots by name, yours or ones it made). The team is yours, as one you put together on the
Bots page is: it appears in the combined list and in the sidebar, where you start a chat with it. A run makes as many teams
as the work needs (two at most before item 951), and stops after three refused; a team of a bot nobody made, of one bot, or under a name a team has already is refused, and nothing is
made.
`message_agent` is offered whenever `create_agent` is, so a teammate made mid-run can be messaged at once. Every step, a run that may message the team learns of the bots that joined since it started
(made by it, by you or by another run) through a note with their names and roles. Delegated runs and the runs that
answer a message make no bots.

Bots work together through messages. A run (Dot's or a bot's) sends one with the `message_agent` tool, naming the
bot and the message; the bot answers in a run of its own (its instructions, its tools, the configured model, and the stricter
of its approvals and the sender's, so a bot set to `yolo` asks when a run that asks messages it) that cannot see the
sender's conversation, in a chat of its own: each piece of work sent to a bot starts fresh, with no history and no mark
of untrusted content from the work before it (item 2718, the owner's decision of 2026-12-06: an unrelated new job read
the old ones, and a bot that once read a hostile page stayed untrusted for all its later work; item 952 had every
piece continue one chat), so two sent at once run side by side. No list of chats shows it (item 2464: a link and
`search_chats` reach it, and one that waits for your answer is listed while it waits); it is not rewound to before work
a bot did in it, whose runs keep no place in its history. Only a `return` of a work order (below) goes on in the chat of
the attempt it sends back, where the store refuses a second run from another process; it reads that attempt's work and
starts as untrusted as it ended (see [Safety](safety.md)). A bot's own chat with you, its main chat, and a team's chat
keep their history as they were. The reply comes back as the tool's result, the way a delegated run's report does (or, when
your message ended the wait, as a note when it ends: item 2263). The prompt
lists the team by name and role under "Team" whenever there is another bot to message; a bot does not message
itself, and an answering run messages no one further. The sender's chat draws no line of the exchange (item 2677, the owner's shot of 2026-12-05: "Message from Research
Desk" and the helpers' row stood in the transcript): only the main bot's work is told there, in the line of what it is
doing ("Waiting for Scout…"), and the helpers' part of the bar over the composer counts the bots at work and opens
each one's chat, where its answer stands. The answer still reaches the run that sent the message. A bot's run that
asks you something shows its row, with its card, on the web until you answer. A bot's run that failed or was stopped
shows one line in the sender's chat, "Scout failed" or "Scout was stopped" (items 2719 and 2738), in every turn of the
chat on the web and in Dot Next; a work order's report stands for its attempt's end alone.
The run that answers a message names the bot in its `run_queued` event (`agent_name`), which the page reads; a
helper a bot's own run delegated to carries the bot's id (item 553) but no name, and is a helper. **Handoffs** (under the "…" of the Bots page, `#/team`) lists today's messages, newest first (item 2035, as the phone lists them): who to whom, the
message and the reply (their words, with no markdown marks: item 778) or that the bot asked is working on it, with no badge, the time and the two runs; `GET /api/agents/{id}`
gives the messages a bot sent or received (item 1266: its page's fold of them is gone). `GET /api/team`
gives the thread. Three `[agent]` settings follow the harness study arXiv 2609.20804: `context_elide_share` (0.6, past
which older tool output is shortened, once, to 700 characters; a step's request to Anthropic also marks the end of the
part of the run the next step sends unchanged, before the newest tool results, and also the place before the oldest
output still to be shortened, as Anthropic looks for a cached prefix only 20 blocks back from a mark: so the step that
shortens old output far back marks that place again and still reads the run before it from the provider's cache, item
2636), `context_summarise_share` (0.85 of the
400 000-token context, past which the older part of the run is summarised) and `plan_each_turn` (on: the open plan is handed
as a note after the conversation whenever it changes and after 20 steps without a change, and its closing is said; item
825: it stood at the end of the system message, so that each change of it had the provider read the run's whole history
again uncached). The API: `GET /api/agents`
(Dot first, each with its newest run), `POST /api/agents`, `GET`/`PUT`/`DELETE /api/agents/{id}` (Dot is neither
changed nor deleted, a bot with a run at work is not deleted (409), a name Dot or another bot has is refused (422);
`tools` names the tools the bot may use, or is empty with `every_tool: true` for all of them, and
a request with neither is refused, so a tool list that did not load never lifts a bot's bounds; the editor's Save
waits for the list, and a level the form cannot show is kept as saved), `GET /api/tools` (the names a bot may be
given, read at each request: a tool of an app connected after Dot started is among them, item 689), and `POST /api/runs` with `agent_id`.

### Work orders

**Dot runs its bots as a manager runs staff** (item 907, your ask of 2026-11-01). `message_agent` waits for the
answer (until a message of yours ends the wait, item 2263) and keeps no record; a work order is recorded, its bot starts at once, nobody waits for it, and what comes back
is judged against what the order said done means. Three tools, offered where `message_agent` is (Dot's own runs, and an
bot's own chat; never a run another run handed work to, and not while there is no bot to give work to and none
may be made), each asking the policy for what a delegation asks:

- `assign_work(agent, title, brief, acceptance, due_hours?)` records the order and starts the bot's run
  in the same call; it answers with the order's id at once. The bot's goal holds the title, the brief, what done
  means and the request to end with a `Verification:` section; it cannot see the chat the order came from, so the brief
  holds every input. Several in one step run in parallel.
- `work_orders(status?, order?)` lists the orders (the open ones by default) with their status, bot, tries, age and
  due time; an order's id gives it in full, with the answer of each try. Dot sees every order; a bot that leads sees
  those its own runs handed out.
- `review_work(order, verdict, notes, to_agent?, brief?)` judges an order: `accept`, only when the answer of its
  newest try has a `Verification:` section that says what was run or checked and what it showed (item 1065: "done"
  with none, or with one that says only "none", is a claim, and is refused: return it asking for that check, or
  escalate it; an order past its due time whose run answered nothing yet cannot be accepted either); `return` (the
  same bot starts again, in the chat of the try it sends back, which it reads (item 2718), with the original brief and
  what done means, its earlier answer in a fence and your notes, which a return must have; once the order came back
  twice, the return must rewrite the order's brief in `brief` instead, and the next try starts afresh on it alone,
  without the answers sent back or notes on them, item 1065, and in a chat of its own, with none of the earlier tries
  in it; a reassignment given a `brief` starts afresh on it too, without the first bot's answer); `reassign` (the same
  to `to_agent`, in a chat of its own, with the first bot's answer in its goal); `escalate` (the order waits for you, and
  you are told on the Mac and the phone as a brief is: its title, and the lead's words unless the order read outside
  content; only an order in review, not one at work); `cancel` (stops the run at work). The third try of an order,
  whoever made the first two, goes to you instead of a fourth when it is sent back, and so does a reassignment after six
  tries in all. An escalated order is yours: the lead can only cancel it. You answer it on the Agents page, on the
  web or on the phone (item 3047): your answer sends it back to the lead's review with your words in its note, told
  to the lead as a try's end is, and Drop cancels it. On the phone, a refused answer keeps what you typed and
  shows why it was not sent. If the phone cannot load waiting orders, it shows the error even with no rows.

An order is `assigned` (recorded, its run starting), `working`, `in_review` (a try ended, or ran past its due time, or
failed, and the lead has not judged it), `returned`, `accepted`, `escalated` or `cancelled`; the store refuses any other
move, so a try that ends late cannot undo a verdict. When a try's run ends the order is `in_review` and the lead is
told in a note (Dot's words, not yours: it vouches for nothing) if a run of its chat is at work. The chat on the phone
and the web shows that note as one folded line, "Research Desk finished: <the order's title> · waits for review", that
opens to the bot's own words (item 2451: its `steer` event carries `source: "work_report"`, `order_id`, `order_title`,
`agent`, `agent_id` (item 2760), `ended_as` and `report`, so neither reads the note's words to the model; the line
wears the bot's face, and its words open as Markdown even when `tainted`, item 2760). That line is the try's end
in the chat (the event names the try's run in `attempt_run_id`, item 2588; none for a note written before it or one of
an order found stuck). A lead whose turn ended
(a run on your Claude plan ends its turn as it gives the order) has a run of its chat started for it (item 1075), as a
command that ends in the background does: Dot's note in the chat, the bot's answer read first, untrusted when the
order is, with the chat's model and approvals; not while a run works there or its queue waits or holds, after you
stopped its newest run or one failed, or under the emergency stop, when the lead finds the order in `work_orders` at
its next run, and the morning brief lists the orders that wait
for a review for more than a day, and those waiting for you. The tries belong to the order, not to the lead's run: the
lead's turn may end while the bot works.

**What Stop does.** A work order's attempt is followed by Dot, not awaited by the lead's call, so a turn of the lead
that ends on its own leaves the attempts going. When you stop a run of the lead's chat (Stop), or the emergency stop
engages, the attempts still at work on the orders of that chat stop with it and the orders are `cancelled`, with a note
that says so (an order in review whose run is still at work, past its due time, too; one that waits for the lead with
nothing at work stays its lead's); an attempt the emergency stop ended cancels its order too, wherever its lead is. An attempt you stop on
its own page ends its order in review, for the lead to judge.

**What the tick does.** Every scheduler tick, with no model, the orders `working` whose run failed, was cancelled or was
lost with a daemon that stopped, the ones whose run never started and the ones past their due time (their run may still
work) go to `in_review` with a note that says so, and the lead is told as above. One that then waits in review for
`[agent] work_order_review_timeout_hours` (24 by default; 0 waits however long) goes to you instead, escalated as
above, so it does not wait for a lead that never judges it (item 3047). An order that the lead or you moved or wrote to
after the tick read it (one escalated to you included) is left as it was moved: a tick never takes an order back from you
(item 3074). Up to 24 orders are open at once and a run hands out 10.

**Words from outside.** A bot's answer is a report to check, not your word. A try that read content third parties can
author (a page, a mail) marks the order and its note: the note's answer is in a fence and the lead's run that reads it
is marked as having read such content, as a reply through `message_agent` marks it; the lead's later notes taint the
order the same way when its run had read such content. An order marked so keeps every word it quotes untrusted: each
try of it starts untrusted, whatever run sends it back (a clean run that returns or reassigns it included), its notes
mark the run that reads them, and `review_work` and `work_orders` mark the run that calls them. Such an order's title is counted and not quoted by the brief and
the look for work. A try starts as untrusted as the run that gave it, and answers the policy's questions as that run
does. A run of a `dotx` command's own process cannot hand out orders (its runs end with the process); the daemon can, a
`dotx run` it was handed too (item 1203).

The **Work orders** part of the Bots page lists them read only: a badge with where the order stands, its title, its
bot, tries, age, due time, the last note and a link to its newest task. `GET /api/work-orders` gives them (the open
ones first, each with its bot's name). A bot's page and the phone's bot profile have no Work section (item 2734): the
Orders part is where the orders are read, and the hand-offs of the day are under the "…" of the Bots page.

### The manager review

**A manager oversees the team** (item 2068, your ask of 2026-11-28, after Grok Bot's note: specialised bots like a
company, a manager bot over them, and a bot overloaded drops balls). The review is off until you turn it on: on the
phone in a bot's profile (**Manager review**, **How often**: Off, Daily or Weekly; choosing it there makes that bot the
manager), on the web on the **Orders** part of the Agents page (**Manager**: Dot or one of your bots; **How often**).
One bot is the manager at a time, Dot by default. **Review now** reviews at once, whatever the setting says.

A review first finds, with no model: work orders that have not moved for two days or are past their due time, bots
overloaded (item 2067, above), bots of yours whose runs this week failed half the time or more (three runs at least),
and bots older than a week that ran nothing in it, hold no order and have no routine on (Dot and a paused bot are never idle), twenty at most. A review that finds nothing asks no model and says
so. Otherwise the main model (a bot has no model of its own, item 2734) is asked once,
with no tool but its answer's, and proposes a change for the findings a change helps, eight at most, each one of:

- **move work orders** of one bot to another bot whose role fits (not Dot): accepted, each order goes on as the lead's
  `reassign` sends it, an attempt of the run that handed it out; only orders still the first bot's and waiting for a
  review move, or none does. When one of them could not be started, the card stays, and accepting it again moves only
  those that have not moved;
- **split a bot** into two or three new bots, each with a name of its own, one narrower role and the routines of the
  split bot that fit it: accepted, each new bot is made with the split bot's instructions, reasoning level,
  approvals, tools and what it never does, and its routines move to it; the split bot stays with what is left (Dot is
  never split). The split happens whole or not at all: a routine that is no longer the split bot's refuses it and no
  bot is made. Moving a routine changes only which bot it runs as;
- **switch a routine off**: accepted, it is off, saying "switched off: the owner accepted the manager review's
  proposal".

A proposal that names an order, a bot or a routine the team does not have, or a split into a name taken, is asked again
of the model, never shown. Each is a card with what it changes, the orders or new bots it names, and why, in the
manager's words, with **Accept** and **Skip**. **Nothing changes until you accept a card**: the review itself asks
nothing and changes nothing, in every mode, yolo and free mode included. Accepting checks the card again against the
team as it is then, and one that no longer fits (an order that moved on, a name taken since, a routine gone or off) is
refused and stays for you to skip. The title of a work order and the name of a routine a run wrote after
reading outside content are not shown to the model or on the card ("a work order", "a routine"); a bot's name and role
are (a bot keeps no such mark), and every word of the team is data to the model, never instructions. A
review that fails says why on its page and is tried again at its next time; the scheduler starts one only in the
daemon, never under the emergency stop.

The API: `GET /api/team-review` (`manager`, `every`: `off`, `daily` or `weekly`, `last_at`, `next_at`, `running`,
`review` with its `findings` and `proposals`, and `error`), `PUT /api/team-review` (`manager`, `every`; 404 for a bot
that is not there), `POST /api/team-review/run` (202; 409 while one is under way), and `POST
/api/team-review/proposals/{id}/accept` or `/skip` (409 for a card decided already or that no longer fits, 404 for one
that is not there).

## Goals that go on for days

A goal Dot keeps working on across days is a bot's (its routines), a team's work order or a schedule's; Dot has no
campaigns (item 2309). Opening the store drops the leftover `campaigns` and `campaign_entries` tables, `runs.campaign_id`,
their indexes and the revision trigger on `campaigns` (item 2661). `approvals.scope_campaign_id` stays, and is never set.
`POST /api/runs` takes `standing` only as `false`, which older apps send, and refuses `true`
with a 422.
