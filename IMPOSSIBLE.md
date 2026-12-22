# What Dot could not do

Each entry below is a task Dot was asked to do and could not, with the record that shows it failed: a commit, a
roadmap item, a pull request or a line of the docs. A record still on an open pull request's branch is cited by the
pull request, as its commits change when it is rebased onto `main`. Nothing here is a guess; an entry without such a
record does not belong here. `dotx impossible check` runs each entry's check again and says, per entry, whether it is
still impossible, may be possible now, or cannot be checked without the owner
([Maturity](docs/maturity.md#what-dot-could-not-do)).

An entry is a `###` heading, its id, and six lines:

- **Asked:** what was asked.
- **Evidence:** where the failure is on record, cited exactly.
- **Why it failed:** what stopped it.
- **Would make it possible:** what would have to change.
- **Re-run:** `dotx impossible check --id <id>`.
- **Check:** what the command does, one of two forms:
  - `` `mcp-sign-in <address>` ``: Dot's own sign-in client (the MCP library's OAuth client, with the client metadata
    Dot registers with) opens the server as Dot does, with an `initialize` and no token, and follows the sign-in's
    metadata by GET up to the registration, which it does not send. Still impossible: the metadata stops it, or offers
    no registration. May be possible now: the registration would be the next request, or the server let it in.
  - `` `skip <reason>` ``: a check that needs a model, the owner or a sign-in in a browser, which the command does not
    do; it prints the reason.

An entry that a later change makes possible is taken out by that change.

## Entries

### mcp-slack

- **Asked:** connect Slack's own MCP server (`https://mcp.slack.com/mcp`) from Connect apps in one step, signed in
  with Dot's own client.
- **Evidence:** left out in `src/dotagent/mcp/catalogue.py`'s docstring since its check of 2026-10-15, "clients
  registered by hand" (item 279, commit `8aa45dd37`, PR #322); read again on 2026-12-02 and still left out, "no
  registration" (`roadmap/2461.md`, PR #1643).
- **Why it failed:** Slack's authorization server offers no dynamic client registration and takes only a client with
  a secret, so Dot cannot register itself as a client.
- **Would make it possible:** Slack offering dynamic client registration. Until then the owner's own Slack app can be
  given with the address (item 2111).
- **Re-run:** `dotx impossible check --id mcp-slack`
- **Check:** `mcp-sign-in https://mcp.slack.com/mcp`

### mcp-asana

- **Asked:** connect Asana's own MCP server (`https://mcp.asana.com/v2/mcp`) from Connect apps, signed in with Dot's
  own client.
- **Evidence:** left out in `src/dotagent/mcp/catalogue.py`'s docstring since 2026-10-15 (item 279, commit
  `8aa45dd37`) and again on 2026-10-22, "no registration" (item 535, commit `bb379fddd`, PR #530, `roadmap/535.md`);
  still left out on 2026-12-02 (`roadmap/2461.md`, PR #1643).
- **Why it failed:** Asana's authorization server (`https://app.asana.com`) offers no dynamic client registration.
- **Would make it possible:** Asana offering dynamic client registration, or the owner's own Asana app (item 2111).
- **Re-run:** `dotx impossible check --id mcp-asana`
- **Check:** `mcp-sign-in https://mcp.asana.com/v2/mcp`

### mcp-box

- **Asked:** connect Box's own MCP server (`https://mcp.box.com`) from Connect apps, signed in with Dot's own client.
- **Evidence:** left out in `src/dotagent/mcp/catalogue.py`'s docstring since 2026-10-15 (item 279, commit
  `8aa45dd37`) and on 2026-10-22, "no registration" (item 535, commit `bb379fddd`, `roadmap/535.md`); still left out
  on 2026-12-02 (`roadmap/2461.md`, PR #1643). On 2026-12-05, Box's resource and authorization-server metadata
  named the same issuer, `https://api.box.com`; neither dynamic registration nor client ID metadata documents were
  advertised (`roadmap/2656.md`).
- **Why it failed:** Box's issuer matches across its metadata. Its authorization-server metadata advertises neither
  dynamic client registration nor client ID metadata documents, so Dot has no supported way to register its own
  client. The earlier issuer-slash diagnosis was wrong.
- **Would make it possible:** Box offering dynamic client registration or accepting client ID metadata documents, or
  the owner's own Box app (item 2111).
- **Re-run:** `dotx impossible check --id mcp-box`
- **Check:** `mcp-sign-in https://mcp.box.com`

### mcp-hubspot

- **Asked:** connect HubSpot's own remote MCP server (`https://mcp.hubspot.com/`), signed in with Dot's own client.
- **Evidence:** left out in `src/dotagent/mcp/catalogue.py`'s docstring since 2026-10-19, "clients registered by
  hand" (item 413, commit `a89f5aae9`), and on 2026-10-22, "HubSpot's own server ... no registration" (item 535, commit
  `bb379fddd`, `roadmap/535.md`); still left out on 2026-12-02 (`roadmap/2461.md`, PR #1643).
- **Why it failed:** its authorization server offers no dynamic client registration. HubSpot comes in by its local
  server and the owner's token instead.
- **Would make it possible:** HubSpot offering dynamic client registration, or the owner's own HubSpot app (item 2111).
- **Re-run:** `dotx impossible check --id mcp-hubspot`
- **Check:** `mcp-sign-in https://mcp.hubspot.com/`

### mcp-render

- **Asked:** connect Render's MCP server (`https://mcp.render.com/mcp`), signed in with Dot's own client.
- **Evidence:** left out in `src/dotagent/mcp/catalogue.py`'s docstring since 2026-10-19, "clients registered by
  hand" (item 413, commit `a89f5aae9`), and on 2026-10-22, "no registration" (item 535, commit `bb379fddd`,
  `roadmap/535.md`); still left out on 2026-12-02 (`roadmap/2461.md`, PR #1643).
- **Why it failed:** Render's authorization server (`https://api.render.com`) offers no dynamic client registration.
- **Would make it possible:** Render offering dynamic client registration, or the owner's own Render client (item
  2111).
- **Re-run:** `dotx impossible check --id mcp-render`
- **Check:** `mcp-sign-in https://mcp.render.com/mcp`

### mcp-pagerduty

- **Asked:** connect PagerDuty's own MCP server (`https://mcp.pagerduty.com/mcp`), signed in with Dot's own client.
- **Evidence:** left out on 2026-10-22, "PagerDuty's [own server] ... no registration" (item 535, commit `bb379fddd`,
  `src/dotagent/mcp/catalogue.py`'s docstring, `roadmap/535.md`); still left out on 2026-12-02 (`roadmap/2461.md`,
  PR #1643). On 2026-12-05, its authorization-server metadata omitted a registration endpoint and advertised
  `client_id_metadata_document_supported: true`; PagerDuty's guide limits CIMD to listed clients installed by an
  account admin (`roadmap/2656.md`).
- **Why it failed:** PagerDuty advertises client ID metadata documents, but limits them to listed clients installed
  by an account admin; Dot is not listed. Its discovered authorization-server metadata has no dynamic registration
  endpoint, so advertising CIMD alone does not make Dot eligible.
- **Would make it possible:** PagerDuty listing and approving Dot's client metadata document and having the tenant
  admin install it, or using the owner's manually registered client through Dot's existing owner-client path.
- **Re-run:** `dotx impossible check --id mcp-pagerduty`
- **Check:** `mcp-sign-in https://mcp.pagerduty.com/mcp`

### mcp-elevenlabs

- **Asked:** connect ElevenLabs' MCP server (`https://api.elevenlabs.io/v1/mcp`), which the owner's reference agent
  connects, signed in with Dot's own client.
- **Evidence:** "ElevenLabs (it takes client ID metadata documents instead of registration, which Dot does not
  publish)", read on 2026-12-02 (`roadmap/2461.md`, PR #1643). On 2026-12-05, its authorization-server metadata
  omitted a registration endpoint and advertised `client_id_metadata_document_supported: true`; the offline SDK
  experiment reached authorization URL construction with a placeholder metadata URL, but did not test service
  acceptance (`roadmap/2656.md`).
- **Why it failed:** ElevenLabs advertises client ID metadata documents, not a registration endpoint, and Dot
  publishes no client metadata document. The offline experiment only showed that the SDK can construct an
  authorization URL; acceptance of Dot's metadata document, callback and requested scopes remains unverified.
- **Would make it possible:** Dot publishing a stable client ID metadata document and ElevenLabs accepting it with
  the intended callback and scopes, or ElevenLabs offering dynamic client registration.
- **Re-run:** `dotx impossible check --id mcp-elevenlabs`
- **Check:** `mcp-sign-in https://api.elevenlabs.io/v1/mcp`

### mcp-semgrep

- **Asked:** connect Semgrep's MCP server, signed in with Dot's own client. The vendor now documents
  `https://semgrep.dev/api/mcp`; discovery at that endpoint has not been verified (`roadmap/2656.md`).
- **Evidence:** left out on 2026-10-19, "it refused the resource Dot asks for" (item 413, commit `a89f5aae9`), and on
  2026-10-22, "their authorization servers name themselves with a slash their address lacks, which the MCP library
  refuses" (item 535, commit `bb379fddd`, `src/dotagent/mcp/catalogue.py`'s docstring); still left out on 2026-12-02
  (`roadmap/2461.md`, PR #1643). Item 2929 (`roadmap/2929.md`) normalized root trailing slashes on PRM discovery and
  added optional `client_metadata_url` (CIMD) config, lifting the root-slash issuer rejection; live sign-in on
  `https://semgrep.dev/api/mcp` remains unverified.
- **Why it failed:** Historically blocked by the root trailing-slash issuer mismatch on the deprecated endpoint and by
  requiring a client ID metadata document; the root-slash mismatch is now normalized by `DotOAuthClientProvider`, while
  discovery and live sign-in on Semgrep's current endpoint (`https://semgrep.dev/api/mcp`) have not yet been verified.
- **Would make it possible:** Re-run discovery on `https://semgrep.dev/api/mcp` and complete a live sign-in in Settings
  › Connect apps (using a hosted `client_metadata_url` if Semgrep still requires CIMD).
- **Re-run:** `dotx impossible check --id mcp-semgrep`
- **Check:** `mcp-sign-in https://semgrep.dev/api/mcp`

### mcp-replicate

- **Asked:** connect Replicate's MCP server (`https://mcp.replicate.com/mcp`), signed in with Dot's own client.
- **Evidence:** left out on 2026-10-22 for the issuer's slash (item 535, commit `bb379fddd`,
  `src/dotagent/mcp/catalogue.py`'s docstring, `roadmap/535.md`); still left out on 2026-12-02 (`roadmap/2461.md`,
  PR #1643). Item 2929 (`roadmap/2929.md`) normalized root trailing slashes in `DotOAuthClientProvider`, lifting that
  issuer mismatch; live end-to-end sign-in in Settings › Connect apps has not yet been verified.
- **Why it failed:** Previously stopped by the root trailing-slash difference between protected-resource metadata and
  authorization-server metadata; item 2929 normalizes root slashes, and the entry remains until a live sign-in on
  Replicate succeeds.
- **Would make it possible:** Re-running `dotx impossible check --id mcp-replicate` and verifying a live sign-in in
  Settings › Connect apps.
- **Re-run:** `dotx impossible check --id mcp-replicate`
- **Check:** `mcp-sign-in https://mcp.replicate.com/mcp`

### mcp-figma

- **Asked:** connect Figma's own MCP server (`https://mcp.figma.com/mcp`), signed in with Dot's own client.
- **Evidence:** left out on 2026-10-15, "approved clients only" (item 279, commit `8aa45dd37`), and on 2026-10-19,
  "it refused Dot's registration" (item 413, commit `a89f5aae9`, `src/dotagent/mcp/catalogue.py`'s docstring); still
  left out on 2026-12-02, "registration answers 403"
  (`roadmap/2461.md`, PR #1643).
- **Why it failed:** Figma's authorization server offers a registration endpoint but answers Dot's registration with
  403. Framelink's local server reads Figma with the owner's token instead.
- **Would make it possible:** Figma accepting Dot's registration, or approving Dot as a client.
- **Re-run:** `dotx impossible check --id mcp-figma`
- **Check:** `skip the refusal is the registration's own answer, and this command registers no client: try
  Sign in on Figma's address in Settings › Connect apps`

### mcp-gamma

- **Asked:** connect Gamma's MCP server, signed in with Dot's own client.
- **Evidence:** left out on 2026-10-22, "Gamma (it refuses a callback on 127.0.0.1)" (item 535, commit `bb379fddd`,
  `src/dotagent/mcp/catalogue.py`'s docstring); on 2026-12-02, "Gamma (refuses both addresses)", this Mac's and the
  tailnet's (`roadmap/2461.md`, PR #1643).
- **Why it failed:** Gamma's authorization server refuses the address Dot's sign-in sends the browser back to.
- **Would make it possible:** Gamma taking a loopback or tailnet callback address.
- **Re-run:** `dotx impossible check --id mcp-gamma`
- **Check:** `skip the refusal comes at the registration and the sign-in page, which this command does not
  reach: try Sign in on Gamma's address in Settings › Connect apps`

### meet-join

- **Asked:** join the owner's Google Meet call, take notes and answer in it (items 1138 and 1150).
- **Evidence:** "Both real tries to join a Meet call (2026-11-12) failed with 'Dot could not turn the microphone off
  before joining' and none was made since" (`roadmap/1287.md`, commit `4eb901a4b`); `docs/maturity.md` as commit
  `d3a71f35c` (item 1857) had it, "Meetings (Google Meet) | unproven | Both tries, on 2026-11-12, failed before Dot was
  admitted"; the row went with the feature (item 2712).
- **Why it failed:** the microphone toggle was looked for by its exact label, and Meet ends the label with the
  keyboard shortcut. Item 1287 matches the label's start, which is the likely cause; no real call has been joined
  since to prove it.
- **Would make it possible:** a real call of the owner's that Dot joins with item 1287's selectors and is admitted to.
  Dot no longer has the feature (item 2712, the owner's decision of 2026-12-06), so this stays as the record of the
  failure.
- **Re-run:** `dotx impossible check --id meet-join`
- **Check:** `skip needs the owner: a Google Meet call of theirs to admit Dot to, and a model to answer in it`

### iphone-drive

- **Asked:** use the owner's iPhone with the `phone_*` tools: see its screen, tap and type.
- **Evidence:** `docs/maturity.md` as commit `d3a71f35c` (item 1857) had it, "The owner's iPhone (`phone_*` tools) |
  unproven | Only `phone_status` answered (2026-11-24); notices since say WebDriverAgent cannot be reached | No tap,
  type or screen of the phone on record"; the row went with the tools (item 3864).
- **Why it failed:** WebDriverAgent, which the tools drove the phone through, could not be reached on the owner's
  iPhone.
- **Would make it possible:** another way to see and drive the phone's screen. Dot no longer has the tools (items 3861
  and 3862, the owner's decision of 2026-12-17), so this stays as the record of the failure.
- **Re-run:** `dotx impossible check --id iphone-drive`
- **Check:** `skip needs a way to see and drive the phone's screen, which Dot no longer has`
