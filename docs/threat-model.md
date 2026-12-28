# Threat model

What Dot protects, from whom, and which boundary holds. [Safety and privacy](safety.md#safety) has the rules in full,
[Status and known limits](limits.md) what a boundary does not reach, and
[SECURITY.md](https://github.com/senoldogann/Dot/blob/main/SECURITY.md) how to report a hole, in private.
Code paths are under `src/dotagent/`.

Dot runs with the owner's rights on their Mac. A change is judged by what it lets a run do.

## What is protected

- **Payments.** A step the policy reads as a payment waits for the owner in every mode (`policy/engine.py`,
  `payment_guard`). A yes to its card needs the owner's proof, Face ID in Dot Next (`agent/approvals.py`);
  [Freedom](freedom.md#the-exceptions-with-the-code-that-makes-each) says which runs that proof does not bound.
- **Secrets.** Keys, passwords and tokens (`secrets.py`, `vault/`). A value given on a run's card is held for that chat
  for 24 hours and masked in what tools return: a guard against printing it by chance, not against a run that means
  to send it. A value the owner keeps stays in the Keychain, is given to a chat as a saved login is
  ([Safety](safety.md)) and is masked for as long as it is kept, but for one the run asked for as text (a user name, an
  id). It is bound to no chat and no host. A website's login typed on a card is typed by Dot alone, on pages of exactly
  the address the card named, and no command is handed it; a `yolo` or free run's command can still read the file it
  is held in. The desktop tools stay out of password managers.
- **Accounts.** What goes out in the owner's name. A message or a post is a question in `ask`, which the owner answers,
  and in `auto`, which the main model answers, but for a chat Dot opened itself. A vault login asks the owner in both
  ([the mode table](freedom.md#what-each-flag-does-in-each-way-a-run-stands)).
- **The Mac and Dot itself.** Privilege, system settings, and Dot's own files, key and database. A step that changes
  one of the first two or Dot itself is a question in the asking modes.

## Who may attack, and what holds

- **Content third parties can author** (a page, a screen, a mail, a server's answer, what a command that reached the
  network printed). It marks the run untrusted, and a page, a screen, a mail or a server's answer reaches the model
  fenced as data (`tools/`). In the asking modes the policy then raises outward and lasting steps
  (`policy/engine.py`). In `yolo` and free mode the main model checks, by default, the steps listed under
  *Outside content in yolo* in [Safety](safety.md#safety). An untrusted run is refused a step whose words would send
  a secret Dot holds out of the Mac, in every mode but free mode (`policy/egress.py`).
- **A page in Dot's browser.** What it says is untrusted content. A script a run evaluates in it presses no control
  that pays (`policy/script_press.py`). The web tools reach public addresses unless the owner allows more
  (`web/addresses.py`).
- **A web page calling the daemon.** The API checks `Host`, `Origin` and Fetch Metadata and, on all but a few public
  routes, wants a token (`server/guard.py`). A page a run showed is sandboxed and cannot reach the API.
- **Another device on the network.** The daemon binds loopback only (`server/guard.py`, `require_loopback`). A phone
  comes in through the owner's private network with its key. A pairing code lasts ten minutes and works once, and
  wrong tries back off (`server/pairing.py`).
- **Another program on the Mac.** The API answers it only with the token, and a client sends the token only to a daemon
  that proves it holds it (`server/guard.py`, `daemon_proof`).
- **A stolen phone key.** Each phone has its own key, stored as a hash, and Dot Pair removes it at once
  (`server/phones.py`). It cannot add or remove a way in, read a vault secret or use an undeclared route
  (`server/phone_routes.py`). The key alone is no yes to a payment. It can start runs, in `yolo` too
  ([Phone](phone.md)), so it can have a run use a saved key, as it can answer an approval; it reads none.
- **A malicious plugin or MCP server.** A plugin's server starts only after the owner approves it
  (`plugins/approval.py`). What a server answers is untrusted content (`tools/mcp_result.py`). The word of a server Dot
  did not choose does not make a tool a read ([MCP servers](extending.md#mcp-servers)). A stdio server is confined as
  the run's shell is (`mcp/confinement.py`).
- **A malicious skill.** A skill's text grants no permission: the gate decides each step. Lines of a skill learned from
  outside content are withheld when they carry addresses or hidden characters (`core/learned_text.py`).
- **A command a run writes.** By default, the processes of a run the owner started outside `yolo`, and of every run
  nobody started, run in a sandbox that keeps them from Dot's own files (`policy/sandbox.py`). Free mode lifts the file
  rules for the owner's runs ([Freedom](freedom.md#what-still-refuses)).

## What is not a threat, and needs no new prompt

- **The owner's own words.** A message they type starts trusted, and so does a spoken request. The microphone hears
  the room, so a run started by voice still waits for a tap before it sends a message, posts, puts a change live or
  deletes, unless a tap on such a run's card said "always" to that kind in that chat, which no deletion offers, or gave Dot a free hand on the
  site
  ([Freedom](freedom.md#the-exceptions-with-the-code-that-makes-each)).
- **The owner's own ordinary files.** In a run that read no outside content, reading and writing them runs under
  the default mode and preset; deleting one outside the workspace is a question. Secret stores and Dot's own files
  are not ordinary.
- **Reversible work.** Edits in a worktree or the run's workspace, trials in a sandbox or a throwaway home, and the
  file tools' changes, which Undo takes back (`undo/`).
- **A public repository's contents.** Reading or quoting them leaks nothing. What others wrote there is still untrusted
  content.

## When a change touches a boundary

- Hold it in code: the policy, the gate, the sandbox or a route. A prompt's words are not a boundary.
- Add no question and no refusal to `yolo` or free mode without the owner's yes
  ([the freedom contract](freedom.md)).
- Validate outside data into a model before it is used.
- The paths under *Always needs a human* in [REVIEW.md](https://github.com/senoldogann/Dot/blob/main/REVIEW.md) also
  get its security review.
