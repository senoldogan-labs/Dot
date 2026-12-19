# A guide to Dot

English · [Türkçe](guide.tr.md)

Dot is an assistant that works on your Mac. You say what you want in ordinary words, and Dot does it: it reads and
writes files, opens apps, uses a browser and, once you connect them, your mail and calendar. It writes down every step,
and it asks you before the steps that matter.

You need a Mac with macOS 15.2 or later. You do not need Terminal, and there is no account to create.

## What Dot is

- **A helper that acts, not only answers.** Dot can change a file, click in a page or send a mail. That is why it asks
  before some steps.
- **Chats, routines and bots.** A chat holds a conversation and the tasks in it. A routine is a task Dot runs on a
  schedule. A bot is a helper you set up for one kind of work.
- **A record you can read.** Every step is kept, with what it did and what came back.
- **Yours to stop.** Stop one task in its chat, or everything from **Settings › System**.
- **The same Dot on your iPhone.** The phone is another screen for the Dot on your Mac; the Mac does the work.
- **Not a person.** It can be wrong, even when it sounds sure. Check what matters.

## The first ten minutes

### Install Dot

1. On your Mac, open the [latest release](https://github.com/senoldogann/Dot/releases/latest) and download the file
   whose name ends in `universal.dmg`.
2. Open it and drag **Dot** into **Applications**. Open Dot from Applications.
3. The **Set up Dot** window checks the Mac: macOS 15.2 or later, and Google Chrome for the browser work. Without
   Chrome it offers **Get Chrome**, and the setup goes on. Press **Continue**.
4. Choose where Dot's AI comes from. A *model* is the AI that does the thinking.
   - **Ollama**, a free app that runs models on your Mac or in its cloud. Open Ollama first; sign in to it for its
     cloud models.
   - Or a key from OpenAI, Anthropic, OpenRouter or OpenCode Go. A *key* is a long code you copy from the service's
     website; it stays on your Mac and goes only to that service.
5. Press **Install Dot** and wait. Each step is listed. If one fails, it says what to do, and **Try again** goes on.
6. When Dot is ready, its window opens by itself and Dot sits in the menu bar. You do not install anything else first.

### Sign in

There is no Dot account. The Dot app signs you in when it opens its window. If a browser shows Dot's sign-in page,
open the Dot app instead.

### Your first chat on the Mac

1. In the box that says **Message Dot**, type "Make a packing list for a weekend away" and send it.
2. Dot may ask a question first; answer in the same box.
3. When it is done, the answer appears. The answer's foot has **Show steps**, which opens the steps it took (the line **Worked for …** under it is off until you turn on Settings › General › Chat › **Show working time**).
4. Ask a follow-up in the same box: "Make it fit in a carry-on." Dot remembers the conversation.
5. To give Dot a document or a picture, press **+** and choose **Add files**.
6. From any app, ⌘⇧Space opens a new chat with Dot.

You can close the window while Dot works. It keeps going, and the answer waits in the chat.

### Your first chat on the iPhone

The iPhone uses the Dot on your Mac through **Tailscale**, a free app that links your own devices privately. The
iPhone needs iOS 17.5 or later.

1. On the Mac, open **Settings › Devices** and do its three steps in order: install Tailscale (**Get Tailscale**), press
   **Set up**, then **Restart Dot**. The page shows what is done and what is left.
2. On the iPhone, install Tailscale and sign in with the same account.
3. On the Mac, under **Set up a phone**, choose **Open Dot** and scan the QR code with the iPhone's camera. Safari
   opens Dot.
4. In Safari, choose **Share › Add to Home Screen**.
5. On the Mac, under **Sign-in code**, press **Show code**. On the iPhone, open Dot from its new icon and type the code.
   A code works once, for ten minutes.
6. Your chats from the Mac are in the list. Open the packing list and ask a follow-up.

- The phone reaches Dot while the Mac is on and awake. **Keep this Mac awake while it charges**, in Settings › Devices,
  helps while it is plugged in; a closed MacBook lid still puts it to sleep.
- **Dot Next** is an experimental iPhone app (iOS 26 or later). It comes through TestFlight,
  Apple's app for test versions, as **Dot Next Agent**, or is installed from the Mac
  (`ios/Next/scripts/install_phone.sh`). To pair it, press **Show code** on the Mac and scan
  the second QR code beside the code.
- To remove a phone, use **Settings › Devices**; it is signed out at once.
- [Dot on the phone](phone.md) has every detail, and what to do when a step does not work.

## Asking for work

Say the result you want, where, and what must not happen:

- "Find the hotel confirmation in my inbox and tell me the check-in time."
- "Open the library's website and check its Saturday hours."
- "Draft a reply to this mail, but do not send it."

- Connect your accounts first, in **Settings › Connect apps**.
- Tell Dot about yourself in **Settings › Memory**, for example "Answer me in Turkish", and press **Remember**.

### While Dot works

- A line under your message says what Dot is doing now.
- **Stop** ends the task. What it already did stays done.
- If you send a message while it works, it goes into the task at once. A request that has nothing to do with the task
  starts a task of its own instead.

### When it is done

- The answer is the last message. **Show steps** in its foot opens every step and what it returned (so does the line **Worked for …**, when Settings › General › Chat › **Show working time** is on).
- If the task changed files, **What the task changed** lists them: **Review** opens them, **Undo** takes them back.
- **Retry** asks again: the answer and what came after it leave the chat. **Undo the file changes and retry** also
  takes back its files.
- Every chat stays in the sidebar under **Chats**.

### When Dot needs you

Some steps are yours: a password, a "prove you are a person" check, a permission macOS asks for. Dot stops and hands
the step to you. Do it, then press **I did it**. **Take the browser over** gives you the page; **Return control** gives
it back.

## What Dot asks before

### The question card

When a step needs your yes, the chat shows **Dot is asking you**, with what Dot wants to do. Choose **Allow** or
**Not now**. **Make a rule of this** keeps your answer for next time.

In **Settings › Rules**, you can write a rule in your own words, such as "Ask me before deleting anything". Dot turns it
into a rule and shows it to you before anything changes.

### The modes

Each chat has an **Approval mode**, under **Model and options** next to the message box.

| Mode | What it means |
| --- | --- |
| **Supervised** | You approve every change: files, commands, clicks and messages. |
| **Auto-accept edits** | The default. Edits and everyday work go ahead; Dot asks you about the rest. |
| **Auto** | A second AI answers for you, against what you asked. You are asked only what it is unsure about, and about Dot's own files. |
| **Ask only to pay** | Dot asks only before a payment. Everything else runs, and the record says why it would have asked. |

The mode you pick on the home screen is remembered by that browser for the next new chat. **Supervised** is a good
start while you learn what Dot does.

### Free mode

**Free mode** is one switch for every chat, in **Settings › Rules** under **How Dot asks**. It is off at first. While it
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

1. Open **Routines** in the sidebar (it is **Settings › Scheduled tasks**) and press **New routine**.
2. Give it a **Name**, and write the request under **Goal**. The same words run every time, so write "the coming
   week", not "this week".
3. Under **When**, choose **Once** and pick the date and time, or **Repeats** and press **Every hour**,
   **Daily at 09:00**, **Weekdays at 09:00** or **Mondays at 09:00**. For another time, ask Dot in a chat: "Every
   weekday at 7:30, tell me today's meetings." It makes the routine for you.
4. Under **Notifications**, choose when it tells you: **Always**, **Only when it fails or needs me** or **Never**.
5. Press **Add routine**.

- A routine runs only while your Mac is awake and Dot is running. A time it misses is skipped, not made up later.
- Each run starts a new chat, unless you choose **The same chat** under **Chat**.
- **Run now** starts it at once. The switch on its row pauses it. **History** lists its runs.
- **Run only when something changed** makes it quiet: list web addresses, or "mail", one per line. Dot looks at them
  first, without the AI, and starts the task only when something changed, and at least every sixth time.

## Bots

A **bot** is a helper you set up once: a name, a job, instructions, the actions it may use, and its own
mode. It keeps one conversation with you, so it builds on what you told it before.

1. Press **New bot** in the sidebar.
2. Give it a **Name**, and answer **What should it do?** in one line: "Watch my inbox each morning and tell me what
   needs an answer."
3. Leave **Instructions** empty if you like: Dot writes them when you press **Create**.
4. Choose the actions it may use, or **All actions**, and press **Create**.

- Your bots are in the sidebar under **Bots**. Write to one in its chat.
- **Start fresh**, in the bot's **…** menu, opens an empty chat; the old one stays.
- **Ready-made bots** are bots already written for common jobs.
- Make a bot for work you ask for again and again. For a one-off, a normal chat is simpler.

## Talking to Dot by voice

### Dictation

Press the microphone in the message box and speak. Your words fill the box; check them and send. Nothing is sent by
voice alone. Where your Mac can (macOS 26 or later), the Mac itself writes down what you said, from the iPhone too,
and nobody else gets the sound. Otherwise the browser does it, and Apple or Google may receive the sound. Dot keeps no
recording.

### Talk to Dot

**Talk to Dot** is a spoken conversation in a chat, on the Mac or in the iPhone app (**Call <name>** in the chat's ⋯
menu, which opens a call screen with Mute and End): you speak, Dot answers aloud, and what needs work becomes a task in the chat.

- Switch it on in **Settings › General › Voice**, under **Talk to Dot (Gemini Live)**. It needs a Mac with Apple's own
  chip (M1 or later) and a Google AI Studio key in **Settings › AI services**.
- **While you talk, what the microphone hears goes to Google**, and short lines about the work go there to be spoken.
  On Google's free tier, Google may use them to improve its products.
- What you say and what Dot says appear in the chat as you talk, as typed messages do, and stay there afterwards.
- Ending the conversation does not stop a task: its answer waits in the chat. **Stop** stops it.

To hear an answer read aloud, press the speaker under it; on the iPhone, hold the answer and choose **Read aloud**.

To carry on from an answer in a fresh chat, press **New chat from here** (the branch mark) under a finished answer on the web. It opens a chat of its own
with the same bot, holding this chat up to and including that answer, with a line at its top, "From" and the first chat's name, that leads back. The first
chat stays as it was, and what is waiting in it (an approval, a queued message) does not come along. Pressed again after a failure, it makes the one chat.

## When something goes wrong

### Stop

- **One task:** **Stop** in its chat.
- **Everything:** **Settings › System › Emergency stop**, **Stop everything**. It ends every task and starts no routine
  until you press **Release**.
- Stopping does not undo what already happened. A message that went out is out.

### Undo

**Undo**, under **What the task changed**, puts the task's files back. It waits for the task to end first.

- Only files go back. Sent messages, posts and changes on websites stay as they are.
- A file you changed since the task stays as you left it.

### Where to look

- **The chat:** the answer, its steps, and **What the task changed**.
- **No model:** a **Set up a model** card on the home screen says what is missing; fix it in **Settings › AI services**, or
  choose a model in the message box.
- **The phone cannot reach Dot:** **Settings › Devices** shows what is left. The Mac must be awake, and Tailscale signed
  in on both.
- **A routine did not run:** its row in **Routines** says when it ran last and why it skipped.
- **Something else:** **Settings › System** has health checks and **Restart Dot**; **Settings › Diagnostics** has Dot's
  log to send to someone helping you.

### If Dot did something you did not want

1. Stop it.
2. Read its steps.
3. Undo the files.
4. Fix by hand what Dot cannot take back, such as a sent message.
5. Pick a stricter mode, or add a rule in **Settings › Rules**, so it asks next time.

## Privacy in plain words

- **Dot sends nothing to the people who make it**: no usage counts, no crash reports. When the app asks GitHub for a
  newer version, that request carries nothing of yours.
- **The AI service sees the work.** To do a task, Dot sends the AI model your request, the conversation and what it
  read (files, pages, screenshots). By default that is a cloud model through Ollama, so it leaves your Mac. To keep it
  on your Mac, choose a model that runs on your Mac in the message box.
- **What you connect gets its part.** Your mail service, a website Dot visits or a search engine gets what Dot sends
  it.
- **Voice:** dictation stays on your Mac where the Mac can write it down. **Talk to Dot** sends the sound to Google
  while it is on.
- **Passwords and cards:** what Dot reads from a page leaves out password and card fields, except in **Ask only to
  pay**. **Ask only to pay** and **Free mode** skip some safety checks; use them for work you trust.
- **Who can reach Dot:** Dot's page opens on this Mac, and on your phones through your own Tailscale network. It is not
  on the public internet.
- **macOS permissions** (microphone, screen recording, accessibility) are yours to give in **System Settings › Privacy
  & Security**.

## Where to read more

- [Getting started](index.md) and [Project overview](overview.md): install and requirements.
- [Autonomy](autonomy.md) and [Safety and privacy](safety.md): every mode and everything that leaves the Mac.
- [Memory and schedules](memory-and-schedules.md) and [Bots](agents-and-campaigns.md): routines and bots in full.
- [Dot on the phone](phone.md): Tailscale, pairing and the iPhone app.
- [Status and known limits](limits.md): what Dot does not do yet.
