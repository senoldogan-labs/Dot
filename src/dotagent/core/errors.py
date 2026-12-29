"""Typed errors. Every error carries structured, JSON-serialisable debug context."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Literal

from pydantic import JsonValue


class DotError(Exception):
    """Base class: a human-readable message plus structured debug context."""

    def __init__(self, message: str, context: Mapping[str, JsonValue]) -> None:
        super().__init__(message)
        self.message: str = message
        self.context: dict[str, JsonValue] = dict(context)

    def __str__(self) -> str:
        rendered: str = json.dumps(self.context, ensure_ascii=False, default=str)
        return f"{self.message} | context={rendered}"

    def __reduce__(self) -> tuple[Callable[..., DotError], tuple[object, ...]]:
        """An error a process of Dot's hands to another arrives as it was (item 4179). Python makes one again from its
        ``args`` alone, which hold no context, and what several kinds are made from is not even a message."""
        return _as_it_was, (type(self), self.args, self.__dict__)


def _as_it_was(kind: type[DotError], args: tuple[object, ...], held: dict[str, object]) -> DotError:
    error: DotError = kind.__new__(kind, *args)
    error.__dict__.update(held)
    return error


class ConfigError(DotError):
    """Configuration is missing, malformed or inconsistent."""


class MissingSecretError(ConfigError):
    """A secret, such as the API key of a provider, is set in none of the places Dot reads secrets from."""


class ModelUnavailableError(ConfigError):
    """A message was asked to start on a model that cannot answer it now (its provider has no key or is not installed,
    or the service retired it): refused before anything starts. The context names the ``model``, the ``problem`` and
    the ``fallback`` the owner may send it on instead (the default model, ``None`` when that cannot answer either)."""


class JsonParseError(DotError):
    """A payload that must be a JSON object was not."""


class ProviderError(DotError):
    """A model provider call failed."""


class ProviderFilterError(ProviderError):
    """The model service's content filter stopped the reply. The model is not unavailable to other runs, but asked again
    with the same conversation it is stopped again."""


class ProviderEmptyError(ProviderError):
    """The model kept replying with neither words nor a tool call after the run's nudges (item 1889): a technical block,
    which moves the run to a standby model as a content filter's stop does."""


class ProviderRefusalError(ProviderError):
    """The model declined the owner's own task (item 2201): the step is asked again on a standby or main model of
    another family, with the grounds of the task, as a technical block moves a run to a standby model."""


class ProviderHttpError(ProviderError):
    """The provider answered with a non-success HTTP status."""

    def __init__(self, message: str, status: int, context: Mapping[str, JsonValue]) -> None:
        super().__init__(message, {**context, "status": status})
        self.status: int = status


class ProviderAuthError(ProviderHttpError):
    """401: a missing, invalid or revoked key."""


class ProviderAccessError(ProviderHttpError):
    """403: the provider knows the key and refuses what was asked: a model, a region or a plan the key may not
    use. OpenRouter's 404 for a model the account's privacy settings leave no provider of is one too (item 361)."""


class ProviderRateLimitError(ProviderHttpError):
    """429: rate or usage limit reached. OpenRouter's 402 for credits held by the account's requests still running is
    one too (item 1267): it passes once they end."""

    def __init__(
        self, message: str, status: int, retry_after_s: float | None, context: Mapping[str, JsonValue]
    ) -> None:
        super().__init__(message, status, context)
        self.retry_after_s: float | None = retry_after_s


class ProviderBusyError(ProviderHttpError):
    """A server error (5xx, 529) that named how long to wait before asking again (item 3755)."""

    def __init__(self, message: str, status: int, retry_after_s: float, context: Mapping[str, JsonValue]) -> None:
        super().__init__(message, status, context)
        self.retry_after_s: float = retry_after_s


class ProviderQuotaError(ProviderHttpError):
    """Credits, spend limit or usage allowance exhausted: retrying in a few seconds cannot help."""

    def __init__(
        self, message: str, status: int, retry_after_s: float | None, context: Mapping[str, JsonValue]
    ) -> None:
        super().__init__(message, status, context)
        self.retry_after_s: float | None = retry_after_s


