# Dot and your iPhone

Dot's WebDriverAgent screen tools are off (item 3331): `config.toml` ignores the `[phone]` table, the daemon keeps no
link to the phone and a run is offered none of `phone_status`, `phone_snapshot`, `phone_screenshot` or `phone_act`. The
rest of this page describes how the link worked while it was on (item 2334; the rules and why are in
[roadmap item 2333](https://github.com/senoldogann/Dot/blob/main/roadmap/2333.md)): the phone ran WebDriverAgent, an
XCUITest runner app, whose server on port 8100 Dot reached at the first of its `wda_urls` that answered.

**Experimental (Deneysel).** Only `phone_status` has answered on the owner's iPhone; no tap, typing or screen of the
phone is on record yet ([Maturity](maturity.md)). Settings › Devices on the web and Dot Next's handover wear an
Experimental badge.

A run has four tools for it, in the group `phone`:

- `phone_status`: whether the phone answers and whether it is locked, with the address that answered. It says only what
  Dot knows of the link, never anything the phone shows, so it marks no run as one that read outside content. The
  prompt names the phone to a run that has the tool, never its state: a sentence that changed each time the phone
  locked made the provider read the whole prompt again at full price (item 1217).
- `phone_snapshot`: the screen as a list of elements, each with a ref (`p1`, `p2`…), its kind, words, value and place.
- `phone_screenshot`: a picture of the screen, scaled so that a point of it is a point `phone_act` takes.
- `phone_act`: steps in order, `tap` (a ref, or x and y), `type` (a line break is Return), `swipe` (through the middle
  of the screen), `home` and `open_app` (a bundle id). Each step is judged again against the live screen right before
  it is sent; a step whose element is no longer the one the run read is not sent (its kind, words, and the words on its
  row, item 2367: refs count the screen's elements in order, so a mail come in above moves a ref onto another mail's
  Delete), and a `tap` or `type` that names a ref, which taps the element's middle, is not sent when that middle is off
  the screen, under the keyboard or on another element than the one named (item 2368: the step is judged on what it
  names); the result says, step by step, what went out. A request that acts is sent once, never retried: one whose answer was lost is reported as maybe sent.

What the phone's screen shows is content others wrote: it is fenced and marks the run as one that read outside content.
Typed text is counted in an approval card, never shown.

## Handing the phone over

A run reads or drives the phone only while it holds it, since the phone may be in your hand. Its first screen call would
take it as the `take` rule says (the default `idle_then_ask`; `[phone] take` is ignored, item 3331):

- `idle_then_ask` (the default, your choice of 2026-12-01): "Allow while charging and idle". A run takes the phone
  unasked while it is on its charger, unlocked, and its screen has not changed for `idle_s` (120 s, two reads compared inside the daemon and never shown to
  a run); otherwise it asks, as `ask` below does. A phone on its charger that you are only reading counts as idle.
- `ask`: you get a notification, "Dot asks to use your iPhone". Dot Next opens on the question: the
  task's chat, how long (`lease_minutes`, 10 by default, at most 30), and whether the task read web pages or messages
  others wrote. **Allow** asks Face ID, with no passcode to fall back on, and only then answers; **Deny** answers no.
  The call waits `take_wait_s` (120 s) and its wait is not counted against the tool's time. Deny, or no answer, ends
  the call in Dot's words, and that task does not ask again.
- `idle_only`: taken only then, never asked; a task that finds it busy is told so at once.

Only a paired phone that approves payments answers the question or changes the rule (`POST /api/phone/lease/{id}`, `PUT
/api/phone/take`), with its Face ID signature (item 2342): the Mac's token, which a run on the Mac could read, and the
key of a phone it paired with that token cannot hand the phone over. One task holds the
phone at a time, and a task that asks while another holds it, or waits for its answer, is told at once that it is busy;
a helper asks for itself. `GET /api/phone/lease` says who holds it and which question waits.

While a task holds the phone, the daemon serves no write made with that phone's own key (item 2338): an approval
answered, a message or a share sent, free mode or the rule switched from it is refused with 403, "Dot is using this
iPhone for a task", whatever screen of the phone it came from. Reads are served, and so is `DELETE /api/phone/lease`,
where you take the phone back, and nothing else below it (item 2499), and Dot Next's own plumbing (item 2393): the
tokens APNs gives it for its alerts and Live Activities, and the answer to an ask Dot put to the phone (a calendar's
events, its place or a contact), which is the phone's data, not your answer. Its notification choices, a pairing and a payment
key are yours and stay refused. Every paired phone is held while a task holds the iPhone, not only the one that answered Allow
(item 2344): which of them a task drives is not known for sure. The Mac and the web UI on a computer answer as before.
So a task's question to Dot Next (its calendars, location or contacts) fails at once while the phone is held,
saying so, rather than waiting out its time for an answer the daemon would refuse; one the phone took before the
hold began ends saying the same, as whether it was done is not known (item 2370).

New pairing pauses for every phone while a task holds the iPhone. The Mac does not check the sign-in code or spend
a try. After **Take back** or expiry, a code that is still valid works normally. A pairing already saving its new
phone finishes before a task can take the iPhone.

The phone is given back when the task ends, when its time is up, when you press **Take back** (Dot Next's This Mac
page, Settings › Devices on the Mac, or the App Intent "Take My Phone Back from Dot" from Siri, the Action button or a
Shortcut; `DELETE /api/phone/lease`), and when you take it: before each call and each frame
of the live view Dot looks at the app in front, and another app than the one it left there (you switched apps, a call
came in) or a locked phone ends the hold; a frame taken while a task's batch runs, which changes apps itself, tells
no switch (item 2366), the first one after it does. Under `idle_*` the phone leaving its charger ends it too. A touch inside the
same app is not seen; the next step is judged on the live screen, so a screen you moved stops the batch.
A hold whose time is up is ended as `expired` (item 2494) at the next look at it: the task's next phone call, or
Dot Next and Settings › Devices reading who holds the phone. **Take back** pressed after you allowed and before the task
went on hands it nothing either: its call ends with "the owner took the iPhone back".

A locked phone can be neither read nor driven: WebDriverAgent cannot enter a passcode. After you Allow (Face ID has just
unlocked the phone) Dot goes past the lock screen with a swipe up; a phone still locked ends the call with "unlock it,
then Dot can go on".

## What is never done, in any mode

These are refusals of the phone tools themselves, in yolo and free mode too:

- **Password managers, Wallet and authenticators** (Passwords, 1Password, Bitwarden, LastPass, Dashlane, Keeper, Proton
  Pass, Enpass, NordPass, Google's and Microsoft's Authenticator, Authy, Duo
  Mobile, Okta Verify, KeePassium, Strongbox, 2FAS: item 2369), and screens whose title is Settings'
  Passwords or Passkeys, Wallet & Apple Pay, or an account's Payment & Shipping: never read, never opened, never cast.
  An app is known by the bundle id iOS gives before a word of its screen is read.
- **Dot Next, and Dot's web UI in a browser** (a page whose title is Dot's or whose address is a host of `[server]
  reach`), and anything that names Dot Next (its row in a share sheet, its notification): never read, never driven.
  Its approval cards, the free mode switch and the pairing are there, and Dot Next answers a card without Face ID.
- **Shortcuts and Settings**: never driven. An automation built in Shortcuts runs later with nobody holding the phone;
  Settings can silence Dot's notifications, switch off Tailscale or UI testing. Change them yourself.

On the Mac, Dot's own window and System Settings ask in every mode but yolo; the phone is stricter.

## What asks

As on the Mac, by the policy's own words, and yolo and free mode ask nothing but a payment (and, in a run started by
voice, a message, a post, a release or a deletion, among them a line sent below, item 2652):

