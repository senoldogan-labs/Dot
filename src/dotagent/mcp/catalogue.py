"""The services whose own MCP servers Settings › Connect apps adds in one step (items 279, 316 and 408): each reached at
its address over streamable HTTP, or started on this Mac by a command (``npx``, ``uvx``) and talked to over standard
input and output. Those that sign in do so in the owner's browser, as MCP's authorization asks: OAuth with PKCE, Dot
registering itself with the service's authorization server as a client without a secret. Those that take a key ask
the owner for it on the page (``secrets``): Dot keeps each in its ``.env`` under ``MCP_<service>_<name>`` and the
server's headers or environment refer to it as ``${...}``, so the value never sits in a record.

Checked on 2026-10-15 in each authorization server's own metadata: every service here that signs in offers dynamic
client registration and a client without a secret (``none``); monday.com says so in its docs (2026-10-19), and
Supabase's docs did, but its authorization server registers a client with a secret, names no way of sending it and
refuses a token asked for without it (read on 2026-10-29, item 816), which Dot sends
(:func:`dotagent.mcp.signin.usable_client`). The services item 413 added were checked on 2026-10-19 by Dot's own
client: it registered with each and each opened its sign-in page to it. The addresses, the keys they take and the
commands are as the services' own docs and package registries read on 2026-10-19. Left out, as Dot cannot connect to
them: Asana, Slack, Google, Box, Render, HubSpot and Square (clients registered by hand; since item 2111 one of the
owner's can be given with the address, and Google's servers are listed below with one), Vercel and Canva (approved
clients only: Canva refused Dot's), Figma's own server (it refused Dot's registration; Framelink's server reads Figma
with your token instead) and Semgrep's (it refused the resource Dot asks for). Any of them can still be added by its
address.

The services item 505 added were checked on 2026-10-21 by GET alone, as Dot's client reads them: each server's protected
resource metadata and its authorization server's metadata offer dynamic client registration, a client without a secret
(``none``) and PKCE with S256; Parallel's Search server is open to all, as its docs say. Left out then: Ahrefs (its
metadata names no client without a secret), Make and Pipedrive (a client with a secret only), Datadog (its address is
under ``/api/unstable/`` and is one region's), Zoom (clients registered by hand), Dropbox (registration for a few named
clients only) and Plaid (a token of client credentials, no sign-in), the last three as their docs say.

The services item 535 added were each tried on 2026-10-22 as Dot reaches them. One that signs in went through Dot's own
sign-in as far as the authorization page: the MCP library's OAuth client, with the metadata Dot registers with and its
callback on 127.0.0.1, found the authorization server, registered Dot as a client and was shown the service's sign-in or
consent page (Buildkite's, WordPress.com's and beehiiv's behind a check of the browser that a browser passes). Vercel
and Dropbox, left out before, now let Dot register and show their pages. One open to all, and every one started
on this Mac, was started by ``dotx mcp list`` in a throwaway home and listed its tools, a key it takes given a
placeholder (Kubernetes with a placeholder kubeconfig). Left out then: Canva (its page says "Unsupported client"),
Semgrep, Replicate and Otter (their authorization servers name themselves with a slash their address lacks, which the
MCP library refuses), Gamma (it refuses a callback on 127.0.0.1), Railway (registration turned off), PlanetScale, Make
and Coda (a client with a secret only), Asana, Box, HubSpot's own server, PagerDuty's, Smartsheet, Zendesk, Xero,
Render and DocuSign (no registration), QuickBooks (it refuses a client that is not a browser), Datadog (as above),
Storyblok's open server (it lists no tools), Bright Data's (a tool's schema nested deeper than Dot read until item
671, which cuts such a part; not tried again since), Postgres MCP Pro (it fails to start with the current MCP
library), the open servers of Gorgias and Retell (by their tools, Gorgias's is its own team's, and Retell's calls
take a key it names no way to pass), and the deprecated packages of Railway, Dynatrace, CircleCI, Readwise,
Browserbase and Semgrep. HubSpot and PagerDuty come in by their own local servers and
your token instead. Redis, ClickHouse, Neo4j and Qdrant start, but each takes its address and user besides its
password, and a service asks the page for secrets alone, which Dot keeps in its .env and so masks wherever their
words appear (``localhost`` among them): they wait for settings of the catalogue that are not secrets, and can be
added by hand under ``[[mcp]]`` until then. Square lets Dot register now too, but its tools take payments, and no flag
marks a payment made through an MCP tool yet: it waits for that flag, so that a call of it stops as the money rule
says whatever the server declares.

Each package started on this Mac by ``npx`` or ``uvx`` is written with one exact version (item 695), the newest on its
registry on 2026-10-26: ``npx`` and ``uvx`` otherwise run whatever is newest at each start, with the owner's rights.
``scripts/catalogue_versions.py`` lists each pin beside the newest version, and a test keeps every package pinned.

Google's Workspace servers (Gmail, Drive, Calendar; item 2112) register no client: each signs in with an OAuth client
the owner makes in their own Google Cloud project (``owner_client``), whose id and secret the page asks for as it asks
for a key. Their addresses, scopes and console steps are as Google's guide reads on 2026-11-28
(developers.google.com/workspace/guides/configure-mcp-servers); each server's protected resource metadata names
``https://accounts.google.com/`` and the scopes each tool takes (read by GET on 2026-11-28), and the scopes below are
the fewest that let every tool of the server work, but Gmail's filters (``gmail.settings.basic``): Gmail's
``gmail.modify`` alone, which every other tool of it takes (it reads, writes drafts, sends, labels and trashes).

GitHub's server is reached in lockdown (item 2113: ``X-MCP-Lockdown``, as github/github-mcp-server's
docs/remote-server.md names it): on a public repository it hides what people without push access wrote, the issues and
comments a stranger could plant words in. GitHub calls it a best-effort filter; Dot still fences what a tool returns.

The services item 2461 added (Canva, Higgsfield, Datadog's US1 site, Plaid's dashboard, Railway, Otter.ai, Ahrefs) were
each tried on 2026-12-02 by Dot's own client: it read their metadata by GET, registered with each and was shown its
sign-in page, from this Mac's address and from the tailnet address a phone reaches Dot at (item 2459), Canva from this
Mac's alone. Every service here that signs in with Dot's client was tried the same way that day from the tailnet
address: those whose authorization server refuses it are ``mac_callback_only`` (Canva, Semrush, New Relic, Vercel,
Stytch, Dropbox and Shortcut). Heroku's sent the browser straight back with an error and Clerk's failed before its page,
from either address. Left out on 2026-12-02: Gamma (it refuses both addresses), Semgrep and Replicate (the slash, as
above), Figma's own server (its registration answers 403), ElevenLabs (no registration: it takes client id metadata
documents, which Dot does not publish), Slack, Asana, Box, HubSpot's own server, Zoom, Render, PagerDuty's and
Microsoft's (no registration), Square (as above), Firecrawl's hosted sign-in (no metadata at its address) and
TubeAlfred (its server answered with an error). Item 2929 later normalized root trailing slashes on PRM discovery in
``DotOAuthClientProvider`` and added optional ``client_metadata_url`` (CIMD) support on ``[[mcp]]`` servers; Semgrep
and Replicate still await live verification in Settings › Connect apps before joining the catalogue."""

import re
import sys
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator

from dotagent.config import McpOwnerClient, McpServerConfig
from dotagent.core.types import FrozenModel

type ServiceKind = Literal["remote", "local"]


class ServiceSecret(FrozenModel):
    """A secret a service's server takes from the owner: the ``name`` its server knows it by (the ``${name}`` of
    ``headers`` or ``env``), what to call it on the page, and where the owner gets one (None for a value the owner
    knows, such as the address of their own site)."""

    name: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$")
    label: str
    help: str | None