class ProviderWindowError(ProviderQuotaError):
    """A subscription's usage window is spent (OpenCode Go's usage limit): it comes back by itself within hours, which a
    run waits for (item 713), as for a quota whose provider named when it comes back."""


class ProviderCreditError(ProviderQuotaError):
    """OpenRouter's 402 for an account whose credits do not pay for the request. The price of a request counts the
    longest answer it allows, which is the model's own limit when it names none, so the account may pay for a shorter
    one: ``affordable_tokens`` is the longest answer its credits do pay for, ``None`` when the message names none."""

    def __init__(
        self,
        message: str,
        status: int,
        retry_after_s: float | None,
        context: Mapping[str, JsonValue],
        affordable_tokens: int | None,
    ) -> None:
        super().__init__(message, status, retry_after_s, context)
        self.affordable_tokens: int | None = affordable_tokens


class ProviderRunnerError(ProviderHttpError):
    """The provider's server answered, but the process behind it that runs the model broke off (Ollama's runner,
    reached over the loopback, reset the connection): as retryable as a connection that broke."""


class ProviderTransportError(ProviderError):
    """Connection, timeout or stream-interruption failure."""


class EmbedderNotReadyError(ProviderError):
    """The memory's own model is still on its way to this Mac (item 4420): nothing is broken, notes are found by their
    words until it is there."""


class ProviderIncompleteReplyError(ProviderTransportError):
    """The model answered successfully, but its response body ended before a complete reply arrived."""


class ProviderProtocolError(ProviderError):
    """The provider answered successfully but the payload violated the wire format."""


class ProviderRefusedError(ProviderError):
    """The model declined to answer: its provider ended the reply as a refusal. Asking the same again gets the same."""


class EmbeddingModelChangedError(ProviderError):
    """The notes' vectors are another embedding model's than the one this process embeds with (item 2641): another Dot
    process took the new ``[memory] embed_model`` while this one still runs the model it started with. Its vectors
    would not compare with the stored ones, so it searches and saves by words until it is restarted."""


class ToolInputError(DotError):
    """The model supplied arguments that do not satisfy the tool schema."""


class ToolSteer(ToolInputError):
    """A call Dot's own rule turns to another way, not a failure (item 1722): a background command in a run that has no
    chat to tell when it ends, a delegation or a new agent while the team may have an agent for it. The model reads it
    as an error, since the call did nothing, and is told what to do instead; its result is recorded as ``steered`` and
    not as failed, so that the tools' error rates count failures alone."""


class NulCharacterError(ToolInputError, ValueError):
    """A path or a line with a NUL character, which names no file and no command (item 727): refused for what the step
    gave, and a ``ValueError`` as well, as ``os`` raises for one, so that what caught that still catches it."""


class ToolExecutionError(DotError):
    """A tool failed while running; the message is shown to the model."""


class TerminalInputFullError(ToolExecutionError):
    """The program of a terminal session has not read what was typed into it before, as much as waits for it at most;
    nothing more is typed until it reads."""


class PolicyDenied(DotError):
    """The policy engine refused an action outright."""


class PairingRefused(DotError):
    """A phone's pairing code is wrong, used or out of date (item 267)."""


class ApprovalRejected(DotError):
    """A human rejected, or let expire, an approval request."""


class ApprovalNoted(ApprovalRejected):
    """The owner said yes to a step with a note (item 1140): the step did not happen yet, so that the run reads the note
    first; its message is what the run is told, and the same step done again exactly so goes through once. Every
    handler of a refusal handles it too, but the words the model reads ask for no "do not retry". ``note`` is what the
    owner wrote."""

    def __init__(self, message: str, context: Mapping[str, JsonValue], note: str) -> None:
        super().__init__(message, context)
        self.note: str = note


class ApprovalParked(ApprovalRejected):
    """A step kept for the owner (item 482): nobody answered its question in time, so it did not happen and waits for
    them; its message is what the run is told. Every handler of a refusal handles it too."""


