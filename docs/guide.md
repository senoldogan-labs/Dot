# A guide to Dot

English · [Türkçe](guide.tr.md)

Dot is an assistant that works on your Mac. You say what you want in ordinary words, and Dot does it: it reads and
writes files, opens apps, uses a browser and, once you connect them, your mail and calendar. It writes down every step,
and it asks you before the steps that matter.

You need a Mac with macOS 26 or later and an iPhone with iOS 26 or later. Dot itself needs no account, but Tailscale and
the AI service you choose do, and some AI services charge for use. You need Terminal to install, and later only to look
for a fault.

**Before you start:** the iPhone app is not in the App Store. You need an invitation to its test version, or a
developer who can build it for you. Without the app you cannot finish this guide.

## What Dot is

- **A helper that acts, not only answers.** Dot can change a file, click in a page or send a mail. That is why it asks
  before some steps.
- **Two windows.** You talk to Dot in **Dot Next**, its iPhone app. **Dot Pair** on the Mac pairs the phone and holds
  what only the Mac can set up. The Mac does the work.
- **Chats, scheduled tasks and bots.** A chat holds a conversation and the tasks in it. A scheduled task is a request
  Dot runs at a time you pick. A bot is a helper you set up for one kind of work.
- **A record you can read.** Every step is kept, with what it did and what came back.
- **Yours to stop.** Stop one task in its chat, or everything with **Stop all** in Dot Pair.
- **Not a person.** It can be wrong, even when it sounds sure. Check what matters.

## From nothing to a first answer

### Install Dot on the Mac

