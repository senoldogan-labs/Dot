# A guide to Dot

English · [Türkçe](guide.tr.md)

Dot is an assistant that works on your Mac. You say what you want in ordinary words, and Dot does it: it reads and
writes files, opens apps, uses a browser and, once you connect them, your mail and calendar. It writes down every step,
and it asks you before the steps that matter.

You need a Mac with macOS 15.2 or later. You use Terminal once, to install it, and there is no account to create.

## What Dot is

- **A helper that acts, not only answers.** Dot can change a file, click in a page or send a mail. That is why it asks
  before some steps.
- **Chats, routines and bots.** A chat holds a conversation and the tasks in it. A routine is a task Dot runs on a
  schedule. A bot is a helper you set up for one kind of work.
- **A record you can read.** Every step is kept, with what it did and what came back.
- **Yours to stop.** Stop one task in its chat, or everything with **Stop everything** on the phone.
- **Run from your iPhone.** You talk to Dot in its iPhone app; the Mac does the work.
- **Not a person.** It can be wrong, even when it sounds sure. Check what matters.

## The first ten minutes

### Install Dot

1. On your Mac, open **Terminal** and follow [Install from source](index.md#install-from-source): it installs a few free
   tools, then Dot. Google Chrome is needed for the browser work.
2. `uv run dotx setup` asks where Dot's AI comes from. A *model* is the AI that does the thinking.
   - **Ollama**, a free app that runs models on your Mac or in its cloud. Open Ollama first; sign in to it for its
     cloud models.
   - Or a key from OpenAI, Anthropic, OpenRouter or OpenCode Go. A *key* is a long code you copy from the service's
     website; it stays on your Mac and goes only to that service.
3. When it ends, Dot runs in the background and starts again at each login. There is no Dot window to keep open.

### Pair your iPhone

The iPhone reaches the Dot on your Mac through **Tailscale**, a free app that links your own devices privately.

1. On the Mac, run `pair/install.sh` in the Dot folder. It builds **Dot Pair** and opens it.
2. Follow the step Dot Pair shows (install or open Tailscale, **Set up**, restart Dot) until it shows a QR code.
3. On the iPhone, install Tailscale and sign in with the same account.
4. Get **Dot Next**, the experimental iPhone app (iOS 26 or later): through TestFlight, Apple's app for test versions,
   as **Dot Next Agent**, or installed from the Mac (`ios/Next/scripts/install_phone.sh`).
5. In Dot Next, scan the QR code.

- The phone reaches Dot while the Mac is on and awake. **Keep the Mac awake while it charges**, in the phone's
  **Settings › Devices**, helps while it is plugged in; a closed MacBook lid still puts it to sleep.
- To remove a phone, press **Remove** beside it in Dot Pair; it is signed out at once.
- [Dot on the phone](phone.md) has every detail, and what to do when a step does not work.

### Your first chat

1. In the box that says **Message Dot**, type "Make a packing list for a weekend away" and send it.
2. Dot may ask a question first; answer in the same box.
3. When it is done, the answer appears.
4. Ask a follow-up in the same box: "Make it fit in a carry-on." Dot remembers the conversation.
5. To give Dot a document or a picture, press **+** and add it.

You can close the app while Dot works. It keeps going, and the answer waits in the chat.

## Asking for work

Say the result you want, where, and what must not happen:

- "Find the hotel confirmation in my inbox and tell me the check-in time."
- "Open the library's website and check its Saturday hours."
- "Draft a reply to this mail, but do not send it."

- Connect your accounts first, in **Settings › Connect apps**.
- Tell Dot about yourself in **Settings › Memory**, for example "Answer me in Turkish", with **New note**.

### While Dot works

- A line under your message says what Dot is doing now.
- **Stop** ends the task. What it already did stays done.
- If you send a message while it works, it goes into the task at once. A request that has nothing to do with the task
  starts a task of its own instead.

### When it is done

- The answer is the last message. **Show steps** shows every step and what it returned.
- If the task changed files, **Changes and files** in the chat's menu lists them; **Undo** takes a change back.
- **Retry** asks again: the answer and what came after it leave the chat. **Undo the file changes and retry** also
  takes back its files.
- Every chat stays in the list of chats.

### When Dot needs you

Some steps are yours: a password, a "prove you are a person" check, a permission macOS asks for. Dot stops and hands
the step to you. Do it, then press **I did it**. **Take over** gives you Dot's screen until you hand it back.

## What Dot asks before

### The question card

When a step needs your yes, the chat shows **Dot is asking you**, with what Dot wants to do. Choose **Allow** or
**Not now**. **Make a rule of this** keeps your answer for next time.

In **Settings › Access › How Dot asks**, you can write a rule in your own words, such as "Ask me before deleting
anything". Dot turns it into a rule and shows it to you before anything changes.

### The modes

Each chat has an **Approval mode**, in the chat's settings.

| Mode | What it means |
| --- | --- |
| **Supervised** | You approve every change: files, commands, clicks and messages. |
| **Auto-accept edits** | The default. Edits and everyday work go ahead; Dot asks you about the rest. |
| **Auto** | A second AI answers for you, against what you asked. You are asked only what it is unsure about, and about Dot's own files. |
| **Ask only to pay** | Dot asks only before a payment. Everything else runs, and the record says why it would have asked. |

The mode you pick is remembered by the phone for the next new chat. **Supervised** is a good
start while you learn what Dot does.

### Free mode

**Free mode** is one switch for every chat, in **Settings › Access › How Dot asks**. It is off at first. While it
is on, no task asks you anything but a payment, whatever its chat's mode: Dot sends mail and messages and posts for
you, and writes down why it would have asked. On a phone, switching it on asks you to confirm first.

### Payments always wait for you

**Dot always waits for your yes before paying, in every mode, Free mode too. No rule turns that off.**

- Your yes is your own proof, not a click: Face ID in Dot Next, or a passkey of your Mac that Dot Next confirmed (a
  passkey is a sign-in your devices keep for you). Set it up in **Settings › Devices**, under **Approving payments**.
- If nobody answers, the payment does not happen.

### Tasks started by voice

A task you start with **Talk to Dot** waits for your tap on the screen before it sends a message or mail, posts,
publishes or deletes, in every mode, Free mode too. The microphone hears the whole room, so that last step stays
yours. A yes is never given by voice.

## Routines

A **routine** is a request Dot runs later, once or again and again: a Friday summary, a morning look at a website.

1. Open **Settings › Scheduled tasks** and press **New scheduled task**.
2. Give it a **Name**, and write the request under **What Dot does**. The same words run every time, so write "the
   coming week", not "this week".
3. Under **When**, choose **Once** and pick the date and time, or a repeat: **Every hour**, **Every day**,
   **Weekdays** or **Every week**. For another time, ask Dot in a chat: "Every weekday at 7:30, tell me today's
   meetings." It makes the routine for you.
4. Press **Add**.
5. In the routine's **Edit**, choose under **Notifications** when it tells you.

- A routine runs only while your Mac is awake and Dot is running. A time it misses is skipped, not made up later.
- Each run starts a new chat, unless you choose **The same chat** under **Chat**.
- **Run now** starts it at once. The switch on its row pauses it. **History** lists its runs.
- **Run only when something changed** makes it quiet: list web addresses, or "mail", one per line. Dot looks at them
  first, without the AI, and starts the task only when something changed, and at least every sixth time.

## Bots

A **bot** is a helper you set up once: a name, a job, instructions, the actions it may use, and its own
mode. It keeps one conversation with you, so it builds on what you told it before.

1. Long-press the write button on **Chats** and tap **New bot**.
2. Give it a **Name**, and answer **What should it do?** in one line: "Watch my inbox each morning and tell me what
   needs an answer."
3. Leave **Instructions** empty if you like: Dot writes them when you press **Create**.
4. Choose the actions it may use, or **All actions**, and press **Create**.

- Your bots are on the home screen. Write to one in its chat.
- **Start fresh**, in the menu of the bot's chat, opens an empty chat; the old one stays.
- **Ready-made bots** are bots already written for common jobs.
- Make a bot for work you ask for again and again. For a one-off, a normal chat is simpler.

## Talking to Dot by voice

### Dictation

Press the microphone in the message box and speak. Your words fill the box; check them and send. Nothing is sent by
voice alone. The iPhone writes down what you said itself, or your Mac does when you choose it in **Settings › Voice**;
nobody else gets the sound. Dot keeps no recording.

### Talk to Dot

**Talk to Dot** is a spoken conversation in a chat (**Call <name>** at the top of the chat, which opens a call screen
with Mute and End): you speak, Dot answers aloud, and what needs work becomes a task in the chat.

- Switch it on in Dot Pair on the Mac (**Set up on this Mac** › **Talk to Dot**). It needs a Mac with Apple's own
  chip (M1 or later) and a Google AI Studio key in **Settings › AI services**.
- **While you talk, what the microphone hears goes to Google**, and short lines about the work go there to be spoken.
  On Google's free tier, Google may use them to improve its products.
- What you say and what Dot says appear in the chat as you talk, as typed messages do, and stay there afterwards.
- Ending the conversation does not stop a task: its answer waits in the chat. **Stop** stops it.

To hear an answer read aloud, hold the answer and choose **Read aloud**.

To carry on from an answer in a fresh chat, hold a finished answer and choose **New chat from here**. It opens a chat of
its own with the same bot, holding this chat up to and including that answer, with a line at its top, "From" and the
first chat's name, that leads back. The first chat stays as it was, and what is waiting in it (an approval, a queued
message) does not come along. Pressed again after a failure, it makes the one chat.