class HandedOff(DotError):
    """The user took over an action themselves; the agent must not perform it."""


class RunCancelled(DotError):
    """The run was stopped by the user or by a limit."""


class RunAlreadyEnded(DotError):
    """A run about to start had ended already (item 1045): closed while it was queued, as its command's process seemed
    gone, or at the daemon's start. It does no work, and its end stands."""


class RunHoldLapsed(RunCancelled):
    """The owner held the run with a ✋ and wrote nothing to it for as long as the hold may last (item 586): it stops,
    with this error's words as its result."""


class BrowserError(DotError):
    """Browser automation failed."""


class StepNotSent(BrowserError):
    """A step of a browser batch was refused before anything went to the page (item 1145): a ref that is no longer
    there, an option the dropdown does not have. Doing it again, corrected, repeats nothing."""


class RefGoneError(BrowserError):
    """The ref a call named is not on the page now (item 1199): the element left it, or the page drew it anew, since
    the snapshot that showed the ref."""


class TabSilentError(BrowserError):
    """The page of a tab answered nothing at all within the navigation timeout (item 753): it is stuck, or Chrome is
    overloaded, so nothing can be read of it either; told apart from a page that answers and is still loading (item
    954)."""


class ForbiddenUrlError(BrowserError):
    """The browser rules refuse an address: Dot's own interface, a blocked host, a host outside
    ``browser.allowed_hosts`` or a scheme that is not the web's. ``url`` is the address as Chrome read it, ``reason``
    why it is refused and ``resource_type`` what the request was for (``document`` for a page, else Chrome's name for
    the resource)."""

    def __init__(self, message: str, url: str, reason: str, resource_type: str) -> None:
        super().__init__(message, {"url": url, "reason": reason, "resource_type": resource_type})
        self.url: str = url
        self.reason: str = reason
        self.resource_type: str = resource_type


class DesktopError(DotError):
    """Desktop (computer use) automation failed."""


class ScriptTimedOut(DesktopError):
    """A script did not end in its time: the app it asked may still do what it was asked."""


class PhoneError(DotError):
    """No iPhone could be picked to install Dot Next on (item 3078)."""


class PaymentNotProven(DotError):
    """A payment's yes came without the owner's own proof (item 2339): Face ID in Dot Next, which no tap,
    click, key or token gives."""


class PaymentKeyWaits(PaymentNotProven):
    """A payment's yes was signed by a phone whose Face ID key Dot does not trust yet (item 3947): the context's
    ``code`` says so, and the words say where the owner trusts it."""


class DesktopStepNotSent(DesktopError):
    """A step of a desktop batch was refused before any input went to an application (item 1146): its target was no
    longer what was reviewed, the pointer was not where the step before left it."""


class OwnerAtTheMac(DesktopStepNotSent):
    """A step that would move the Mac's own pointer or send keys was not sent while the owner is at the Mac (item
    1890): it waits for them to step away."""


class ValueNotKept(DesktopError):
    """A field whose value a step set reads back as something else (item 1146): the step went out, and what it asked
    for is not so."""


class DesktopPermissionError(DesktopError):
    """A macOS privacy permission (Screen Recording, Accessibility, Automation) is missing."""


class FailSafeTriggered(DesktopError):
    """The user moved the pointer to the failsafe corner; desktop control must stop."""


class WebError(DotError):
    """A web request was refused by the address rules, failed on the network, or returned something unusable.

    ``hops_followed`` is how many redirects :meth:`WebClient.get` had followed when the error came (item 1319): 0 for
    the link's own first request, so a caller that walks a chain can tell a failure of the first hop from one further
    on, whose address nobody has looked at."""

    hops_followed: int = 0


class PrivateHostRefused(WebError):
    """An address on the local network, which the web tools do not reach while ``[web] allow_private_hosts`` is off: no
    later request reaches it either (``wait_until`` ends its wait at once, item 887)."""


class WebTransportError(WebError):
    """A web request failed in transit (timeout, reset connection); trying again can help."""


