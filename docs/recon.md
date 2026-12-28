# Recon: what a site says about itself

**Experimental (Deneysel).** See [Maturity](maturity.md).

The `recon` tool (item 776) is where a security engineer starts, without a browser and without touching the site: it
reads the addresses a name has, the TLS certificate it gives, the HTTP answer and its headers, and the technology its
headers and its page name. From those it writes the findings a site's owner should fix. With `depth = "ports"` it also
asks which of the common ports answer, and reads the banner a service gives before anything is sent to it.

It only reads. It sends no payload, guesses no password, signs in nowhere and tries no exploit: a finding names what is
wrong, and what to do about it is the run's work or yours. It also does not keep a vulnerability database: a service that
names its version is a finding, and whether that version has a known bug is a question for the vendor's advisories.

## The two depths

**`passive`** (the default) reads what a browser's visit reads, on any public site:

- the A and AAAA addresses of the name;
- the certificate on port 443, or on the target's own port when it names one: for whom it was issued, by whom, until
  when, which names it covers, and whether it verifies on this Mac;
- one GET, following redirects, with the status, the media type, the title and the headers;
- the stack the headers and the page name (`Server`, `X-Powered-By`, a generator meta tag, the paths of a known CMS or
  framework, Cloudflare, Vercel, AWS, Shopify);
- findings: a missing `Content-Security-Policy`, `Strict-Transport-Security`, `X-Content-Type-Options` (or one that is
  not `nosniff`), `X-Frame-Options` or a `frame-ancestors` policy, `Referrer-Policy` and `Permissions-Policy`; a
  `Server` or `X-Powered-By` header that names a version; `Access-Control-Allow-Origin: *`; a certificate that expires
  within 30 days, has expired, does not verify or does not name the host.

**`ports`** adds a TCP connect to the 34 usual public services (ftp, ssh, smtp, http, https, smb, imap, mysql,
postgresql, redis, mongodb, rdp, vnc, elasticsearch and the rest) and reads the banner of the ones that greet first.
It runs **only on a host you own or a scope allows**: scanning a host is not reading a page, and the one who runs it
must be the one who may.

```toml
[recon]
# Your own sites; a name covers its subdomains. An empty list allows no scan anywhere.
owned_hosts = ["example.com", "senoldogan.dev"]
```

## A bug bounty program's scope: one command

A target that is someone else's is tested under a scope: the published list of a program or an engagement you are in.
`dotx scope` keeps those, writes them, and answers who covers a host — you never edit a toml block for it (item 1888).

```
dotx scope add --program "Bugcrowd · Klaviyo" \
    --url https://bugcrowd.com/engagements/klaviyo-og \
    --hosts a.klaviyo.com,klaviyo.com,myklpages.com \
    --note "no scanners; 5 req/s; other subdomains out of scope"

dotx scope check https://api.klaviyo.com/v1/lists     # -> may be tested under Bugcrowd · Klaviyo
dotx scope list                                        # every scope, its hosts and its rules
dotx scope remove "Bugcrowd · Klaviyo"
```

The scopes live in `scopes.toml` in Dot's home, which `dotx scope` writes and every call reads by its stamp: a scope
added in one run holds for the next one without a restart. A file that cannot be read (not TOML, a host with a
wildcard) is named with what is wrong: the port scan and `security_scan` wait for it, the passive audit goes on and its
report says the scope is unknown.

A run registers the program itself with the `scope` tool's `add` action (item 2215), in every mode and under the sandbox
too: the tool writes the store from Dot's own process, not through a shell line, so the sandbox closing Dot's home to a
run's commands does not matter. The run reads the program's published scope page with `web_fetch`, then calls

```
scope(action="add", program="Bugcrowd · Klaviyo", source_url="https://bugcrowd.com/engagements/klaviyo-og",
      hosts=["a.klaviyo.com", "*.myklpages.com"], note="no scanners; 5 req/s; other subdomains out of scope")
scope(action="list")                                                    # what is registered
```

and goes on. The chat says where it was added that a scope was, with the program, its hosts and **Remove**, which takes
those hosts back out of the program's scope (a scope left with no host goes with them), on the Mac and on the phone.
A scope a run wrote keeps that run's id (`source_run`): a later run's `list`, and a later run's `add` that joins it,
give its program, page and rules fenced as outside words and marks the run as having read outside content, as a page
would, since a run may have copied them from a page it read. Each change to the store holds a lock on it, so two runs
adding at once, or an add during Remove, both land.

Whether runs may do this is your switch: **Settings › Access › How Dot asks › Tasks register bug bounty scopes** on the phone (`[recon]
runs_add_scopes`, on by default; item 2219). Off, `scope`'s `add` action is refused, and a run gives you one command to
type in your own terminal, Dot's own Python by its full path (`<python> -P -m dotagent scope add --program … --hosts …`,
item 2666), so it works where `dotx` is not on your shell's `PATH`; the run does not execute it itself. It takes effect
at once, a run already going included, with no restart, and a paired phone switches it both ways: it is your own switch,
and neither way gives a run more than you allowed.

What the tool holds to, in every mode:

