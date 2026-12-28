# Security scan: the forms of a host you own or may test

**Experimental (Deneysel).** See [Maturity](maturity.md).

`security_scan` (item 781) reads the forms of a page on a host in `[recon] owned_hosts` or in a scope (`[recon] scopes`
in the config file, or `scopes.toml`, which `dotx scope` writes), and tries a small, benign set of payloads on them: SQL injection, reflected XSS, a login bypass and
default credentials. It is the quick check an owner runs after shipping a form, before a real assessment, and the
first pass over a bug bounty target the owner's scopes allow.

It is not a scanner for someone else's site. The host must be in `[recon] owned_hosts` (a name there covers its
subdomains) or in a scope a program published — `dotx scope add` writes one in a command, a run registers one with
`scope` (action `add`) from the program's page, and `dotx scope check <host>` says who covers a host
([Recon](recon.md)); every form action must stay on that host, the payloads change no database on their own, the
requests are capped, and the report says what a form answered instead of dumping a page. A target in a scope has its
report end with the program's name and its rules.

## Use

```json
{"target": "https://example.com/login", "depth": "forms"}
```

lists the forms and their fields without sending anything. Then:

```json
{"target": "https://example.com/login", "depth": "payloads", "max_attempts": 40}
```

tries the payloads. `max_attempts` (1–120, default 40) counts form submissions, not fields (a login form's first, a
login nobody has, among them); each waits for its answer
and the next one follows after a short pause. The tool runs in the `recon` tool group and is available in every run
mode; it is a high-risk network action, so a mode that asks before such an action asks here too. Sending the payloads
submits the forms, which is an act: a research run, which only observes, may list the forms and is refused the
payloads before anything is sent or asked (item 2536).

## What it tries

| Class | Payloads | What the answer shows |
| --- | --- | --- |
| SQL injection | a quote, a tautology (`' OR '1'='1`), a false one, `admin'--` | a database error's words in the page |
| Reflected XSS | `<script>alert(1)</script>`, an `svg onload`, an `img onerror` | the exact payload comes back unescaped |
| Login bypass | `' OR '1'='1' -- `, `admin'--`, `' OR 1=1#`, `" OR ""="` | an answer unlike the refusal of a login nobody has: a redirect away from the login (high), or a 2xx where it got an error, a cookie it did not get, a signed-in page's words it did not show (medium) |
| Default credentials | admin/admin, admin/password, root/root, test/test, and three more | the same signs, measured the same way |

A login form is found by its password field; every other form is tried field by field. A login form is first sent a
login nobody has, and its answer is the measure of every other (item 2539): a site that sets a session cookie or
greets on every answer, or refuses in words no list holds, shows no sign by that alone. When that first login gets no
answer, the form's other logins are not sent and the report says so. Hidden fields keep the value
the page gave them (a CSRF token is sent back), a checkbox and a radio keep the page's value, and a select keeps its
selected option. A form that posts to another host is skipped and said to be. A form's answer is read as it comes,
for a GET form as for a POST one: a redirect is not followed, so no payload reaches another host through one (item
2535).

## What it does not do

- It does not test a host outside `[recon] owned_hosts` and the scopes of the bug bounty programs you are in
  (`[[recon.scopes]]` and `dotx scope`, see [Recon](recon.md)); that is the one gate, and it is the same one `recon`'s
  port scan uses. A `scopes.toml` that cannot be read stops the scan with the file and the line named.
- It drops nothing and takes nothing: the SQL payloads ask a question, the XSS payload only shows whether the page
  encodes its input, and the default credentials are the first ones a fresh install leaves behind, not a credential
  list. It does submit the forms, so a form whose job is to keep what it is sent keeps the payloads: a comment form
  publishes them as comments, a contact form sends them, a sign-up form adds them. List the forms first and leave
  such a page out, or test it on a copy of the site.
- It does not try to get around a WAF, a CAPTCHA or a rate limit, and it does not keep a session: a login is judged by
  its answer, not by following it into the site.
- It is a quick check, not a substitute for a full assessment. A clean result says these forms answered these
  payloads without a sign; it does not say the site is secure.

## The report

The result opens with the host, the page, the forms and how many attempts were sent and answered, then a finding for
each sign:

```
Security scan of example.com: 2 form(s) on /login, 18 attempt(s) sent, 18 answered.

  /login (POST): username, password
  /search (GET): q

Findings
  [high] Login bypass — /login (username): `' OR '1'='1' -- ` answered 302 to /dashboard, where a login nobody has was not sent
  [medium] Reflected XSS — /search (q): `<script>alert(1)</script>` came back unescaped
```

The page's own words in a finding are untrusted input, and the result is marked as such. Fix the form: a parameterized
query, output encoding, a check that does not trust the name, and no default account.

Only an answer is judged (item 2538). An attempt that got none (a dropped connection, a timeout, an address the web
tools refuse) is counted on a line of its own with the first reason, and a clean line speaks only of the answers that
came; when no attempt was answered the scan fails and says nothing of the forms. The attempts stop after 150 seconds,
within the tool's limit of 180, and the report says how many were not sent, so a slow host leaves the findings so far
rather than none. A page whose forms all post to another host gets no clean line either: nothing was sent.
The attempts `max_attempts` leaves out are counted too, and keep the clean line to the answers that came: a cap
that lets only a login form's first login through does not call the form clean.

## When a model declines the work

A model may read security work on a target in scope as harm and decline it. The refusal does not end your run (item
2201): the step goes to a standby or the main model of another family, told the context openly (the program, its rules
and the host's place in the scope, your words when you sent the task, and that the work is finding and reporting, not
exploiting); with no such model the same model is told it once. A model that declines again says in one line which
part it will not do and does the rest; a third no ends the run with the model's words, and its page offers **Restart
on…**, where you pick the model to start the task again on. Dot never words a model's answer for it. To have the model you trust with this work take it from the start, choose it in the message box when you start the task; see [Models](models.md) (item 1889).

## A note on permission

The scan is for a host the owner listed as theirs, or one a program or an engagement they are in allows them to
test. A scope is that allowance written down: the owner writes it with `dotx scope add`, or a run they asked to test a
program writes it with `scope` (action `add`) from the program's published scope page — each host written on that page
(a bug bounty platform's, or one served from that host or a name above it) or in the owner's own words (what they typed:
never a question of Dot's nor an option of one they tapped, item 2610), never a private address, a local name or this
Mac ([Recon](recon.md)) — and `dotx scope list` shows each with its rules. Running the scan against a host neither
covers is not a test; it is an attack on someone else's system, and the law treats it that way. If a client asks for
one, their written permission and the scope belong in the run before the target does.