class WebHandshakeRefused(WebTransportError):
    """A site closed or refused the TLS handshake of a plain request, its certificate not the cause: some answer only a
    hello that offers HTTP/2 first, as a browser's does (item 960), so Dot's browser may read the page."""


class WebThrottledError(WebError):
    """A web service answered with its rate limit or its bot check; trying again after a pause can help."""


class McpError(DotError):
    """An MCP server failed to start, list tools or run a tool."""


class McpRejected(McpError):
    """An MCP server answered a call with an error of its own, a JSON-RPC error: its words are in the context, as
    ``error``, and the model reads them as it reads an answer of the server (item 551)."""


class OpenCodeError(DotError):
    """OpenCode's own agent (item 283) could not be started, reached or used, or its session failed."""


class OpenCodeMissing(OpenCodeError):
    """The ``opencode`` program that runs Zen's free models (item 283) is not installed."""


class OpenCodeLimitError(OpenCodeError):
    """The free use of Zen's models is spent (item 4365): OpenCode's agent answers again only once it comes back."""


class OpenCodeUnsupported(OpenCodeError):
    """The installed ``opencode`` program is one Dot cannot work with: older than the oldest it speaks to (item
    3824)."""


class OpenCodeStartTimedOut(OpenCodeError):
    """OpenCode's server did not answer within ``[providers.opencode] start_timeout_s`` of its start (item 1092)."""


class ClaudeCodeError(DotError):
    """A run on the owner's Claude plan (item 1013) could not start Claude Code, or its session failed, said more than
    the run allows, went silent or met the plan's limit."""


class ClaudeCodeMissing(ClaudeCodeError):
    """The ``claude`` program a run on the owner's Claude plan needs (item 1013) is not installed, or not signed in."""


class ClaudeCodeBroke(ClaudeCodeError):
    """A run's Claude Code session broke off: it failed, ended or stopped reading before it answered, or went silent
    (item 1206: a passing failure, which a schedule's task is tried again after)."""


class ClaudeCodeCut(ClaudeCodeBroke):
    """A run's Claude Code program ended before its result with nobody ending it: its output closed or its input broke
    while the run still waited for it (item 1580). Killed from outside, crashed or exited by itself, it is a passing
    failure as any :class:`ClaudeCodeBroke` is; the run's context says how it ended (``returncode``, ``signal``,
    ``stderr``, ``inited``, ``steps``, ``silent_s``), and the run goes on in place when that is safe (item 1581)."""


class ClaudeCodeRefused(ClaudeCodeError):
    """The model's provider declined a run's message (item 1761): Anthropic's safeguards flagged it, or it was said to
    break the usage policy. Asked the same again on the same model, it is declined again, so it lasts
    (:func:`failure_kind`): a schedule does not try its task once more, and the message says to change the model or the
    task."""


class ClaudeCodeRenewalFailed(ClaudeCodeBroke):
    """The note that starts a chat's long Claude Code session anew could not be written (item 2474), after the tries
    with a wait between them: the run does not start rather than resume the long session or start one with less of the
    chat. A passing failure, as any :class:`ClaudeCodeBroke` is."""


class ClaudeCodeBrokenVersion(ClaudeCodeError):
    """The installed ``claude`` program is a version Dot is known not to work with (item 1673): a run on it is refused,
    saying which version and what to install."""


class ClaudePlanLimitError(ClaudeCodeError):
    """The owner's Claude plan's usage limit stopped a run (item 1206). ``resets_at`` is when the plan's window resets,
    in epoch seconds, ``None`` when the plan did not say; it is in the context too, which the run's end keeps."""

    def __init__(self, message: str, resets_at: float | None, context: Mapping[str, JsonValue]) -> None:
        super().__init__(message, {**context, "resets_at": resets_at})
        self.resets_at: float | None = resets_at


class SkillError(DotError):
    """A skill folder does not follow the Agent Skills layout, so it is left out."""


class PluginError(DotError):
    """A plugin folder does not follow the Claude Code plugin layout, so it is left out."""