1. Open **Terminal** (press ⌘ Space, type Terminal, press Return). If you do not have Homebrew, a free tool that
   installs other tools, install it first with the command on [brew.sh](https://brew.sh), then run the "Next steps"
   lines it prints.
2. Run `xcode-select --install` and wait for it to finish. If it says the tools are already installed, go on.
3. Paste these lines one at a time:

   ```sh
   brew install uv ripgrep
   uv python install 3.13
   git clone https://github.com/senoldogan-labs/Dot.git
   cd Dot
   ```

   Install [Google Chrome](https://www.google.com/chrome/) too if Dot should use a browser.
4. Choose where Dot's AI comes from. A *model* is the AI that does the thinking.
   - **Ollama**, a free app from [ollama.com](https://ollama.com) that runs models on your Mac or in its cloud. Install
     and open it, then download a model. For a cloud model, run `ollama signin`, then
     `ollama pull glm-5.3-flash:cloud`.
   - Or a key from Google AI Studio (free within daily limits), OpenAI, Anthropic, OpenRouter or OpenCode Go. A *key* is
     a long code you copy from the service's website; it stays on your Mac and goes only to that service.
5. Run `uv run dotx setup`. It asks for the service, then the model: type the number and press Return. When it ends, Dot
   runs in the background and starts again at each login.
6. In the same folder, run `pair/install.sh`. It puts **Dot Pair** in Applications and opens it. If Dot Pair says a
   permission is needed, press **Allow** and turn it on in System Settings.

### Put Dot Next on the iPhone

Dot Next is experimental and is not in the App Store. If you were invited to its TestFlight group (TestFlight is
Apple's app for test versions), install **Dot Next Agent** there. If not, you build it on the Mac with Xcode and your
own Apple developer account. The project is set to its maker's Apple team, so you first put your own team and app
identifiers in `ios/project.yml`; then follow steps 1 to 3 of "Install from Xcode" in `ios/README.md`. That part is a
developer's job.

### Pair the two

The iPhone reaches your Mac through **Tailscale**, a free app that links your own devices privately.

1. In Dot Pair, press the button it shows, one step after the other, until a square code (a QR code) appears:
   **Install Tailscale**, **Open Tailscale** (sign in there), **Set up**, **Restart Dot**. If Tailscale needs HTTPS
   first, Dot Pair says so: press **Turn on HTTPS**, turn it on on Tailscale's page, then press **Set up** again.
2. On the iPhone, install Tailscale and sign in with the same account.
3. Open Dot Next, tap **Scan the code on your Mac**, point the camera at the code, then tap **Pair with this Mac**.
4. Dot Pair says **Paired**. A code works once, for ten minutes; **New code** makes another.

- The phone reaches Dot while the Mac is on and awake. **Keep the Mac awake while it charges**, in **Settings ›
  Devices** on the iPhone, helps while it is plugged in; a closed MacBook lid still puts it to sleep.
- To remove a phone, press the minus button beside it under **Phones** in Dot Pair, then **Remove**. It is signed out
  at once.

### Your first chat

1. In Dot Next, on **Chats**, tap the write button (the pencil), then **Dot**. An empty chat with Dot opens.
2. In the box **Message Dot**, type "Make a packing list for a weekend away" and send it.
3. Dot may ask a question first; answer it on the card. While it works, tap the line under your message to see its
   steps.
4. Ask a follow-up in the same box: "Make it fit in a carry-on." Dot remembers the conversation.
5. To give Dot a document or a picture, press **+** and choose **Files** or **Photos and videos**.

You can close the app while Dot works; the answer waits in the chat.

## Asking for work

Say the result you want, where, and what must not happen:

- "Find the hotel confirmation in my inbox and tell me the check-in time."
- "Open the library's website and check its Saturday hours."
- "Draft a reply to this mail, but do not send it."

Connect what Dot needs first:

- **Mail:** in Dot Pair, **Set up on this Mac › Mail**. Connecting Google or Microsoft mail is a developer's job: you
  first register an application of your own with them ([Connect apps](extending.md)). Your first chat does not need it.
- **Other apps:** on the iPhone, **Settings › Connect apps**. An app that needs a key or a command is added in Dot Pair,
  **Set up on this Mac › Connected apps**.
- **Saved logins:** in Dot Pair, **Set up on this Mac › Saved passwords** imports them from a CSV file.
- **About you:** **Settings › Access › Memory › Tell Dot something about you**, for example "Answer me in Turkish",
  then **Save**.

### While Dot works

- A line under the last message says what Dot is doing now.
- The stop button in the message box, or **Stop the task** in the chat's **⋯** menu, ends the task. What it already
  did stays done.
- If you send a message while it works, it goes into the task at once. A request that has nothing to do with the task
  starts a task of its own instead.
- When Dot uses its browser, a small live picture shows. Tap it, then **Take over** to use the page yourself; **Hand
  back** returns it.

### When it is done

- The answer is the last message. To see the steps behind it, turn on **Settings › Chat › Show working time**, then tap
  **Worked for …**.
- If the task changed files, open the chat's **⋯** menu, tap **Changes and files**, then **Changes**. Tap a file to
  read what changed, or **Undo** to take it back.
- A task that did not finish has **Retry**: the answer and what came after it leave the chat. **Undo the file changes
  and retry** also takes back its files.
- Press and hold your own message for **Edit from here**, or an answer for **New chat from here**: a new chat with
  this one up to that answer. Every chat stays in **Chats**.

### When Dot needs you

Some steps are yours: a password, a "prove you are a person" check, a permission macOS asks for. Dot stops and hands
the step to you. Do it on your Mac, then tap **I did it**, or **Skip this step**.

## What Dot asks before

### The question card

When a step needs your yes, the chat shows what Dot wants to do, with **Allow once** and **Deny**. Some steps also
offer **Always allow**, which lets steps of that kind go ahead in that chat.

In **Settings › Access › How Dot asks**, under **Rules**, **Add rule** takes your own words, such as "delete a
file". Choose **Ask me first** or **Leave it to me**, read what Dot understood, then press **Add it**.

### The modes

Each chat has an approval mode. Tap the model's name in the message box, then **Approvals**.

| Mode | What it means |
| --- | --- |
| **Supervised** | You approve every change: files, commands, clicks and messages. |
| **Auto-accept edits** | The default. Edits and everyday work go ahead; Dot asks you about the rest. |
| **Auto** | A second AI answers for you, against what you asked. You are asked only what it is unsure about, and about Dot's own files. |
| **Ask only to pay** | Dot asks only before a payment. Everything else runs, and the record says why it would have asked. |

**Supervised** is a good start while you learn what Dot does.

### Free mode

**Free mode** is one switch for every chat, in **Settings › Access › How Dot asks**. It is off at first. While it is
on, no task asks you anything but a payment, whatever its chat's mode: Dot sends mail and messages and posts for you,
and writes down why it would have asked. A task you started by voice still waits, as below. Switching it on asks for
Face ID or your passcode.

### Payments always wait for you

**Dot waits for your yes before every payment it recognizes, in every mode, Free mode too. No rule turns that off.**

- It recognizes pay buttons, and tools named as paying. A command or script that pays another way can slip through, and
  in **Ask only to pay** and **Free mode** a task can get around this protection. Use those two only for work you trust.
- A tap is not enough: you confirm with Face ID or Touch ID on your iPhone. Your first paired phone is ready for
  this; a phone paired later is approved first from the first one, in **Settings › Devices**.
- If nobody answers, the payment does not happen.

### Tasks started by voice

A task you start with **Talk to Dot** waits for your tap on the screen before it sends a message or mail, posts,
publishes or deletes, in every mode, Free mode too. The microphone hears the whole room, so that last step stays
yours. A yes is never given by voice. **Always allow** on the card lets the steps of that kind go in that chat, also
in its later voice tasks: replies and messages on LinkedIn, say, whoever they are to, but not a post there, nor a
message on another site. A deletion asks every time.

For a step on a web page, **Always allow** opens a menu. **Everything on** the site, LinkedIn say, gives Dot a free hand
there: it sends, posts and deletes without asking, in every chat and in voice tasks too. Your phone asks Face ID first.
A payment still waits for your yes. To take it back, open **Settings › Access › How Dot asks** and tap **Ask again**
beside the site.

## Scheduled tasks

A **scheduled task** is a request Dot runs later, once or again and again: a Friday summary, a morning look at a
website. You can also ask Dot in a chat: "Every weekday at 7:30, tell me today's meetings."

1. Open **Settings › Scheduled tasks** and tap **New scheduled task**.
2. Give it a **Name**, and write the request under **What Dot does**. The same words run every time, so write "the
   coming week", not "this week".
3. Under **When**, choose how often and the time.
4. Under **For each run**, **Notifications** sets when it tells you: **Always notify**, **Only when it fails or needs
   me** or **Never notify**.
5. Tap **Add**.

- It runs while your Mac is awake and Dot is running. If the Mac slept through several runs, only the newest starts
  late, if it is less than 12 hours old; the rest are skipped. A one-time task always runs, however late.
- Each run starts a new chat, unless you choose **The same chat** under **Chat**.
- The switch on its row pauses it. Its menu has **Run now** and **History**.
- **Run only when something changed** makes it quiet: list web addresses, "mail" or "github", one per line. Dot looks
  at them first, without the AI, and starts the task only when something changed, and at least every sixth time.

## Bots

A **bot** is a helper you set up once: a name, a job, instructions and the actions it may use. It keeps one
conversation with you, so it builds on what you told it before.

1. On **Chats**, tap the write button, then **New bot**.
2. Give it a **Name**, and answer **What should it do?** in one line: "Watch my inbox each morning and tell me what
   needs an answer."
3. Leave **Instructions** empty and tap **Create**: Dot writes them. Read them, then tap **Create** again.

- Your bots are in **Chats**. Write to one in its chat.
- **Start fresh**, in the bot's **⋯** menu, opens an empty chat; the old one stays.
- **Start from a template**, at the top of the new bot page, offers bots already written for common jobs.
- A bot's profile has **Actions**, to limit what it may use.
- Make a bot for work you ask for again and again. For a one-off, a normal chat is simpler.

## Talking to Dot by voice

### Dictation

Tap the microphone in the message box and speak, then tap the check mark. Your words fill the box; check them and send.
Nothing is sent by voice alone. The iPhone writes the words down itself, so no sound leaves it, or your Mac does if you
choose it in **Settings › Voice**. Dot keeps no recording.

### Talk to Dot

**Talk to Dot** is a spoken conversation in a chat: you speak, Dot answers aloud, and what needs work becomes a task in
the chat.

- Switch it on in Dot Pair, **Set up on this Mac › Talk to Dot**. It needs a Mac with Apple's own chip (M1 or later)
  and a Google AI Studio key in **Settings › AI services** on the iPhone.
- Then tap the phone button at the top of a chat (**Call Dot**). The call screen has **Mute** and **End**.
- **While you talk, what the microphone hears goes to Google**, and short lines about the work go there to be spoken.
  On Google's free tier, Google may use them to improve its products.
- What you say and what Dot says appear in the chat as you talk, and stay there afterwards.
- Ending the call does not stop a task: its answer waits in the chat. The stop button
  in the message box stops it.

To hear an answer read aloud, press and hold it and choose **Read aloud**.

## When something goes wrong

### Stop

- **One task:** the stop button in its chat.
- **Everything:** **Stop all** in Dot Pair, then confirm. It ends every task, and nothing new starts until you tap
  **Release the stop** at the foot of **Settings** on the iPhone.
- Stopping does not undo what already happened. A message that went out is out.

### Undo

**Undo**, under **Changes**, puts a file of the newest task back, once the task has ended.

- Only files go back. Sent messages, posts and changes on websites stay as they are.
- A file you changed since the task stays as you left it.

### Where to look

- **The chat:** the answer, its steps, and **Changes**.
- **No model answers:** check the key in **Settings › AI services**, or choose another model in the message box.
- **The phone cannot reach Dot:** open Dot Pair; it says what is missing. The Mac must be awake, and Tailscale signed
  in on both.
- **A scheduled task did not run:** its row in **Scheduled tasks** says why it was skipped.
- **Something else:** Dot Pair says whether Dot is running. In Terminal, in the Dot folder, `uv run dotx doctor` says
  what is wrong and how to fix it. For the logs, turn on **Settings › General › Developer mode**, then open
  **Settings › Maintenance › Diagnostics**.

### If Dot did something you did not want

Stop it, read its steps and undo the files. Fix by hand what Dot cannot take back, such as a sent message. Then pick
a stricter mode, or add a rule, so it asks next time.

## Privacy in plain words

- **Dot sends nothing to the people who make it**: no usage counts, no crash reports.
- **The AI service sees the work.** To do a task, Dot sends the AI model your request, the conversation and what it
  read (files, pages, screenshots). Unless you chose a model that runs on your Mac, this leaves your Mac. You pick the
  model in the message box.
- **What you connect gets its part.** Your mail service, a website Dot visits or a search engine gets what Dot sends
  it.
- **Voice:** dictation audio stays on your devices. For Turkish on the Mac, the model provider can receive
  the words and workspace project names for spelling before you send. **Talk to Dot** sends the sound to Google while it is on.
- **Passwords and cards:** what Dot reads from a page leaves out password and card fields, except in **Ask only to
  pay**. **Ask only to pay** and **Free mode** skip some safety checks; use them for work you trust.
- **Who can reach Dot:** this Mac, your paired phones through your own Tailscale network and, if you switch it on in
  Dot Pair, your own iMessage. Dot is not on the public internet.
- **macOS permissions** (microphone, screen recording, accessibility) are yours to give in **System Settings › Privacy
  & Security**.

## Where to read more

- [Getting started](index.md), [Autonomy](autonomy.md) and [Safety and privacy](safety.md): install, every mode and
  everything that leaves the Mac.
- [Memory and schedules](memory-and-schedules.md) and [Bots](agents-and-campaigns.md): the two in full.
- [Dot on the phone](phone.md) and [Status and known limits](limits.md): pairing in full, and what Dot does not do yet.