## When something goes wrong

### Stop

- **One task:** **Stop** in its chat.
- **Everything:** **Stop everything** in the phone's Settings. It ends every task and starts no routine until you press
  **Release the stop**.
- Stopping does not undo what already happened. A message that went out is out.

### Undo

**Undo**, under **Changes and files**, puts the task's files back. It waits for the task to end first.

- Only files go back. Sent messages, posts and changes on websites stay as they are.
- A file you changed since the task stays as you left it.

### Where to look

- **The chat:** the answer, its steps, and **Changes and files**.
- **No model:** fix it in **Settings › AI services**, or choose a model in the chat's settings.
- **The phone cannot reach Dot:** Dot Pair on the Mac shows what is left. The Mac must be awake, and Tailscale signed
  in on both.
- **A routine did not run:** its row in **Scheduled tasks** says when it ran last and why it skipped.
- **Something else:** Dot Pair says why Dot does not answer and can restart it; **Settings › Maintenance** on the phone
  has the diagnostics.

### If Dot did something you did not want

1. Stop it.
2. Read its steps.
3. Undo the files.
4. Fix by hand what Dot cannot take back, such as a sent message.
5. Pick a stricter mode, or add a rule in **Settings › Access › How Dot asks**, so it asks next time.

## Privacy in plain words