class GalleryError(DotError):
    """A plugin of the gallery cannot be installed: it is there already, or its archive cannot be downloaded or
    unpacked, or its files are not the ones pinned (item 542)."""


class ArchiveRefused(GalleryError):
    """The archive of a plugin's commit will not be handed over however often it is asked for: it is larger than the
    limit, GitHub answers that the commit or repository is not there, or a member breaks the archive caps (item 3678).
    A timeout or a 5xx is a plain GalleryError that a later night tries again (item 1304)."""


class ElsewhereError(DotError):
    """A skill or an MCP server that another agent of the Mac set up cannot be added to Dot, or removed from it, as
    asked: it is not there, Dot has it already, its name is taken, or Dot cannot use it as it is written."""


class PrecheckError(DotError):
    """A schedule's or watcher's check (item 1855) could not say whether to wake: it is not there or not executable,
    it failed, ran past its time, or its last line is not the contract's. Never taken as "nothing to wake for"."""


class PricingError(DotError):
    """The price list of the models (item 1856) could not be fetched or read: its address, the status and the start of
    the answer are in the context."""


class LostPricesError(PricingError):
    """A price list came whole by its form but lost most of a provider's prices since the last one."""


class StoreError(DotError):
    """The persistent store rejected an operation."""


class DiskSpaceError(StoreError):
    """A large write (a copy of the database, an uploaded file) was refused before it began: it would have left the
    disk below ``[store] min_free_gb`` free (item 1938)."""


class NotFoundError(StoreError):
    """The thread, run, approval, note, schedule or terminal session asked for does not exist."""


class UnreadableRowError(StoreError):
    """A row the store holds does not decode (text that is not UTF-8, or JSON that is broken): the context names the
    record and the error (items 3682 and 3793)."""


class InvalidValueError(StoreError):
    """A value handed to the store cannot be kept as it is, such as an empty or oversized note."""


class RunConflict(DotError):
    """A run cannot be started, steered or stopped, an approval decided, a lesson of a run saved or dismissed, the file
    changes of a run taken back, a chat deleted, or a change a run
    proposed for a note taken or dropped, in the state it is in."""


class RestartingError(RunConflict):
    """A run was not admitted because Dot is restarting (item 3439): the caller may send it again once Dot answers.
    Its context always carries ``code`` ``restarting`` and ``retry`` true, whatever the caller adds."""

    def __init__(self, message: str, context: Mapping[str, JsonValue] | None = None) -> None:
        super().__init__(message, {**(context or {}), "code": "restarting", "retry": True})


class StartStopped(RunConflict):
    """A run did not start because the owner stopped its chat or everything while it was being started (item 3722). A
    caller that queues a message a busy chat refused does not queue one a stop refused."""


class HopLimitReached(RunConflict):
    """A hand-off from one agent to another was not made: it is further from the message of a person, a schedule or a
    watcher than ``[agent] max_hops`` allows (item 1741). The owner has a card for it; the run it came from goes on."""


class SavedOutputConflict(DotError):
    """A saved output was changed since the caller read it: a restore named a current revision that is no longer the
    current one (item 2858)."""


class RegistrationOutrun(DotError):
    """A phone's device post reached the Mac after a later one of the same phone (item 3725): it changes nothing."""


class UndoError(DotError):
    """The journal of a run's file changes cannot be written or read, or a change cannot be taken back."""


class EvalError(DotError):
    """An eval task or its reference solution is wrong, or the harness could not run it."""


class ServiceError(DotError):
    """The daemon does not answer, or its launchd job cannot be installed, removed or inspected."""


class SignInError(DotError):
    """An official sign-in of Google or Microsoft could not be made or used (item 422): its client is not set, the
    provider refused, its tokens cannot be read or refreshed, or the Keychain did not answer."""


class TokenPiecesLeftError(SignInError):
    """A sign-out removed the Keychain item that names an account's tokens, so they can no longer be read, but some of
    their pieces are still in the Keychain (item 2506): signing out again removes them."""