- a tap on Send or on a key of the keyboard that sends (Return, send, go, gönder, lähetä…, or a key whose name cannot be
  read), and a line break typed in any app but Notes, Pages, Word and Reminders: a message sent for you;
- any tap in Phone or FaceTime, and a tap on an element that names a call: a message sent for you;
- typing into a secure field, or with a secure field on the screen and no known field: a credential;
- a tap on Post, Delete or Follow;
- a tap on Pay or Buy, and every step in a money app (PayPal, Revolut, Venmo, Wise, Cash App, Klarna, MobilePay, the
  banks', an app whose name says bank, pankki or banka): a payment, which waits for your yes in every mode. Apple Pay and
  an App Store purchase need the side button and Face ID, which Dot cannot give.

## Watching it

While a task holds the phone, its live view (Dot's computer in the side panel on the Mac and on another device, the
run's stream `GET /api/runs/{id}/screencast`) shows the phone's screen under "iPhone · <app>". Before each picture Dot
reads what the screen shows (item 2346) and sends no frame of a password manager or a passwords pane, of Dot Next, of
Dot's web UI in a browser, or of Notification Center listing Dot Next's notices; a frame whose app changed while it was
taken is dropped and ends the hold. Reading the screen first costs time, so frames come less often than twice a second.
A banner that slides over another app is SpringBoard's and is not in that app's screen, so it is not seen: Dot's own
notifications carry fixed words only ("Dot asks for approval", "Open Dot to see it"), never what they are about. The
phone itself shows what Dot does.

## With the phone locked

What needs the screen needs the phone unlocked and handed over. Without it, Dot Next answers the calendar
asks of the `phone_app` tools when a push wakes it, locked or not ([Phone](phone.md), item 2335). iOS lets no app send
an iMessage or an SMS without your tap, nor a server start a Shortcut, nor an app open on a locked phone: a message Dot
sends for you goes from the Mac's Messages, from the same Apple ID, and asks where it asks today.

## Away from home

The phone is reached over Tailscale (its VPN On Demand on), and the question reaches you by push wherever you are. If
WebDriverAgent stops away from home, Dot cannot start it again until the phone is on the Mac's network or cable (below).

**WebDriverAgent has no password and listens on every network of the phone.** Whoever reaches its port can drive the
phone: a program on your Mac (the sandbox of a run's processes denies ports 8100 and 9100 at every address, items 2337
and 2345, and usbmuxd's socket, which forwards the phone's ports over
a cable or Wi-Fi sync, and CoreDevice's services, through which `devicectl` launches an app on the phone,
item 2364, and Dot's browser and web tools refuse them, item 2343,
no run loading an extension into its browser, items 2363, 3242 and 3256; a redirect hop a frame of another site starts is
sent before Dot can judge it, [Browser](browser-and-computer-use.md); an
address in `wda_urls` at 80 or 443, WebDriverAgent behind a proxy, with the port written out or not, is guarded by none
of this (item 2365: refusing those would refuse the whole web), and a
run you started in yolo has no sandbox), and anyone on the same
Wi-Fi as the phone, in a café or a hotel. Run
WebDriverAgent only on networks you trust until it checks a token (phase 3).

## Keeping it reachable

The daemon keeps WebDriverAgent up. Every `check_every_s` seconds it asks `/status` and `/wda/locked`, which answer
without a session, locked or not. When no address answers and `xcrun devicectl list devices` lists the phone as
available, it launches the runner app again with `xcrun devicectl device process launch --device
<udid> --terminate-existing <runner_bundle>` and looks for its server for 40 seconds, the time its looks take counted;
a launch that fails, or whose server stays silent (a phone out of the Mac's reach), is not tried again for five
minutes; the log's `phone_relaunch_failed` carries the first line (300 characters at most) of what `devicectl` said. A
round that fails for any reason, `xcrun` missing or a listing devicectl did not write among them, is logged
(`phone_keeper_round_crashed`, with its traceback, when it is not one of Dot's own errors) and the keeper tries again,
waiting twice as long for each round in a row that failed, up to ten minutes (item 1313): it never ends before the
daemon does. An address that answers but does not say whether the phone is locked (a refusal, or another device at that
address on the home network) leaves the link *unclear*, and what it answered goes to the daemon's log, never to a run.

A phone that stays out of reach, or unclear, for `notify_after_s` seconds is told to you once, as any other notice of
Dot's, and not again until it has been up (reachable and unlocked); a locked phone is never told, since locking it is
how you use it. A tap on the notice opens Settings › Devices, whose first card said how the link stood and for how
long, locked included, and a run that looked with `phone_status` saw it too. Keep the
phone unlocked while it charges when Dot is to work on it: Settings › Display & Brightness ›
Auto-Lock › Never, with Low Power Mode off (it holds Auto-Lock at 30 seconds). `GET /api/iphone` gives the state of
the last look.
That card, the handover's and the payments' are each read on their own (item 2497): one whose read fails says "This
could not be loaded" with Try again in its place, and the others show as ever.