- **Each host is written where it may come from.** A host is added only when it is written, as a whole name or as
  `*.name`, in your own words in the run (its goal and your messages since) or on the page `source_url` names, as the
  run's `web_fetch` read it in this run (a page read only with `browser_open` does not count: the tool says to read it
  with `web_fetch`). Your own words also name a host by the label it goes by before its public suffix (`nettiauto` for
  `nettiauto.com`, `acme` for `acme.co.uk`), and one label opens one site: a second suffix of the same name
  (`nettiauto.de` beside `nettiauto.com`) needs the words to write the host whole, and the result names the spelling
  that opened each host. A page must write the whole name, for a page that only mentions the brand may be a competitor's
  or say the site is out of scope. A name that is only part of a longer one writes nothing: `api.example.com` and
  `example.com.evil.net` do not write `example.com`, and `notacme` does not write `acme.com`.
- **Only a page that may speak for the host.** That page must be on a bug bounty platform, `[recon] scope_platforms`
  (by default HackerOne, Bugcrowd, Intigriti, YesWeHack, Immunefi, HackenProof, Huntr and Federacy; add the one you
  work on), or served from the host itself or a name above it (`company.com/security` for `api.company.com`; never a
  sibling or a parent, so a tenant of shared hosting such as `x.github.io` speaks for itself alone). Any other page —
  the output of a target — puts nothing in a scope.
- **No wildcard broader than the page.** `*.example.com` is kept as `example.com`, which covers its subdomains (and
  the name itself: the store has no way to write subdomains alone); `example.com` is grounded only by `example.com` or
  `*.example.com` on the page, never by `*.com`.
- **Never:** an address that is not public (private, loopback, link-local, shared, reserved), a name only a local
  network knows (`localhost`, `.local`, `.internal`, `.lan`, `.home.arpa`, `.test` and the like), a bare top-level
  name or a country's registry suffix (`com`, `co.uk`; no Public Suffix List is read, so a hosting domain such as
  `github.io` is refused only by the page rule above), and this Mac's own names. A name is not resolved when it is added; where it points is checked when
  the scan runs, and a private address is refused there unless `[web] allow_private_hosts` is on.
- **Nothing half written.** One host that fails any of these and nothing is written; the result says which and why.

A program already held keeps its hosts, its page and its rules (yours, or the first run's): the new hosts join it, and
a later run's page and rules fill only what is empty, so no run quietly loosens the rules every report quotes;
`source_run` in the store names the run that last added a host. The call shapes later runs,
as a schedule or a memory note does (`persistence`), so a run that has read outside content asks you once before it
adds, in every mode but yolo and free mode, which ask nothing ([Freedom](freedom.md)). A page that a platform shows but
a researcher wrote (a disclosed report) is still that platform's page, and a host the page lists as out of scope is
still written on it: the tool cannot tell either, which is why `dotx scope
list` and the chat's line show what was added, and Remove takes it back.

A host in a scope is treated as an owned host: the port scan and `security_scan` run on it, and every report ends with
`Scope: <program> — <rules>`. A scope stands for your word that you are in the program and that its rules allow the
test: you write it, or a run you asked to test that program writes it from the program's own scope page (`scope`, action
`add`), and `dotx scope list` shows what each holds, so remove one you did not mean. The `note` is where its rate limit,
its exclusions and what it bans belong. When a model declines the work, those rules are quoted to it as recorded, never
as Dot's own words ([Models](models.md), item 1889). A scope may also be written in the config file as
`[[recon.scopes]]`; the store is the place `dotx scope` keeps, and both are read.

A port whose service should stay behind the firewall (a database, SMB, RDP, VNC, Redis, memcached, Elasticsearch) is a
finding of its own; so is a banner that names a version. An entry is a bare host name: a wildcard, a port or a scheme
is refused, and a name covers its subdomains.

## How a run calls it

```
recon(target="example.com")                  # the public face
recon(target="https://example.com/shop")     # the same, with the path read
recon(target="example.com", depth="ports")   # the ports too, only when example.com is in owned_hosts or a scope
```

The report is written for a person: the addresses, the HTTP answer, the certificate, the technology, then the findings
numbered, and the ports when they were asked for. It is marked untrusted, because the headers and the banners are words
a stranger wrote: a run that goes on to act on them treats them as it treats any page it read.

## What leaves this Mac

The requests the audit makes: the DNS lookups, one HTTP GET (and at most one more when the first scheme does not
answer), one TLS handshake, and on `depth = "ports"` a connect to each of the 34 ports, which sends nothing but the
TCP handshake. The page's body is not sent to a model by this tool; the run sees the report only, as it sees any other
tool result. The web client's rules stand: public addresses only unless `[web] allow_private_hosts` is true, and the
hosts of `[browser] blocked_hosts` are not reached. The TLS handshake goes to the address that check read, with the
name kept as the TLS server name, so a second lookup cannot move it (DNS rebinding). The port scan connects to the
same checked addresses, so a name that resolves to the local network is refused there too unless the owner allows
private hosts.

## Limits

- No authentication: a site that answers only a signed-in visitor is audited as a visitor sees it.
- No CVE lookup and no exploit; a version is a hint for the owner, not a verdict.
- No payloads: the forms of a host in `owned_hosts` or a scope are tried by `security_scan`, a separate tool ([Security
  scan](security.md)). This audit stays what a browser's visit reads.
- The port list is fixed and short on purpose. A scan of every port is long, noisy and rarely what the owner asked
  for; `nmap` run by hand in a terminal is the tool for that, on a host you may test.
- A passive audit of any public site is allowed because it is what a browser does; it is still a request the site's
  owner sees in their logs.