class PhoneRefused(DotError):
    """What a phone's key may not do (item 678): show a secret, connect an account or a password manager, or widen for
    good what runs may do without asking, which would outlast the phone's removal."""


class TooManyRequests(DotError):
    """A phone asked more often than a route lets it (item 2054): changing the API keys, or asking a provider's check.
    The context names ``retry_after_s``, the seconds until it may ask again."""


class PhoneOnly(DotError):
    """What only a paired phone's own key asks (item 997): registering its app for APNs pushes."""


class PhoneRemovalFailed(DotError):
    """A step of removing a phone failed (item 3658). The other steps ran, and removing it again runs all of them."""


class VaultRefused(DotError):
    """Dot's vault shows a secret to this Mac's own page alone (item 621): a request that came another way, a phone's
    over Tailscale, is refused."""


class AccountApiError(DotError):
    """A call to the mail or the calendar of an account signed in failed (item 424): Gmail's, Google Calendar's or
    Microsoft Graph's API refused it, could not be reached, or answered with what Dot does not read."""


class PhoneSetupError(DotError):
    """What a phone needs to reach Dot away from home could not be set up (item 271): Tailscale is missing, not running
    or refused to serve, or the Mac cannot be kept awake."""


class NotDotsPortError(PhoneSetupError):
    """Tailscale was asked to present a port where this Dot daemon does not answer its health check (item 2975): nothing
    listens there, or another program does. The context names the ``port`` and what was found there."""


class ChannelError(DotError):
    """A channel of the owner's messaging apps (iMessage; item 572) could not be set up or used: a handle that is not
    one, a code that is wrong, Messages refusing or not answering."""


class ChannelNotSent(ChannelError):
    """A message of a channel that surely did not go, so that sending it again cannot make it go twice (item 3880)."""


class VoiceError(DotError):
    """This Mac could not write down what the owner said (items 626, 969). The message is for the owner, in plain words,
    and says what to do; ``context["code"]`` is what a page tells it by: ``unavailable`` (this Mac cannot write down),
    ``unsupported-language``, ``busy`` (two other recordings are being written down), ``too-long``, ``timeout`` or
    ``failed``."""


class TalkError(DotError):
    """Talk to Dot cannot start (item 2652). The message says what to do; ``context["code"]`` is what a page tells it
    by: ``off`` (the owner's switch), ``unavailable`` (Cadence is not on this Mac: an Intel Mac), ``missing_key`` (no
    Google AI Studio key), ``unsafe_environment`` (the daemon's environment names a Smart Turn model of its own) or
    ``talking`` (a session is already open)."""


class UpdateError(DotError):
    """A check of the programs Dot keeps up to date (item 2488) could not be made: a registry failed or answered in a
    shape Dot does not read, or the state the last check left cannot be read."""


class RepairError(DotError):
    """A command of git or of GitHub's CLI, or a session of Claude Code that Dot runs on its own (the pull request
    reviewer, the check after an update), could not go on."""


# How a failure that ended a run fares with time (item 1206): ``passing`` may not happen again (a broken connection, a
# provider's 429 or 5xx, a payload out of form, a Claude Code session that broke off), ``plan_limit`` passes at the
# Claude plan's reset, and ``lasting`` needs a change (a key, credits, a setting, the task itself).
type FailureKind = Literal["passing", "plan_limit", "lasting"]

_PASSING_STATUS: int = 500


def failure_kind(error: DotError) -> FailureKind:
    """How ``error``, which ended a run, fares with time (:data:`FailureKind`)."""
    if isinstance(error, ClaudePlanLimitError):
        return "plan_limit"
    if isinstance(error, ProviderTransportError | ProviderRunnerError | ProviderRateLimitError | ProviderProtocolError):
        return "passing"
    if isinstance(error, ClaudeCodeBroke):
        return "passing"
    if isinstance(error, ProviderAuthError | ProviderAccessError | ProviderQuotaError):
        return "lasting"
    if isinstance(error, ProviderHttpError) and error.status >= _PASSING_STATUS:
        return "passing"
    return "lasting"
