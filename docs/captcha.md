# Captcha and human checks

**Experimental (Deneysel).** See [Maturity](maturity.md).

Dot solves the human check in front of it — hCaptcha, reCAPTCHA, Cloudflare Turnstile, a site's own "Press & Hold" or
"Verify you are human" — in its own Chrome, and then carries on with the task. It does not stop to ask the owner; that
is a standing instruction. The one exception is a Cloudflare challenge page it cannot pass, which goes to the owner
([below](#a-cloudflare-challenge-page)).

## How it is solved

- `browser_captcha` finds the check itself, in the page or in any frame of it, and passes the mechanical part in one
  call. It reads the DOM of every frame for the widgets it knows (hCaptcha, reCAPTCHA, Cloudflare Turnstile) and for a
  pressable button that says what it wants ("Press & Hold", "Verify you are human", "I'm not a robot"), takes each
  box in CSS pixels of the main frame's viewport, presses the checkbox or holds the button down (a hold jiggles the
  pointer once and lets go when the widget stops asking for it), and reads the page again every 120 ms until the check
  clears: the widget gone, its box checked, the site's token set, or the widget's own success words. A page that is
  still checking itself (Cloudflare's interstitial, Turnstile's spinner) is watched the same way, and the call returns
  the moment it goes on.
- A page that could not be read is never a page that passed (item 1295). A frame that does not answer in time or goes
  away while it is read, when it is the page itself, a frame that showed a check a moment ago or a captcha widget's
  own frame, makes the reading `unreadable`: it is read again until the time is up, and a call that ends so answers
  `unfinished` — "could not read the page, look at it" — instead of `passed` or "no check here". Just before a press the
  page is read once more: a check that slid is waited for and pressed where it stops (up to about 0.7 s), one that kept
  moving is not pressed, and the pixel must be the check's own: `document.elementsFromPoint` in the frame the check
  lives in, and for a widget in a frame the `<iframe>` itself in every document above it, must show the check's element
  on top, with nothing of the page's own over it (a cookie wall, a promo). A press that is not made says what covers it.
  The press is still weighed against the last snapshot as before. The probe reads a node's `textContent` before its
  `innerText` and looks at the first thousand and the last two thousand candidate nodes of a page of more than three
  thousand, so a very long page costs what a short one does.
- What needs eyes comes back from that call as the check's own picture at twice its size, the box it came from, the
  tile count when the widget names it, and the box of its Verify / Next button. `browser_act` with `click_at` presses a
  tile by its pixel, `drag_at` presses at one pixel and lets go at another: an hCaptcha "drag the shape to the loop
  that is closed" puzzle, or a slider.
- `browser_screenshot` is still there for a check the call does not know: a JPEG of the viewport whose pixels are CSS
  pixels, with each interactive element marked by its snapshot ref at its corner (item 1261).

The method is the built-in `captcha` skill (`src/dotagent/skills/builtin/captcha/SKILL.md`): the first call, the image
grid, the drag puzzle, Cloudflare's wait, the three-attempt limit, and what a failure looks like. The system prompt
says the same in one line, so a run does not turn a check into a question.

## A Cloudflare challenge page

A challenge page answers 403 or 503 with `cf-mitigated: challenge`, or has a title such as "Just a moment..." (also
as a Turkish Chrome shows it). The page view says so in its first line. Cloudflare draws Turnstile's checkbox inside a
closed shadow root in a frame of its own, which no script can read, so Dot knows the widget by its `<iframe>`, runs
nothing of its own inside it, and presses where the box sits. Every press of Dot's, `click_at` and `drag_at` too, comes
with a pointer that travels to the pixel over 8 to 12 moves.

A challenge can still tell a Chrome that speaks DevTools from one that does not. So the third `browser_captcha` call in
a row that leaves a challenge page standing hands it to the owner (a page of the site read without its challenge starts
the count again), and `browser_handoff(url, timeout_s=300)` does so at once:

1. Dot's Chrome closes, which refuses the call while another chat works in it. Every tab of Dot's is gone after it.
2. The same profile opens in an ordinary window of the same Chrome, with no automation switch, the profile's own
   keychain and sync off (without that switch Chrome deleted the history older than 30 days).
3. The owner is told "Tarayıcıda doğrulamayı geç" and clicks the check.
4. Dot watches the profile's cookie and history files, read only, for a `cf_clearance` cookie or a title of the site
   that is no challenge's. A challenge page says its title in the language Chrome asks for, so the one Dot's browser
   showed for it is a challenge's too. Chrome writes these files some seconds late.
5. Dot quits that window, so Chrome writes its cookies out, starts its own Chrome on the profile again and opens the
   page.

It works with Dot's own Chrome only: in the owner's Chrome the check is passed in its tab, and Incognito keeps no
cookie to carry back. The plain window is Chrome as it is: Dot's URL rules are checked for the address it opens, not
for what the page then loads or where it goes.

## What it is not

- Not a CAPTCHA farm or a solving service: the check is solved in the owner's own session, by looking at it. No image
  or token leaves the Mac for a third party.
- Not a way past a site's access control for a flow the owner is not in: this is for his own application, his own
  account, his own form. It does not create accounts or send spam.
- Not an exploit: a Cloudflare block ("Sorry, you have been blocked", a Ray ID, no checkbox) is reported, not
  hammered. A WAF, a rate limit and a login wall stay walls.

## When it fails

`browser_captcha` answers `unfinished` with the check's picture as it stands. After three honest attempts (other tiles,
the other closed loop, a new tab for Cloudflare, the audio challenge once) the tab is left open and the result says what
is left. A Cloudflare challenge page goes to the owner instead. A check is a step in the work, not a reason to sit on the
page until it times out.