- **Dot sends nothing to the people who make it**: no usage counts, no crash reports. When the app asks GitHub for a
  newer version, that request carries nothing of yours.
- **The AI service sees the work.** To do a task, Dot sends the AI model your request, the conversation and what it
  read (files, pages, screenshots). By default that is a cloud model through Ollama, so it leaves your Mac. To keep it
  on your Mac, choose a model that runs on your Mac in the chat's settings.
- **What you connect gets its part.** Your mail service, a website Dot visits or a search engine gets what Dot sends
  it.
- **Voice:** dictation stays on your Mac where the Mac can write it down. **Talk to Dot** sends the sound to Google
  while it is on.
- **Passwords and cards:** what Dot reads from a page leaves out password and card fields, except in **Ask only to
  pay**. **Ask only to pay** and **Free mode** skip some safety checks; use them for work you trust.
- **Who can reach Dot:** Dot answers on this Mac, and on your phones through your own Tailscale network. It is not
  on the public internet.
- **macOS permissions** (microphone, screen recording, accessibility) are yours to give in **System Settings › Privacy
  & Security**.

## Where to read more

- [Getting started](index.md) and [Project overview](overview.md): install and requirements.
- [Autonomy](autonomy.md) and [Safety and privacy](safety.md): every mode and everything that leaves the Mac.
- [Memory and schedules](memory-and-schedules.md) and [Bots](agents-and-campaigns.md): routines and bots in full.
- [Dot on the phone](phone.md): Tailscale, pairing and the iPhone app.
- [Status and known limits](limits.md): what Dot does not do yet.