class McpService(FrozenModel):
    """A service of the catalogue: its id is the name of its server in Dot. A remote service has a ``url`` (and
    ``headers``, which may refer to its ``secrets``); a local one a ``command`` with ``args`` and ``env`` that may
    refer to them. ``signs_in``: Dot signs in to it in the owner's browser; with ``owner_client``, with an OAuth client
    the owner registers with the service (its id and secret are among ``secrets``). The credential dialog shows
    ``setup`` when supplied. ``allow`` selects the initial set of tools available to Dot. ``mac_callback_only``: its
    authorization server sends the browser back to this Mac's own address alone (``http://127.0.0.1``), and refuses the
    address a phone reaches Dot at, so a sign-in for it starts on the Mac (item 2459)."""

    id: str
    name: str
    does: str
    url: str | None = None
    command: str | None = None
    args: tuple[str, ...] = ()
    env: dict[str, str] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    secrets: tuple[ServiceSecret, ...] = ()
    signs_in: bool = False
    owner_client: McpOwnerClient | None = None
    setup: str | None = None
    allow: tuple[str, ...] = ()
    mac_callback_only: bool = False
    # A service that can move the owner's money (payments, banking, cards): a paired phone may not add it, as a phone
    # stolen unlocked could connect Dot to the owner's accounts through its browser's signed-in sessions; it is added on
    # the Mac (the security review of item 2459). Payments still wait for the owner's yes either way (item 2140).
    moves_money: bool = False

    @property
    def kind(self) -> ServiceKind:
        return "remote" if self.url is not None else "local"

    @model_validator(mode="after")
    def _one_way_and_its_secrets(self) -> Self:
        if (self.url is None) == (self.command is None):
            raise ValueError("a service is reached at a url or started by a command, one of the two")
        if self.signs_in and self.url is None:
            raise ValueError("only a service at a url signs in")
        if self.mac_callback_only and not self.signs_in:
            raise ValueError("only a service that signs in has an address its sign-in comes back to")
        if self.owner_client is not None and not self.signs_in:
            raise ValueError("a service with a client of the owner's signs in")
        if self.owner_client is not None and self.setup is None:
            raise ValueError("a service that takes a client of the owner's says how to make one (setup)")
        if self.setup is not None and not self.secrets:
            raise ValueError("setup instructions appear in the service's credential dialog")
        names: set[str] = {secret.name for secret in self.secrets}
        used: set[str] = set()
        client: tuple[str, ...] = ()
        if self.owner_client is not None:
            client = tuple(ref for ref in (self.owner_client.client_id, self.owner_client.client_secret) if ref)
        for value in (*self.headers.values(), *self.env.values(), *client):
            used.update(re.findall(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", value))
        if used != names:
            differ: str = ", ".join(sorted(names ^ used))
            raise ValueError(f"the secrets a service names and the ones its headers and env refer to differ: {differ}")
        return self


def phone_may_add(service: McpService) -> bool:
    """Whether a paired phone may add ``service`` (item 2459): one reached at its address, that signs in in the owner's
    browser with the client Dot registers itself, and takes no key and no client of the owner's. Its server runs no
    command on this Mac and nothing the phone sends is kept but the service's name; the sign-in's code is traded for
    tokens by the daemon, which keeps them. A service whose sign-in comes back to this Mac alone, one that moves money,
    a key, a client of the owner's, a command and an address of the owner's own are added on the Mac (item 678)."""
    return (
        service.url is not None
        and service.signs_in
        and not service.secrets
        and service.owner_client is None
        and not service.mac_callback_only
        and not service.moves_money
    )


type Registry = Literal["npm", "pypi"]

# A version written out whole: numbers with dots, then a pre-release or build part if the release has one (``1.4.2``,
# ``2026.10.24``, ``4.0.0-beta.3``, ``0.0.1a8``). ``latest``, a range (``1.2.x``, ``^1.2.0``) and an empty version are
# not: npm's pre-release and build parts follow a dash and a plus, PyPI's are ``a``, ``b``, ``rc``, ``.post`` and
# ``.dev`` with their numbers.
_EXACT_VERSION: re.Pattern[str] = re.compile(
    r"^\d+(?:\.\d+)+(?:(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?|(?:(?:a|b|rc)\d+)?(?:\.post\d+)?(?:\.dev\d+)?)$"
)
# A version or a tag written after a package's name, which ``unversioned`` drops: not another source of the package
# (``npm:other``, ``github:fork``, an address), which is another package under the name.
_VERSION_OR_TAG: re.Pattern[str] = re.compile(r"^[0-9A-Za-z.+-]*$")


# An npm package's word: the name (a scope's ``@`` begins it), then ``@`` and the version or tag if there is one.
_NPM_WORD: re.Pattern[str] = re.compile(r"^(@?[^@]+)(?:@(.*))?$")
# The name at the start of a package's word, before the first ``@`` after it or ``=`` (a scope's ``@`` is part of it).
_NAME: re.Pattern[str] = re.compile(r"^@?[^@=]+")


class StartedPackage(FrozenModel):
    """The package a service started on this Mac runs, as its ``args`` write it: the ``registry`` it comes from (npm
    for ``npx``, PyPI for ``uvx``), its ``name`` and the ``version`` written after it (``None`` when none is)."""

    registry: Registry
    name: str
    version: str | None

    @property
    def pinned(self) -> bool:
        """Whether the version is one exact release, and so the same on every start."""
        return self.version is not None and _EXACT_VERSION.match(self.version) is not None


# Firecrawl Local's program, and the variable that names the npm package its ``mcp`` runs with ``npx`` (item 1244).
FIRECRAWL_LOCAL: str = "firecrawl-local"
FIRECRAWL_MCP_PACKAGE: str = "FIRECRAWL_MCP_PACKAGE"


def package_of(service: McpService) -> StartedPackage | None:
    """The package ``service`` starts with ``npx`` or ``uvx``: npx's first word that is not an option
    (``name@version``), uvx's word after ``--from`` or else its first word (``name==version``). ``None`` for a service
    at an address and for a program of this Mac (``xcrun``). Firecrawl Local runs its npm package with ``npx`` itself,
    the one ``FIRECRAWL_MCP_PACKAGE`` names (``name@version``)."""
    if service.command == FIRECRAWL_LOCAL:
        word_set: str | None = service.env.get(FIRECRAWL_MCP_PACKAGE)
        if word_set is None:
            return None
        named: re.Match[str] | None = _NPM_WORD.match(word_set)
        assert named is not None, (service.id, service.env)
        return StartedPackage(registry="npm", name=named.group(1), version=named.group(2))
    if service.command not in ("npx", "uvx"):
        return None
    args: list[str] = list(service.args)
    if service.command == "uvx" and "--from" in args:
        word: str = args[args.index("--from") + 1]
    else:
        word = next(arg for arg in args if not arg.startswith("-"))
    if service.command == "npx":
        matched: re.Match[str] | None = _NPM_WORD.match(word)
        assert matched is not None, (service.id, word)
        return StartedPackage(registry="npm", name=matched.group(1), version=matched.group(2))
    name, equals, version = word.partition("==")
    return StartedPackage(registry="pypi", name=name.partition("@")[0], version=version if equals else None)


def unversioned(word: str) -> str:
    """``word`` without the version or the tag written after a package's name (``name@1.2``, ``name@latest``,
    ``name==1.2``), as a configured server's arguments and the catalogue's compare: a server added when the catalogue
    wrote ``@latest`` or no version is still the service's after the catalogue pins one. A word whose part after the
    name is another source (``name@npm:other``, ``name@github:fork``) is kept whole: it is another package."""
    matched: re.Match[str] | None = _NAME.match(word)
    if matched is None:
        return word
    after: str = word[matched.end() :].removeprefix("==").removeprefix("@")
    return matched.group(0) if _VERSION_OR_TAG.match(after) else word


# Google's guide to its Workspace MCP servers, which says how to make the OAuth client and turn the servers on.
GOOGLE_MCP_GUIDE: str = "https://developers.google.com/workspace/guides/configure-mcp-servers"
_GOOGLE_CLIENT_SECRETS: tuple[ServiceSecret, ...] = (
    ServiceSecret(name="CLIENT_ID", label="OAuth client ID", help=GOOGLE_MCP_GUIDE),
    ServiceSecret(name="CLIENT_SECRET", label="OAuth client secret", help=GOOGLE_MCP_GUIDE),
)


def _google_client(scopes: tuple[str, ...]) -> McpOwnerClient:
    """The owner's client for a Google Workspace server: ``scopes``, a refresh token at every yes (``access_type`` and
    ``prompt``, as Google's guide asks of a web client), and Google's authorization server alone."""
    return McpOwnerClient(
        client_id="${CLIENT_ID}",
        client_secret="${CLIENT_SECRET}",
        scopes=list(scopes),
        authorize_params={"access_type": "offline", "prompt": "consent"},
        issuer="https://accounts.google.com",
    )


def _google_setup(apis: str) -> str:
    """How to make the OAuth client a Google Workspace server signs in with, as Google's guide says (2026-11-28)."""
    return (
        f"In the Google Cloud console, in a project of yours, turn on the {apis}. Under Google Auth Platform, set up "
        "the consent screen (as an External app in Testing, add your own address as a test user). Then under Clients, "
        "create a client of type Web application, add the redirect address Dot shows as an authorized redirect URI, "
        "tick Use this client for an AI-powered agent, and copy its client ID and secret here. In Testing, Google "
        "ends a sign-in after 7 days, and Dot asks you to sign in again."
    )


_ADS_GUIDE = "https://developers.google.com/google-ads/api/docs/developer-toolkit/mcp-server"
_ANALYTICS_GUIDE = "https://developers.google.com/analytics/devguides/MCP"
_SEARCH_CONSOLE_GUIDE = "https://developers.google.com/webmaster-tools/v1/how-tos/authorizing"
_ADS_READ_ONLY = Path(__file__).with_name("google_ads_read_only.yaml")
_ADS_TOOLS_CONFIG = "GOOGLE_ADS_MCP_TOOLS_CONFIG"
# How the Search Console adapter of Dot's own package is started, on the Python Dot runs on.
SEARCH_CONSOLE_ARGS: tuple[str, ...] = ("-I", "-m", "dotagent.mcp.search_console")


def on_this_install(config: McpServerConfig) -> McpServerConfig:
    """``config`` with the paths of Dot's own install it names taken from this install (item 2147): the Search Console
    adapter started on the Python Dot runs on now, and Google Ads' read-only tools file where this install keeps it.
    A connector is saved with the paths of the install that added it, and an update or a rebuilt environment moves
    them, so they are read again each time the server is started or matched to its service."""
    command: str | None = config.command
    if tuple(config.args) == SEARCH_CONSOLE_ARGS:
        command = sys.executable
    env: dict[str, str] = dict(config.env)
    if _ADS_TOOLS_CONFIG in env and Path(env[_ADS_TOOLS_CONFIG]).name == _ADS_READ_ONLY.name:
        env[_ADS_TOOLS_CONFIG] = str(_ADS_READ_ONLY)
    owner: McpOwnerClient | None = _service_sign_in(config)
    if command == config.command and env == config.env and owner == config.owner_client:
        return config
    return config.model_copy(update={"command": command, "env": env, "owner_client": owner})


def _service_sign_in(config: McpServerConfig) -> McpOwnerClient | None:
    """The owner's client of ``config`` asking what its service's own asks (item 2587): a server at the address of a
    service of the catalogue, saved with the owner's client but none of the service's authorization parameters or
    authorization server (added by its address, or saved before the service had them), takes them from the service.
    Google gives a refresh token only to a sign-in that asks for one (``access_type`` and ``prompt``): without them the
    owner's Drive and Calendar signed in, ran an hour and asked to sign in again from then on, while Gmail, added from
    the catalogue, kept going. The owner's client id, secret and scopes are kept as saved."""
    owner: McpOwnerClient | None = config.owner_client
    if owner is None or owner.authorize_params or owner.issuer is not None:
        return owner
    service: McpService | None = next(
        (one for one in MCP_SERVICES if one.url is not None and one.url == config.url and one.owner_client is not None),
        None,
    )
    if service is None or service.owner_client is None:
        return owner
    return owner.model_copy(
        update={"authorize_params": dict(service.owner_client.authorize_params), "issuer": service.owner_client.issuer}
    )


def _adc_file(guide: str) -> tuple[ServiceSecret, ...]:
    return (ServiceSecret(name="ADC_FILE", label="Local ADC file path", help=guide),)


def _adc_setup(apis: str, scope: str, extra: str) -> str:
    """Create dedicated ADC with an OAuth client from the owner's project."""
    return (
        f"In your Google Cloud project, enable {apis}. Set up the OAuth consent screen and add your Google account "
        "as a test user if the app is in Testing. Create a Desktop OAuth client and download its client JSON. "
        "On the Mac with Google Cloud CLI installed, use a separate CLOUDSDK_CONFIG folder "
        "for this connector and run: "
        f"gcloud auth application-default login --client-id-file=CLIENT_JSON --scopes=https://www.googleapis.com/auth/{scope}\n"
        "Enter the absolute path of the ADC file that gcloud prints. Keep the file private on this Mac. " + extra
    )


MCP_SERVICES: tuple[McpService, ...] = (
    McpService(
        id="google-ads",
        name="Google Ads",
        does="Read advertising cost and conversions from your Google Ads accounts.",
        command="uvx",
        args=("--from", "google-ads-mcp==0.0.6", "google-ads-mcp"),
        env={
            "GOOGLE_APPLICATION_CREDENTIALS": "${ADC_FILE}",
            _ADS_TOOLS_CONFIG: str(_ADS_READ_ONLY),
        },
        secrets=_adc_file(_ADS_GUIDE),
        setup=_adc_setup(
            "the Google Ads API",
            "adwords",
            "Use a read-only Ads user. For production accounts, give the Cloud project Explorer API access or "
            "higher. Dot enables reporting tools only.",
        ),
        allow=("list_accessible_customers", "search", "get_resource_metadata"),
    ),
    McpService(
        id="google-analytics",
        name="Google Analytics 4",
        does="Read GA4 traffic, key events and the Google Ads accounts tied to a property.",
        command="uvx",
        args=("--from", "analytics-mcp==1.1.0", "analytics-mcp"),
        env={"GOOGLE_APPLICATION_CREDENTIALS": "${ADC_FILE}", "ANALYTICS_MCP_ALLOW_WRITE": "false"},
        secrets=_adc_file(_ANALYTICS_GUIDE),
        setup=_adc_setup(
            "the Google Analytics Admin API and Data API",
            "analytics.readonly",
            "Give the signed-in Google account Viewer access to the GA4 property.",
        ),
        allow=(
            "get_account_summaries",
            "get_property_details",
            "list_google_ads_links",
            "list_key_events",
            "run_report",
        ),
    ),
    McpService(
        id="google-search-console",
        name="Google Search Console",
        does="Read Google Search clicks, impressions, top queries and top pages.",
        command=sys.executable,
        args=SEARCH_CONSOLE_ARGS,
        env={"GOOGLE_APPLICATION_CREDENTIALS": "${ADC_FILE}", "CLOUDSDK_CORE_DISABLE_FILE_LOGGING": "true"},
        secrets=_adc_file(_SEARCH_CONSOLE_GUIDE),
        setup=_adc_setup(
            "the Search Console API",
            "webmasters.readonly",
            "Give the signed-in Google account read access to the Search Console property.",
        ),
    ),
    McpService(
        id="notion",
        name="Notion",
        does="Search, read and write your Notion pages and databases.",
        url="https://mcp.notion.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="linear",
        name="Linear",
        does="Find, create and update issues, projects and comments in Linear.",
        url="https://mcp.linear.app/mcp",
        signs_in=True,
    ),
    McpService(
        id="sentry",
        name="Sentry",
        does="Look into errors, issues and releases in Sentry.",
        url="https://mcp.sentry.dev/mcp",
        signs_in=True,
    ),
    McpService(
        id="cloudflare",
        name="Cloudflare",
        does="Work with your Cloudflare account: Workers, DNS, logs and the rest of what it offers.",
        url="https://mcp.cloudflare.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="stripe",
        name="Stripe",
        does="Look up and manage customers, payments, invoices and products in Stripe.",
        url="https://mcp.stripe.com",
        signs_in=True,
        moves_money=True,
    ),
    McpService(
        id="todoist",
        name="Todoist",
        does="Read and manage your tasks and projects in Todoist.",
        url="https://ai.todoist.net/mcp",
        signs_in=True,
    ),
    McpService(
        id="deepwiki",
        name="DeepWiki",
        does="Answer questions about public GitHub repositories from their wikis.",
        url="https://mcp.deepwiki.com/mcp",
        signs_in=False,
    ),
    McpService(
        id="microsoft-learn",
        name="Microsoft Learn",
        does="Search Microsoft's documentation and code samples.",
        url="https://learn.microsoft.com/api/mcp",
        signs_in=False,
    ),
    McpService(
        id="github",
        name="GitHub",
        does="Read and work on your repositories, issues, pull requests and actions.",
        url="https://api.githubcopilot.com/mcp/",
        headers={"Authorization": "Bearer ${GITHUB_PAT}", "X-MCP-Lockdown": "true"},
        secrets=(
            ServiceSecret(
                name="GITHUB_PAT",
                label="Personal access key",
                help="https://github.com/settings/personal-access-tokens",
            ),
        ),
    ),
    McpService(
        id="gmail",
        name="Gmail",
        does="Search and read your mail, write drafts, send, label and file messages in Gmail.",
        url="https://gmailmcp.googleapis.com/mcp/v1",
        signs_in=True,
        secrets=_GOOGLE_CLIENT_SECRETS,
        owner_client=_google_client(("https://www.googleapis.com/auth/gmail.modify",)),
        setup=_google_setup("Gmail API and Gmail MCP API"),
    ),
    McpService(
        id="google-drive",
        name="Google Drive",
        does="Search and read your Drive files, and create and change the files Dot made or you opened with it.",
        url="https://drivemcp.googleapis.com/mcp/v1",
        signs_in=True,
        secrets=_GOOGLE_CLIENT_SECRETS,
        owner_client=_google_client(
            ("https://www.googleapis.com/auth/drive.readonly", "https://www.googleapis.com/auth/drive.file")
        ),
        setup=_google_setup("Google Drive API and Drive MCP API"),
    ),
    McpService(
        id="google-calendar",
        name="Google Calendar",
        does="Read your calendars and events, suggest times, and create, change and answer events.",
        url="https://calendarmcp.googleapis.com/mcp/v1",
        signs_in=True,
        secrets=_GOOGLE_CLIENT_SECRETS,
        owner_client=_google_client(
            (
                "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
                "https://www.googleapis.com/auth/calendar.events",
            )
        ),
        setup=_google_setup("Google Calendar API and Calendar MCP API"),
    ),
    McpService(
        id="supabase",
        name="Supabase",
        does="Query and manage your Supabase projects, databases and tables.",
        url="https://mcp.supabase.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="monday",
        name="monday.com",
        does="Read and update the boards, items and updates of your monday.com workspace.",
        url="https://mcp.monday.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="intercom",
        name="Intercom",
        does="Search your Intercom conversations, contacts and companies.",
        url="https://mcp.intercom.com/mcp",
        headers={"Authorization": "Bearer ${INTERCOM_TOKEN}"},
        secrets=(
            ServiceSecret(
                name="INTERCOM_TOKEN", label="Access key", help="https://developers.intercom.com/docs/guides/mcp"
            ),
        ),
    ),
    McpService(
        id="neon",
        name="Neon",
        does="Create and query your Neon Postgres projects, branches and databases.",
        url="https://mcp.neon.tech/mcp",
        headers={"Authorization": "Bearer ${NEON_API_KEY}"},
        secrets=(
            ServiceSecret(name="NEON_API_KEY", label="Key", help="https://console.neon.tech/app/settings/api-keys"),
        ),
    ),
    McpService(
        id="huggingface",
        name="Hugging Face",
        does="Search models, datasets and Spaces on Hugging Face, and run its Spaces.",
        url="https://huggingface.co/mcp",
        headers={"Authorization": "Bearer ${HF_TOKEN}"},
        secrets=(ServiceSecret(name="HF_TOKEN", label="Access key", help="https://huggingface.co/settings/tokens"),),
    ),
    McpService(
        id="wix",
        name="Wix",
        does="Manage your Wix sites, their content, stores and bookings.",
        url="https://mcp.wix.com/mcp",
        headers={"Authorization": "${WIX_API_KEY}", "wix-account-id": "${WIX_ACCOUNT_ID}"},
        secrets=(
            ServiceSecret(name="WIX_API_KEY", label="Key", help="https://manage.wix.com/account/api-keys"),
            ServiceSecret(name="WIX_ACCOUNT_ID", label="Account id", help="https://manage.wix.com/account/api-keys"),
        ),
    ),
    McpService(
        id="firecrawl",
        name="Firecrawl",
        does="Scrape, crawl and search the web as clean Markdown.",
        url="https://mcp.firecrawl.dev/v2/mcp",
        headers={"Authorization": "Bearer ${FIRECRAWL_API_KEY}"},
        secrets=(ServiceSecret(name="FIRECRAWL_API_KEY", label="Key", help="https://www.firecrawl.dev/app/api-keys"),),
    ),
    McpService(
        # Firecrawl Local (https://docs.firecrawl.dev/quickstarts/firecrawl-local): one Rust program, installed with
        # ``cargo install firecrawl-local``, that scrapes, crawls and maps from this Mac with no key and no account;
        # its ``mcp`` command serves those tools over standard input and output. ``FIRECRAWL_CLOUD=search``: only its
        # search goes to Firecrawl's cloud, not a page that refuses this Mac (by default the cloud fetches that one, and
        # the page's address would leave for Firecrawl, the pre-push review of item 1244).
        # ``--public-only``: it refuses localhost and the private network, as ``web_fetch`` does unless
        # ``[web] allow_private_hosts`` (a page's hidden words must not steer a run into this Mac's own services).
        # The tools are the npm package ``firecrawl-mcp``, which it runs with ``npx``: pinned by
        # ``FIRECRAWL_MCP_PACKAGE`` as every package ``npx`` starts is (item 695), the newest a week old on 2026-11-19.
        id="firecrawl-local",
        name="Firecrawl Local",
        does="Scrape, crawl and map the web as clean Markdown from this Mac, with no key.",
        command=FIRECRAWL_LOCAL,
        args=("mcp", "--public-only"),
        env={FIRECRAWL_MCP_PACKAGE: "firecrawl-mcp@3.40.0", "FIRECRAWL_CLOUD": "search"},
    ),
    McpService(
        id="tavily",
        name="Tavily",
        does="Search the web and extract pages, built for agents.",
        url="https://mcp.tavily.com/mcp/",
        headers={"Authorization": "Bearer ${TAVILY_API_KEY}"},
        secrets=(ServiceSecret(name="TAVILY_API_KEY", label="Key", help="https://app.tavily.com/home"),),
    ),
    McpService(
        id="context7",
        name="Context7",
        does="Read the current documentation of libraries and frameworks, by version.",
        url="https://mcp.context7.com/mcp",
    ),
    McpService(
        id="exa",
        name="Exa",
        does="Search the web with Exa's neural search; a few searches a day without a key.",
        url="https://mcp.exa.ai/mcp",
    ),
    McpService(
        id="brave-search",
        name="Brave Search",
        does="Search the web, news, images and places with Brave's index.",
        command="npx",
        args=("-y", "@brave/brave-search-mcp-server@2.1.4"),
        env={"BRAVE_API_KEY": "${BRAVE_API_KEY}"},
        secrets=(ServiceSecret(name="BRAVE_API_KEY", label="Key", help="https://brave.com/search/api/"),),
    ),
    McpService(
        id="memory",
        name="Memory",
        does="A web of facts the model keeps across its tasks, on this Mac.",
        command="npx",
        args=("-y", "@modelcontextprotocol/server-memory@2.0.0"),
    ),
    McpService(
        id="sequential-thinking",
        name="Sequential Thinking",
        does="A scratchpad for the model to think a hard problem through step by step.",
        command="npx",
        args=("-y", "@modelcontextprotocol/server-sequential-thinking@2.0.0"),
    ),
    McpService(
        id="fetch",
        name="Fetch",
        does="Fetch a web page as Markdown, from this Mac.",
        command="uvx",
        args=("mcp-server-fetch==2026.10.24",),
    ),
    McpService(
        id="playwright",
        name="Playwright",
        does="Drive a browser of its own by its accessibility tree, from this Mac.",
        command="npx",
        # The tools a page registers through WebMCP, which the server offers by default, are the words and code of
        # whatever page it opens: they stay out of a run's tools (item 514).
        args=("-y", "@playwright/mcp@0.0.83", "--no-webmcp"),
    ),
    McpService(
        id="gitlab",
        name="GitLab",
        does="Search and work on your GitLab projects, issues, merge requests and pipelines.",
        url="https://gitlab.com/api/v4/mcp",
        signs_in=True,
    ),
    McpService(
        id="posthog",
        name="PostHog",
        does="Ask your PostHog analytics: insights, feature flags, errors and experiments.",
        url="https://mcp.posthog.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="zapier",
        name="Zapier",
        does="Run the actions you set up in Zapier, across the thousands of apps it reaches.",
        url="https://mcp.zapier.com/api/mcp/mcp",
        signs_in=True,
    ),
    McpService(
        id="webflow",
        name="Webflow",
        does="Manage your Webflow sites: their pages, CMS collections and content.",
        url="https://mcp.webflow.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="clickup",
        name="ClickUp",
        does="Find, create and update your ClickUp tasks, lists and docs.",
        url="https://mcp.clickup.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="postman",
        name="Postman",
        does="Work with your Postman workspaces, collections, requests and web services.",
        url="https://mcp.postman.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="netlify",
        name="Netlify",
        does="Deploy and manage your Netlify sites: their builds, forms and settings.",
        url="https://netlify-mcp.netlify.app/mcp",
        signs_in=True,
    ),
    McpService(
        id="apify",
        name="Apify",
        does="Run Apify's ready-made scrapers and actors on the web.",
        url="https://mcp.apify.com",
        signs_in=True,
    ),
    McpService(
        id="miro",
        name="Miro",
        does="Read and add to your Miro boards: frames, sticky notes, shapes and diagrams.",
        url="https://mcp.miro.com/",
        signs_in=True,
    ),
    McpService(
        id="heroku",
        name="Heroku",
        does="Manage your Heroku apps: their dynos, add-ons, logs and pipelines.",
        url="https://mcp.heroku.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="atlassian",
        name="Atlassian",
        does="Find and update issues in Jira and pages in Confluence, signed in with your account.",
        url="https://mcp.atlassian.com/v2/mcp",
        signs_in=True,
    ),
    McpService(
        id="cloudflare-docs",
        name="Cloudflare Docs",
        does="Search Cloudflare's documentation.",
        url="https://docs.mcp.cloudflare.com/mcp",
        signs_in=False,
    ),
    McpService(
        id="jina",
        name="Jina",
        does="Read web pages as Markdown and search the web with Jina's reader; a few calls a minute without a key.",
        url="https://mcp.jina.ai/v1",
        signs_in=False,
    ),
    McpService(
        id="figma",
        name="Figma",
        does="Read your Figma files: their frames, components, styles and layout, with a key from your Figma account.",
        command="npx",
        args=("-y", "figma-developer-mcp@0.13.2", "--stdio"),
        env={"FIGMA_API_KEY": "${FIGMA_API_KEY}"},
        secrets=(
            ServiceSecret(
                name="FIGMA_API_KEY",
                label="Personal access key",
                help="https://help.figma.com/hc/en-us/articles/8085703771159-Manage-personal-access-tokens",
            ),
        ),
    ),
    McpService(
        id="atlassian-token",
        name="Atlassian (with a key)",
        does=(
            "Find and update issues in Jira and pages in Confluence with a key, where no admin let Atlassian's "
            "own connection in."
        ),
        command="uvx",
        args=("mcp-atlassian==0.23.1",),
        env={
            "JIRA_URL": "${ATLASSIAN_SITE}",
            "JIRA_USERNAME": "${ATLASSIAN_EMAIL}",
            "JIRA_API_TOKEN": "${ATLASSIAN_API_TOKEN}",
            "CONFLUENCE_URL": "${ATLASSIAN_SITE}/wiki",
            "CONFLUENCE_USERNAME": "${ATLASSIAN_EMAIL}",
            "CONFLUENCE_API_TOKEN": "${ATLASSIAN_API_TOKEN}",
        },
        secrets=(
            ServiceSecret(name="ATLASSIAN_SITE", label="Site address (https://your-site.atlassian.net)", help=None),
            ServiceSecret(name="ATLASSIAN_EMAIL", label="E-mail of your Atlassian account", help=None),
            ServiceSecret(
                name="ATLASSIAN_API_TOKEN",
                label="Key",
                help="https://id.atlassian.com/manage-profile/security/api-tokens",
            ),
        ),
    ),
    McpService(
        id="chrome-devtools",
        name="Chrome DevTools",
        does="Look into web pages with Chrome's DevTools from this Mac: performance traces, the network, the console.",
        command="npx",
        args=("-y", "chrome-devtools-mcp@1.12.0"),
    ),
    McpService(
        id="perplexity",
        name="Perplexity",
        does="Search the web and research a question with Perplexity's Sonar models.",
        command="npx",
        args=("-y", "@perplexity-ai/mcp-server@1.3.0"),
        env={"PERPLEXITY_API_KEY": "${PERPLEXITY_API_KEY}"},
        secrets=(ServiceSecret(name="PERPLEXITY_API_KEY", label="Key", help="https://www.perplexity.ai/settings/api"),),
    ),
    McpService(
        id="elevenlabs",
        name="ElevenLabs",
        does="Turn text into speech, voices and sound effects with ElevenLabs.",
        command="uvx",
        args=("elevenlabs-mcp==0.12.2",),
        env={"ELEVENLABS_API_KEY": "${ELEVENLABS_API_KEY}"},
        secrets=(
            ServiceSecret(name="ELEVENLABS_API_KEY", label="Key", help="https://elevenlabs.io/app/settings/api-keys"),
        ),
    ),
    McpService(
        id="mapbox",
        name="Mapbox",
        does="Search places, turn addresses into coordinates and plan routes with Mapbox.",
        command="npx",
        args=("-y", "@mapbox/mcp-server@0.16.0"),
        env={"MAPBOX_ACCESS_TOKEN": "${MAPBOX_ACCESS_TOKEN}"},
        secrets=(
            ServiceSecret(
                name="MAPBOX_ACCESS_TOKEN", label="Access key", help="https://account.mapbox.com/access-tokens/"
            ),
        ),
    ),
    McpService(
        id="aws-docs",
        name="AWS Documentation",
        does="Search and read the AWS documentation.",
        command="uvx",
        args=("awslabs.aws-documentation-mcp-server==1.2.3",),
    ),
    McpService(
        id="grafana",
        name="Grafana",
        does="Query your Grafana dashboards, data sources, alerts and incidents.",
        command="uvx",
        args=("mcp-grafana==2.1.1",),
        env={"GRAFANA_URL": "${GRAFANA_URL}", "GRAFANA_SERVICE_ACCOUNT_TOKEN": "${GRAFANA_SERVICE_ACCOUNT_TOKEN}"},
        secrets=(
            ServiceSecret(name="GRAFANA_URL", label="Grafana's address", help=None),
            ServiceSecret(
                name="GRAFANA_SERVICE_ACCOUNT_TOKEN",
                label="Service account key",
                help="https://grafana.com/docs/grafana/latest/administration/service-accounts/",
            ),
        ),
    ),
    McpService(
        id="mobbin",
        name="Mobbin",
        does="Search Mobbin's library of real app and web screens and flows for design references.",
        url="https://api.mobbin.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="semrush",
        name="Semrush",
        does="Research keywords, domains, backlinks and traffic with Semrush's data.",
        url="https://mcp.semrush.com/v2/mcp",
        signs_in=True,
        mac_callback_only=True,
    ),
    McpService(
        id="parallel-search",
        name="Parallel Search",
        does="Search the web with Parallel's index, built for agents; free without a key.",
        url="https://search.parallel.ai/mcp",
        signs_in=False,
    ),
    McpService(
        id="parallel-task",
        name="Parallel Task",
        does="Run Parallel's deep research and enrichment tasks over the web.",
        url="https://task-mcp.parallel.ai/mcp",
        signs_in=True,
    ),
    McpService(
        id="plain",
        name="Plain",
        does="Read and answer support threads, customers and companies in Plain.",
        url="https://mcp.plain.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="mailerlite",
        name="MailerLite",
        does="Manage subscribers, groups, campaigns and automations in MailerLite.",
        url="https://mcp.mailerlite.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="airtable",
        name="Airtable",
        does="Read and change the bases, tables and records of your Airtable.",
        url="https://mcp.airtable.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="klaviyo",
        name="Klaviyo",
        does="Work with your Klaviyo profiles, lists, campaigns, flows and their reports.",
        url="https://mcp.klaviyo.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="calendly",
        name="Calendly",
        does="See your Calendly event types and meetings, and book or cancel them.",
        url="https://mcp.calendly.com",
        signs_in=True,
    ),
    McpService(
        id="amplitude",
        name="Amplitude",
        does="Ask your Amplitude analytics: charts, dashboards, cohorts and experiments.",
        url="https://mcp.amplitude.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="mixpanel",
        name="Mixpanel",
        does="Query your Mixpanel events, funnels, retention and reports.",
        url="https://mcp.mixpanel.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="newrelic",
        name="New Relic",
        does="Query your New Relic telemetry, alerts and incidents.",
        url="https://mcp.newrelic.com/mcp/",
        signs_in=True,
        mac_callback_only=True,
    ),
    McpService(
        id="paypal",
        name="PayPal",
        does="Look up and manage invoices, orders, payments, subscriptions and disputes in PayPal.",
        url="https://mcp.paypal.com/mcp",
        signs_in=True,
        moves_money=True,
    ),
    # Item 535: those that sign in, each taken through Dot's sign-in to the service's own page (the docstring).
    McpService(
        id="vercel",
        name="Vercel",
        does="Look into your Vercel projects, their deployments and logs, and search Vercel's docs.",
        url="https://mcp.vercel.com",
        signs_in=True,
        mac_callback_only=True,
    ),
    McpService(
        id="canva",
        name="Canva",
        does="Make, find, edit and resize Canva designs, and export them as files.",
        url="https://mcp.canva.com/mcp",
        signs_in=True,
        mac_callback_only=True,
    ),
    McpService(
        id="higgsfield",
        name="Higgsfield",
        does="Make images and videos with Higgsfield's models.",
        url="https://mcp.higgsfield.ai/mcp",
        signs_in=True,
    ),
    McpService(
        id="datadog",
        name="Datadog (US1)",
        does="Search the logs, metrics, traces, monitors and dashboards of your Datadog account on its US1 site.",
        url="https://mcp.datadoghq.com/api/unstable/mcp-server/mcp",
        signs_in=True,
    ),
    McpService(
        id="plaid",
        name="Plaid Dashboard",
        does="Look into your Plaid team's dashboard: Link conversion, the health of its Items and its API usage.",
        url="https://api.dashboard.plaid.com/mcp/sse",
        signs_in=True,
        moves_money=True,
    ),
    McpService(
        id="sourcegraph",
        name="Sourcegraph",
        does="Search and read code across repositories with Sourcegraph.",
        url="https://sourcegraph.com/.api/mcp",
        signs_in=True,
    ),
    McpService(
        id="prisma",
        name="Prisma",
        does="Create and manage Prisma Postgres databases, their structure and backups.",
        url="https://mcp.prisma.io/mcp",
        signs_in=True,
    ),
    McpService(
        id="jam",
        name="Jam",
        does="Read the bug reports recorded with Jam: the video, the console logs and the network requests.",
        url="https://mcp.jam.dev/mcp",
        signs_in=True,
    ),
    McpService(
        id="buildkite",
        name="Buildkite",
        does="Look into your Buildkite pipelines, builds and the logs of their jobs.",
        url="https://mcp.buildkite.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="honeycomb",
        name="Honeycomb",
        does="Query your Honeycomb traces and events.",
        url="https://mcp.honeycomb.io/mcp",
        signs_in=True,
    ),
    McpService(
        id="axiom",
        name="Axiom",
        does="Query your Axiom logs, traces and datasets.",
        url="https://mcp.axiom.co/mcp",
        signs_in=True,
    ),
    McpService(
        id="expo",
        name="Expo",
        does="Look into your Expo apps and their builds and updates.",
        url="https://mcp.expo.dev/mcp",
        signs_in=True,
    ),
    McpService(
        id="launchdarkly",
        name="LaunchDarkly",
        does="Look up, create and change feature flags in LaunchDarkly.",
        url="https://mcp.launchdarkly.com/mcp/fm",
        signs_in=True,
    ),
    McpService(
        id="digitalocean",
        name="DigitalOcean",
        does="Manage your DigitalOcean apps, droplets, databases and domains.",
        url="https://mcp.digitalocean.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="pulumi",
        name="Pulumi",
        does="Look into your Pulumi stacks and deployments, and search the Pulumi registry.",
        url="https://mcp.ai.pulumi.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="braintrust",
        name="Braintrust",
        does="Look into the experiments, logs and scores of your AI apps in Braintrust.",
        url="https://api.braintrust.dev/mcp",
        signs_in=True,
    ),
    McpService(
        id="betterstack",
        name="Better Stack",
        does="Query your Better Stack logs, uptime monitors and incidents.",
        url="https://mcp.betterstack.com",
        signs_in=True,
    ),
    McpService(
        id="incident-io",
        name="incident.io",
        does="Look up and work on incidents, alerts and on-call in incident.io.",
        url="https://mcp.incident.io/mcp",
        signs_in=True,
    ),
    McpService(
        id="statsig",
        name="Statsig",
        does="Look up and manage feature gates, experiments and metrics in Statsig.",
        url="https://api.statsig.com/v1/mcp",
        signs_in=True,
    ),
    McpService(
        id="workos",
        name="WorkOS",
        does="Work with your WorkOS environments: organizations, users and sign-in.",
        url="https://mcp.workos.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="stytch",
        name="Stytch",
        does="Work with your Stytch projects and their sign-in settings.",
        url="https://mcp.stytch.dev/mcp",
        signs_in=True,
        mac_callback_only=True,
    ),
    McpService(
        id="clerk",
        name="Clerk",
        does="Work with your Clerk apps, their users and organizations.",
        url="https://mcp.clerk.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="logrocket",
        name="LogRocket",
        does="Look into LogRocket's session replays and the errors your users met.",
        url="https://mcp.logrocket.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="globalping",
        name="Globalping",
        does="Check from many places in the world whether a website or computer can be reached, and how fast.",
        url="https://mcp.globalping.dev/mcp",
        signs_in=True,
    ),
    McpService(
        id="ref",
        name="Ref",
        does="Search the documentation of web services and software libraries, made for coding agents.",
        url="https://api.ref.tools/mcp",
        signs_in=True,
    ),
    McpService(
        id="motherduck",
        name="MotherDuck",
        does="Query your MotherDuck databases, DuckDB in the cloud, with SQL.",
        url="https://api.motherduck.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="supermemory",
        name="Supermemory",
        does="Save and recall memories with Supermemory, shared with your other apps.",
        url="https://mcp.supermemory.ai/mcp",
        signs_in=True,
    ),
    McpService(
        id="sanity",
        name="Sanity",
        does="Read and change the content and structure of your Sanity projects.",
        url="https://mcp.sanity.io",
        signs_in=True,
    ),
    McpService(
        id="contentful",
        name="Contentful",
        does="Read and change the entries, content types and assets of your Contentful spaces.",
        url="https://mcp.contentful.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="wordpress-com",
        name="WordPress.com",
        does="Read and manage the posts, pages and comments of your WordPress.com sites.",
        url="https://public-api.wordpress.com/wpcom/v2/mcp/v1",
        signs_in=True,
    ),
    McpService(
        id="framer",
        name="Framer",
        does="Work on your Framer sites: their pages, components and CMS.",
        url="https://mcp.framer.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="lottiefiles",
        name="LottieFiles",
        does="Search LottieFiles' animations and work with your own.",
        url="https://mcp.lottiefiles.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="lucid",
        name="Lucid",
        does="Find, read and make Lucidchart diagrams and Lucidspark boards.",
        url="https://mcp.lucid.app/mcp",
        signs_in=True,
    ),
    McpService(
        id="whimsical",
        name="Whimsical",
        does="Read and make Whimsical boards, flowcharts and wireframes.",
        url="https://mcp.whimsical.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="heygen",
        name="HeyGen",
        does="Make videos with HeyGen's AI avatars and voices.",
        url="https://mcp.heygen.com/mcp/v1/",
        signs_in=True,
    ),
    McpService(
        id="dropbox",
        name="Dropbox",
        does="Search, read and organize the files and folders of your Dropbox.",
        url="https://mcp.dropbox.com/mcp",
        signs_in=True,
        mac_callback_only=True,
    ),
    McpService(
        id="cal-com",
        name="Cal.com",
        does="See and manage your Cal.com bookings and event types.",
        url="https://mcp.cal.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="granola",
        name="Granola",
        does="Read your Granola meeting notes and transcripts.",
        url="https://mcp.granola.ai/mcp",
        signs_in=True,
    ),
    McpService(
        id="fireflies",
        name="Fireflies",
        does="Search and read your Fireflies meeting transcripts and summaries.",
        url="https://mcp.fireflies.ai/mcp",
        signs_in=True,
    ),
    McpService(
        id="tldv",
        name="tl;dv",
        does="Search and read your tl;dv meeting recordings, transcripts and notes.",
        url="https://mcp.tldv.io/mcp",
        signs_in=True,
    ),
    McpService(
        id="jotform",
        name="Jotform",
        does="Read your Jotform forms and their submissions, and make new forms.",
        url="https://mcp.jotform.com",
        signs_in=True,
    ),
    McpService(
        id="tally",
        name="Tally",
        does="Make Tally forms and read what was submitted to them.",
        url="https://api.tally.so/mcp",
        signs_in=True,
    ),
    McpService(
        id="shortcut",
        name="Shortcut",
        does="Find, create and update stories, epics and iterations in Shortcut.",
        url="https://mcp.shortcut.com/mcp",
        signs_in=True,
        mac_callback_only=True,
    ),
    McpService(
        id="productboard",
        name="Productboard",
        does="Read and update the features, notes and insights of your Productboard.",
        url="https://mcp.productboard.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="attio",
        name="Attio",
        does="Find and update the companies, people, deals and notes of your Attio CRM.",
        url="https://mcp.attio.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="close",
        name="Close",
        does="Find and update the leads, contacts and opportunities of your Close CRM.",
        url="https://mcp.close.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="customer-io",
        name="Customer.io",
        does="Look into your Customer.io people, segments, campaigns and messages.",
        url="https://mcp.customer.io/mcp",
        signs_in=True,
    ),
    McpService(
        id="beehiiv",
        name="beehiiv",
        does="Read your beehiiv publications, their posts and subscribers.",
        url="https://mcp.beehiiv.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="resend",
        name="Resend",
        does="Send e-mail and manage domains, contacts and broadcasts with Resend.",
        url="https://mcp.resend.com/mcp",
        signs_in=True,
    ),
    McpService(
        id="mercury",
        name="Mercury",
        does="Look at your Mercury bank accounts, balances and transactions.",
        url="https://mcp.mercury.com/mcp",
        signs_in=True,
        moves_money=True,
    ),
    McpService(
        id="ramp",
        name="Ramp",
        does="Look into your Ramp cards, transactions, bills and spend.",
        url="https://mcp.ramp.com/mcp",
        signs_in=True,
        moves_money=True,
    ),
    McpService(
        id="greenhouse",
        name="Greenhouse",
        does="Find and read candidates, jobs and applications in Greenhouse Recruiting.",
        url="https://mcp.greenhouse.io/mcp",
        signs_in=True,
    ),
    McpService(
        id="helpscout",
        name="Help Scout",
        does="Search and answer Help Scout conversations, and read your Docs.",
        url="https://mcp.helpscout.net/mcp",
        signs_in=True,
    ),
    McpService(
        id="consensus",
        name="Consensus",
        does="Search research papers and what they found, with Consensus.",
        url="https://mcp.consensus.app/mcp",
        signs_in=True,
    ),
    # Item 535: those open to all, each started by `dotx mcp list` and listing its tools.
    McpService(
        id="grep-app",
        name="grep.app",
        does="Find code in a million public GitHub repositories by its text.",
        url="https://mcp.grep.app",
    ),
    McpService(
        id="svelte",
        name="Svelte",
        does="Read the documentation of Svelte and SvelteKit, and check Svelte code.",
        url="https://mcp.svelte.dev/mcp",
    ),
    McpService(
        id="astro-docs",
        name="Astro Docs",
        does="Search the documentation of Astro.",
        url="https://mcp.docs.astro.build/mcp",
    ),
    McpService(
        id="nuxt-ui",
        name="Nuxt UI",
        does="Read the components, examples and documentation of Nuxt UI.",
        url="https://ui.nuxt.com/mcp",
    ),
    McpService(
        id="openai-docs",
        name="OpenAI Docs",
        does="Search and read OpenAI's developer documentation.",
        url="https://developers.openai.com/mcp",
    ),
    McpService(
        id="aws-knowledge",
        name="AWS Knowledge",
        does="Search AWS's documentation, and which services and features each region has.",
        url="https://knowledge-mcp.global.api.aws",
    ),
    McpService(
        id="socket",
        name="Socket",
        does="Check the security and quality scores of npm, PyPI and other packages with Socket.",
        url="https://mcp.socket.dev/",
    ),
    McpService(
        id="excalidraw",
        name="Excalidraw",
        does="Draw hand-drawn diagrams with Excalidraw, and share one at excalidraw.com.",
        url="https://mcp.excalidraw.com/mcp",
    ),
    McpService(
        id="kiwi",
        name="Kiwi.com",
        does="Search flights between cities on the dates you give, with Kiwi.com.",
        url="https://mcp.kiwi.com",
    ),
    McpService(
        id="coingecko",
        name="CoinGecko",
        does="Look up the prices, market data and history of cryptocurrencies.",
        url="https://mcp.coingecko.com/mcp",
    ),
    # Item 535: one at an address that takes a key: GraphOS's tools need the graph's key, its docs do not.
    McpService(
        id="apollo",
        name="Apollo GraphOS",
        does="Read and check your GraphOS graphs, and search Apollo's GraphQL documentation.",
        url="https://mcp.apollographql.com",
        headers={"x-api-key": "${APOLLO_KEY}"},
        secrets=(
            ServiceSecret(
                name="APOLLO_KEY",
                label="Graph key",
                help="https://www.apollographql.com/docs/graphos/platform/access-management/api-keys",
            ),
        ),
    ),
    # Item 535: started on this Mac, each started by `dotx mcp list` and listing its tools.
    McpService(
        id="duckdb",
        name="DuckDB",
        does="Search and change data files of this Mac, such as CSV spreadsheets, with SQL, in a small database.",
        command="uvx",
        # A database in memory, which the server opens only to read and write (it refuses one in memory to read
        # alone). A query reads and writes the files it names (COPY ... TO overwrites one) and may ATTACH another
        # database: its query tool is declared as one that acts, and the policy weighs each query so. The server's
        # own tool to switch databases is left out (--allow-switch-databases).
        args=("mcp-server-motherduck==1.1.0", "--db-path", ":memory:", "--read-write"),
    ),
    McpService(
        id="markitdown",
        name="MarkItDown",
        does="Turn PDF, Word, Excel, PowerPoint, HTML and other files into Markdown, on this Mac.",
        command="uvx",
        args=("markitdown-mcp==0.0.1a8",),
    ),
    McpService(
        id="time",
        name="Time",
        does="Tell the time in any time zone and convert a time from one zone to another.",
        command="uvx",
        args=("mcp-server-time==2026.10.19",),
    ),
    McpService(
        id="shadcn",
        name="shadcn/ui",
        does="Browse, search and add shadcn/ui components to a project.",
        command="npx",
        args=("-y", "shadcn@4.22.1", "mcp"),
    ),
    McpService(
        id="magic-ui",
        name="Magic UI",
        does="Find Magic UI's animated React components and their code.",
        command="npx",
        args=("-y", "@magicuidesign/mcp@2.0.0"),
    ),
    McpService(
        id="nextjs",
        name="Next.js DevTools",
        does="Read Next.js's docs, and look into a Next.js app running on this Mac: its errors, routes and logs.",
        command="npx",
        args=("-y", "next-devtools-mcp@0.4.0"),
    ),
    McpService(
        id="shopify-dev",
        name="Shopify Dev",
        does="Search Shopify's developer documentation, and check the code written for it.",
        command="npx",
        args=("-y", "@shopify/dev-mcp@1.17.0"),
    ),
    McpService(
        id="xcode",
        name="Xcode",
        does="Build, run and test your Xcode projects through Xcode itself, while it is open.",
        command="xcrun",
        args=("mcpbridge",),
    ),
    McpService(
        id="xcodebuildmcp",
        name="XcodeBuildMCP",
        does="Build, run and test iOS and macOS apps on simulators and devices with Xcode's own commands.",
        command="npx",
        args=("-y", "xcodebuildmcp@2.7.0", "mcp"),
    ),
    McpService(
        id="kubernetes",
        name="Kubernetes",
        does="Look into and manage the clusters of your kubeconfig: pods, deployments, logs and events.",
        command="npx",
        args=("-y", "kubernetes-mcp-server@0.0.69"),
    ),
    McpService(
        id="azure",
        name="Azure",
        does="Work with your Azure resources, signed in with Azure's command line (az login).",
        command="npx",
        args=("-y", "@azure/mcp@4.0.0-beta.3", "server", "start"),
    ),
    McpService(
        id="aws-api",
        name="AWS",
        does="Run commands on your AWS account, signed in as this Mac's AWS settings say.",
        command="uvx",
        args=("awslabs.aws-api-mcp-server==1.5.6",),
    ),
    McpService(
        id="firebase",
        name="Firebase",
        does="Work with your Firebase projects: their apps, Firestore, authentication and rules.",
        command="npx",
        args=("-y", "firebase-tools@15.34.1", "mcp"),
    ),
    McpService(
        id="convex",
        name="Convex",
        does="Look into your Convex deployments: their tables, data, functions and logs.",
        command="npx",
        args=("-y", "convex@1.48.0", "mcp", "start"),
    ),
    McpService(
        id="snyk",
        name="Snyk",
        does="Scan code, dependencies, containers and infrastructure files for vulnerabilities with Snyk.",
        command="npx",
        args=("-y", "snyk@1.1308.3", "mcp", "-t", "stdio"),
    ),
    # Item 535: started on this Mac with a key, each started by `dotx mcp list` with a placeholder, listing its tools.
    McpService(
        id="mongodb",
        name="MongoDB",
        does="Query and manage your MongoDB databases and collections, and your Atlas clusters.",
        command="npx",
        args=("-y", "mongodb-mcp-server@3.1.0"),
        env={"MDB_MCP_CONNECTION_STRING": "${MONGODB_CONNECTION_STRING}"},
        secrets=(
            ServiceSecret(
                name="MONGODB_CONNECTION_STRING",
                label="Connection string (mongodb://... or mongodb+srv://...)",
                help="https://www.mongodb.com/docs/manual/reference/connection-string/",
            ),
        ),
    ),
    McpService(
        id="pinecone",
        name="Pinecone",
        does="Search and manage your Pinecone indexes and the records in them, and read Pinecone's docs.",
        command="npx",
        args=("-y", "@pinecone-database/mcp@0.3.0"),
        env={"PINECONE_API_KEY": "${PINECONE_API_KEY}"},
        secrets=(ServiceSecret(name="PINECONE_API_KEY", label="Key", help="https://app.pinecone.io/"),),
    ),
    McpService(
        id="pagerduty",
        name="PagerDuty",
        does="Look up and work on PagerDuty incidents, services, schedules and on-call.",
        command="uvx",
        args=("pagerduty-mcp==1.1.0",),
        env={"PAGERDUTY_USER_API_KEY": "${PAGERDUTY_API_KEY}"},
        secrets=(
            ServiceSecret(
                name="PAGERDUTY_API_KEY",
                label="User key",
                help="https://support.pagerduty.com/main/docs/api-access-keys",
            ),
        ),
    ),
    McpService(
        id="hubspot",
        name="HubSpot",
        does="Find and update the contacts, companies, deals and tickets of your HubSpot CRM.",
        command="npx",
        args=("-y", "@hubspot/mcp-server@0.4.0"),
        env={"PRIVATE_APP_ACCESS_TOKEN": "${HUBSPOT_TOKEN}"},
        secrets=(
            ServiceSecret(
                name="HUBSPOT_TOKEN",
                label="Key of a private app",
                help="https://developers.hubspot.com/docs/api/private-apps",
            ),
        ),
    ),
    McpService(
        id="mailgun",
        name="Mailgun",
        does="Send e-mail and look into your Mailgun domains, events and statistics.",
        command="npx",
        args=("-y", "@mailgun/mcp-server@2.1.3"),
        env={"MAILGUN_API_KEY": "${MAILGUN_API_KEY}"},
        secrets=(
            ServiceSecret(
                name="MAILGUN_API_KEY",
                label="Key",
                help="https://app.mailgun.com/settings/api_security",
            ),
        ),
    ),
    McpService(
        id="kagi",
        name="Kagi",
        does="Search the web with Kagi, and summarize a page or a video.",
        command="uvx",
        args=("kagimcp==1.0.2",),
        env={"KAGI_API_KEY": "${KAGI_API_KEY}"},
        secrets=(ServiceSecret(name="KAGI_API_KEY", label="Key", help="https://kagi.com/settings?p=api"),),
    ),
    McpService(
        id="alibaba-cloud",
        name="Alibaba Cloud",
        does="Look into and manage your Alibaba Cloud instances, databases, storage and monitoring.",
        command="uvx",
        args=("alibaba-cloud-ops-mcp-server==0.9.27",),
        env={
            "ALIBABA_CLOUD_ACCESS_KEY_ID": "${ALIBABA_CLOUD_ACCESS_KEY_ID}",
            "ALIBABA_CLOUD_ACCESS_KEY_SECRET": "${ALIBABA_CLOUD_ACCESS_KEY_SECRET}",
        },
        secrets=(
            ServiceSecret(
                name="ALIBABA_CLOUD_ACCESS_KEY_ID",
                label="AccessKey ID",
                help="https://www.alibabacloud.com/help/en/ram/user-guide/create-an-accesskey-pair",
            ),
            ServiceSecret(
                name="ALIBABA_CLOUD_ACCESS_KEY_SECRET",
                label="AccessKey secret",
                help="https://www.alibabacloud.com/help/en/ram/user-guide/create-an-accesskey-pair",
            ),
        ),
    ),
    McpService(
        id="dingtalk",
        name="DingTalk",
        does="Read your DingTalk contacts and calendar, and send messages and work notices.",
        command="npx",
        args=("-y", "dingtalk-mcp@1.1.21"),
        env={"DINGTALK_Client_ID": "${DINGTALK_CLIENT_ID}", "DINGTALK_Client_Secret": "${DINGTALK_CLIENT_SECRET}"},
        secrets=(
            ServiceSecret(
                name="DINGTALK_CLIENT_ID",
                label="Client ID of your DingTalk app",
                help="https://open-dev.dingtalk.com/",
            ),
            ServiceSecret(
                name="DINGTALK_CLIENT_SECRET",
                label="Client secret of your DingTalk app",
                help="https://open-dev.dingtalk.com/",
            ),
        ),
    ),
)
