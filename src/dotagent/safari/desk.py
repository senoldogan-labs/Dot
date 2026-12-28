"""The owner's Safari, reached through AppleScript (item 1959): which tab a chat works in, opening an address there, and
the page script run in that tab with ``do JavaScript``. Safari's own windows, its signed-in sites and its AutoFill are
the owner's: Dot drives the tab they are in and never another session.

Safari gives a tab no id, only a place among its window's tabs, which shifts when one beside it closes. So Dot opens its
pages in a window of its own (item 4093) and leaves a mark in the tab: in the page's document, and in what the site
keeps for that tab alone. The page script does nothing in a page without the mark and says only that it is another
one. A tab that went to another site has no mark there: it is followed in Dot's own window alone, while that has one
tab, right after a step of Dot's. In any other case the tab is lost and said to be: the one that stands in its place
may be the owner's bank.

Two settings are the owner's to turn on once, never Dot's: macOS's Automation permission for Dot to send Apple events to
Safari, and Safari's "Allow JavaScript from Apple Events" (Safari › Settings… › Developer, shown once "Show features for
web developers" is ticked under Safari › Settings… › Advanced). Without either, a call says which and where, and nothing
is changed.
"""

import asyncio
import json
import math
import re
import secrets
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, replace

from pydantic import BaseModel, ConfigDict, ValidationError

from dotagent.browser.payment_guard import PAYMENT_GUARD_BINDING
from dotagent.browser.types import ScriptEnd, ScriptRun
from dotagent.core.errors import DesktopError, ScriptTimedOut, ToolExecutionError
from dotagent.core.logs import get_logger
from dotagent.core.types import JsonObject
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.desktop.script import run_osascript
from dotagent.safari.eval_script import SLOT, start_source
from dotagent.safari.page_script import page_command
from dotagent.safari.types import (
    GuardReply,
    PageRead,
    PageReply,
    PlaceReply,
    PollReply,
    ReadReply,
    ScriptReport,
    StepAnswer,
    StepReply,
    TabPin,
)

_log = get_logger(__name__)

# How long one call of osascript to Safari may take: a page's script runs at once, and Safari answers within a second
# unless a dialog of its own holds it.
_CALL_TIMEOUT_S: float = 20.0
# The chats whose tab Dot keeps in mind: the oldest is forgotten past this, and its next step reads the front tab.
_KEPT_CHATS: int = 64
# How often a wait reads the tab, and how long a step's page is given to settle once it acted.
_POLL_S: float = 0.25
_SETTLE_S: float = 3.0
_LOAD_S: float = 20.0
# How long after Dot acted in a tab, or opened it, another address in its place is taken for what the act led to.
_FOLLOW_S: float = 30.0
# How long after a chat last looked at its tab the tab is still its own: another chat may have it then.
_AT_WORK_S: float = 15 * 60.0
# The error numbers osascript gives that are not the page script's setting.
_NOT_RUNNING: int = -600
_NOT_ALLOWED: int = -1743
# What Safari 26 answers ``do JavaScript`` while "Allow JavaScript from Apple Events" is off, measured on the owner's
# Mac on 2026-11-26: "Error: You must enable 'Allow JavaScript from Apple Events' in the Developer section of Safari
# Settings to use 'do JavaScript'. (8)", in English whatever the Mac's language.
_JAVASCRIPT_OFF: int = 8
_JAVASCRIPT_OFF_WORDS: str = "Allow JavaScript from Apple Events"
# Random bytes of the name a script's run is asked after by.
_CALL_BYTES: int = 8
# What is said in place of a value read from a page that holds a secret field by the time it is asked for.
_WITHHELD: str = "the page holds a password, one-time-code or card field now, so the script's value is withheld"
_GONE: str = "the page went to another address"
# How many times a look follows a tab that went to another page before it gives up.
_MOVES: int = 3
_MARK_BYTES: int = 8
# Whether Dot may read and act on a page of Safari, by its address: ``None`` when it may, else why not (Dot's own
# interface, a blocked host, a host outside ``[browser] allowed_hosts``: the rule of Dot's Chrome).
type PageRule = Callable[[str], str | None]
# The error number at the end of osascript's message.
_ERROR_NUMBER: re.Pattern[str] = re.compile(r"\((-?\d{1,6})\)\s*$")

# What is said of a page Dot does not read, whichever rule it falls under.
_NOT_READ: str = (
    "Dot does not read or act on the page of this Safari tab: it is Dot's own interface, a host that is blocked or not "
    "among the allowed ones, or no web page. Open another with safari_open"
)
_LOST: str = (
    "this chat's Safari tab is closed, or Dot cannot tell it from another any more (tabs were closed or moved, or it "
    "went to another site). Open the page with safari_open; safari_read with front_tab reads the tab the owner has in "
    "front, only where that is the page they mean"
)
_NO_ANSWER: str = (
    "the page gave no answer to Dot's script: its own script stood in the way, or it went away meanwhile. A step may "
    "have been done: look at the page before you do it again"
)
# What the owner turns on, once, for Dot to read and act in Safari's pages; Dot never turns it on itself.
JAVASCRIPT_SETTING: str = (
    "Safari did not run Dot's script in the page. The owner turns this on once (Dot never does): in Safari, "
    "Settings… › Advanced › tick “Show features for web developers”, then Settings… › Developer › tick “Allow "
    "JavaScript from Apple Events”. Tell the owner exactly that, in one line, and until then drive Safari with "
    "desktop_act and desktop_snapshot, or Dot's Chrome with browser_open."
)


class SafariNotSent(ToolExecutionError):
    """The call ended before anything went to the chat's page: nothing was done there."""


class SettingOff(ToolExecutionError):
    """macOS or Safari does not let Dot in: a setting of the owner's is off, and every call would say so again."""


# The script that reaches Safari: ``front`` names the tab a chat starts in; ``open`` loads an address in the tab Dot
# opened for the chat, else in a new window, never over a tab of the owner's; ``js`` runs the page script it is given in
# the tab that shows the address Dot last saw in the chat's. All but the operation's name comes on the standard input:
# an address may hold a token, and every program of this Mac reads the arguments of another.
_SAFARI: str = """
function run(argv) {
  const safari = Application("Safari");
  const op = argv[0];
  ObjC.import("Foundation");
  const data = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile;
  const asked = JSON.parse(ObjC.unwrap($.NSString.alloc.initWithDataEncoding(data, $.NSUTF8StringEncoding)));
  const args = [op, ...asked.args];
  const addresses = (w) => w.tabs.url().map((url) => String(url || ""));
  const place = (w, index) => {
    const urls = addresses(w);
    return { window: w.id(), tab: index, tabs: urls.length, url: urls[index - 1] || "" };
  };
  // Where the tab that showed the address at the index is now: there still, or at the one other place that shows it.
  const tabOf = (urls, index, address) => {
    if (urls[index - 1] === address) return index;
    const at = urls.indexOf(address);
    return at >= 0 && at === urls.lastIndexOf(address) ? at + 1 : 0;
  };
  const windowOf = (id) => {
    if (!id) return null;
    try { const w = safari.windows.byId(Number(id)); w.id(); return w; } catch (error) { return null; }
  };
  const frontWindow = () => {
    for (const w of safari.windows()) {
      try { w.currentTab(); return w; } catch (error) { continue; }
    }
    return null;
  };
  if (op === "front") {
    if (!safari.running()) return JSON.stringify({ running: false });
    const w = frontWindow();
    return JSON.stringify(w ? place(w, w.currentTab().index()) : { running: true });
  }
  if (op === "open") {
    const url = args[1];
    const own = windowOf(args[2]);
    const index = own ? tabOf(addresses(own), Number(args[3]), args[4]) : 0;
    if (index) {
      own.tabs[index - 1].url = url;
      return JSON.stringify(place(own, index));
    }
    // The window that was not there before, not the front one: the owner may bring another to the front meanwhile.
    const before = safari.windows.id();
    safari.Document().make();
    const fresh = safari.windows().filter((w) => {
      try { return !before.includes(w.id()) && w.currentTab().index() > 0; } catch (error) { return false; }
    });
    // Two new ones: the owner opened theirs in the same moment, and which is which is not to be told.
    if (fresh.length !== 1) return JSON.stringify({ running: true });
    const made = fresh[0];
    const at = made.currentTab().index();
    made.tabs[at - 1].url = url;
    for (let tries = 0; tries < 50 && !/^https?:/i.test(place(made, at).url); tries += 1) delay(0.1);
    return JSON.stringify(place(made, at));
  }
  if (op === "js") {
    const w = windowOf(args[1]);
    if (!w) return JSON.stringify({ gone: true });
    const index = tabOf(addresses(w), Number(args[2]), args[3]);
    if (!index) return JSON.stringify(Object.assign(place(w, Number(args[2])), { moved: true }));
    const out = safari.doJavaScript(asked.script, { in: w.tabs[index - 1] });
    const said = { url: args[3], out: out === undefined || out === null ? "" : String(out) };
    return JSON.stringify(Object.assign(place(w, index), said));
  }
  return JSON.stringify({ unknown: op });
}
"""


class _Answer(BaseModel):
    """Safari's answer to the script above, before the page's own answer inside it is read."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    running: bool = True
    window: int | None = None
    tab: int | None = None
    tabs: int = 1
    url: str = ""
    gone: bool = False
    moved: bool = False
    out: str | None = None


# What a script's results hide from then on: each ``document.cookie`` the page gave.
type KeepCookies = Callable[[tuple[str, ...]], None]


@dataclass(frozen=True)
class _Chat:
    """What Dot keeps of a chat's Safari: the tab it works in, the latest read of that tab, and when Dot last did
    something in it and when it last had to do with it at all (monotonic seconds)."""

    pin: TabPin
    read: PageRead | None
    acted: float
    seen: float = -math.inf

    def leads_to(self, answer: _Answer) -> bool:
        """Whether the page without a mark that ``answer`` found in the tab's place is where the tab went, and no other
        tab: the window is Dot's own and has that one tab, as it had, and Dot did something there a moment ago."""
        own: bool = self.pin.opened and self.pin.tabs == answer.tabs == 1
        return own and time.monotonic() - self.acted < _FOLLOW_S


class SafariDesk:
    """The owner's Safari, one tab per chat. Not safe for two calls of one chat at once; the tools that use it are not
    run in parallel."""

    def __init__(self, owner_hold: RemoteHold | None = None) -> None:
        self._chats: OrderedDict[str, _Chat] = OrderedDict()
        # The chats whose tab is gone, or can be told from no other any more: a read of theirs takes no other tab.
        self._lost: OrderedDict[str, None] = OrderedDict()
        # One open at a time: each tells its new window by its being the only one.
        self._opening: asyncio.Lock = asyncio.Lock()
        # The hold of the owner's own hand on the Mac (from the phone): an open and a step wait as browser_act
        # waits, since Safari comes to the front for them; a read never brings it forward and takes no hold.
        self._owner_hold: RemoteHold | None = owner_hold

    def last_read(self, thread_id: str) -> PageRead | None:
        """The chat's latest read of its tab, which a batch is judged by before it runs."""
        chat: _Chat | None = self._chats.get(thread_id)
        return None if chat is None else chat.read

    def pinned(self, thread_id: str) -> TabPin | None:
        chat: _Chat | None = self._chats.get(thread_id)
        return None if chat is None else chat.pin

    def keep_read(self, thread_id: str, pin: TabPin, read: PageRead) -> None:
        """Keep ``read`` as the chat's latest read of the tab ``pin``, which its next batch is judged by."""
        chat: _Chat | None = self._chats.get(thread_id)
        self._keep(thread_id, _Chat(pin=pin, read=read, acted=-math.inf if chat is None else chat.acted))

    def _keep(self, thread_id: str, chat: _Chat) -> None:
        self._lost.pop(thread_id, None)
        self._chats[thread_id] = replace(chat, seen=time.monotonic())
        self._chats.move_to_end(thread_id)
        while len(self._chats) > _KEPT_CHATS:
            self._chats.popitem(last=False)

    def _lose(self, thread_id: str) -> None:
        self._chats.pop(thread_id, None)
        self._lost[thread_id] = None
        while len(self._lost) > _KEPT_CHATS:
            self._lost.popitem(last=False)

    def leave(self, thread_id: str) -> None:
        """Let go of the chat's tab: its next read takes the tab the owner has in front."""
        self._chats.pop(thread_id, None)
        self._lost.pop(thread_id, None)

    async def _call(self, argv: tuple[str, ...], script: str | None = None, hold: bool = False) -> _Answer:
        op, *args = argv
        try:
            said: str = await run_osascript(
                "JavaScript",
                _SAFARI,
                (op,),
                (),
                _CALL_TIMEOUT_S,
                None,
                ("Safari",),
                owner_hold=self._owner_hold if hold else None,
                given=json.dumps({"args": args, "script": script or ""}),
            )
        except DesktopError as error:
            raise explained(error, op) from error
        try:
            return _Answer.model_validate_json(said)
        except ValidationError as error:
            raise ToolExecutionError("Safari's answer could not be read", {"op": op}) from error

    async def in_front(self) -> str:
        """The address of the tab the owner has in front, "" when Safari shows none: no script runs in it."""
        answer: _Answer = await self._call(("front",))
        return answer.url if answer.running else ""

    async def front(self, thread_id: str) -> TabPin:
        """The chat's tab: the one it worked in, else the front window's current tab, which it keeps from now on. A chat
        that lost its tab is not given another: the one in front may be the owner's bank."""
        chat: _Chat | None = self._chats.get(thread_id)
        if chat is not None:
            self._keep(thread_id, chat)
            return chat.pin
        if thread_id in self._lost:
            raise SafariNotSent(_LOST, {})
        answer: _Answer = await self._call(("front",))
        if not answer.running:
            raise ToolExecutionError("Safari is not running: open a page with safari_open first", {})
        if answer.window is None or answer.tab is None:
            raise ToolExecutionError("Safari has no window: open a page with safari_open first", {})
        for other, theirs in tuple(self._chats.items()):
            same: bool = theirs.pin.opened or theirs.pin.tab == answer.tab or theirs.pin.url == answer.url
            if theirs.pin.window != answer.window or not same:
                continue
            if time.monotonic() - theirs.seen < _AT_WORK_S:
                raise ToolExecutionError(
                    "another chat of Dot's works in the Safari tab in front: open the page you need with safari_open",
                    {},
                )
            # That chat has long been done with it.
            self._lose(other)
        pin = TabPin(window=answer.window, tab=answer.tab, tabs=answer.tabs, url=answer.url, mark=_new_mark())
        self._keep(thread_id, _Chat(pin=pin, read=None, acted=-math.inf))
        return pin

    async def open(self, thread_id: str, url: str, new_window: bool, rule: PageRule) -> TabPin:
        """Load ``url`` (an address the rules let Dot open) and keep its tab for the chat: the one in the window Dot
        opened for the chat before; otherwise, and with ``new_window``, one in a new window. A tab the owner had open
        (the front tab a read started in) is never loaded over, nor one of theirs that took the place of Dot's: the mark
        is looked for first."""
        own: tuple[str, str, str] = ("", "", "")
        if not new_window and (pin := await self._own_tab(thread_id, rule)) is not None:
            own = (str(pin.window), str(pin.tab), pin.url)
        async with self._opening:
            answer: _Answer = await self._call(("open", url, *own), hold=True)
        if answer.window is None or answer.tab is None:
            raise ToolExecutionError("Safari did not say which window it opened: try safari_open again", {})
        opened: TabPin = TabPin(
            window=answer.window, tab=answer.tab, tabs=answer.tabs, url=url, opened=True, mark=_new_mark()
        )
        self._keep(thread_id, _Chat(pin=opened, read=None, acted=time.monotonic()))
        await self._loaded(thread_id, url, rule)
        return self.pinned(thread_id) or opened

    async def _own_tab(self, thread_id: str, rule: PageRule) -> TabPin | None:
        """The tab Dot opened for the chat while it still is the one, ``None`` when there is none."""
        pin: TabPin | None = self.pinned(thread_id)
        if pin is None or not pin.opened:
            return None
        try:
            await self._where(thread_id, 0, rule)
        except SettingOff:
            raise
        except ToolExecutionError:
            return None
        return self.pinned(thread_id)

    def _readable(self, thread_id: str, pin: TabPin, url: str, rule: PageRule) -> None:
        """Refuse a page whose address ``rule`` does not let Dot read, before any script goes to it. What is said holds
        nothing of the address: it stands outside the fence, and an address may be a sentence."""
        if url and rule(url) is None:
            return
        if pin.marked and not pin.opened:
            # The tab the chat had read is closed, or shows what Dot may not read: it is given no other in its place.
            self._lose(thread_id)
        elif not pin.opened:
            # A tab of the owner's that Dot may not read is not the chat's: they may bring another to the front.
            self._chats.pop(thread_id, None)
        raise SafariNotSent(_NOT_READ, {})

    async def _run(
        self, pin: TabPin, address: str, command: JsonObject, follow: bool, hold: bool
    ) -> tuple[_Answer, PageReply]:
        """Safari's answer to ``command`` in the tab of ``pin`` that shows ``address``, and the start of the page's own.
        ``follow`` leaves the mark there whatever document the tab shows, for a tab that is known to be the chat's."""
        marked: JsonObject = {**command, "tab": pin.mark, "follow": follow} if pin.mark else command
        argv: tuple[str, ...] = ("js", str(pin.window), str(pin.tab), address)
        answer: _Answer = await self._call(argv, page_command(marked), hold=hold)
        if answer.gone or answer.moved:
            return answer, PageReply(ok=False)
        if not answer.out:
            # Safari says so itself where its setting is off. A page that answers nothing broke the script, or went
            # away under it, and a step may have been done by then.
            raise ToolExecutionError(_NO_ANSWER, {})
        return answer, parsed(PageReply, answer.out)

    async def _page(
        self, thread_id: str, command: JsonObject, rule: PageRule, strict: bool, hold: bool = False
    ) -> tuple[str, str]:
        """The page script's answer to ``command`` in the chat's tab, and the address Safari gave for the tab. The
        script runs only in a page whose address ``rule`` lets Dot read: Dot's own interface and a blocked host are
        never read nor acted on, as in Chrome, since the owner may be signed in there and a run could answer its own
        questions. ``strict`` (a step) runs it only where Dot last read. A look follows the tab to another address: in
        the same document or on the same site its mark says that it is the one, and elsewhere only
        :meth:`_Chat.leads_to`."""
        pin: TabPin = await self.front(thread_id)
        address: str = pin.url
        follow: bool = not pin.marked
        for _attempt in range(_MOVES):
            self._readable(thread_id, pin, address, rule)
            answer, reply = await self._run(pin, address, command, follow, hold)
            if answer.gone:
                self._lose(thread_id)
                raise SafariNotSent(_LOST, {})
            if strict and (answer.moved or reply.other):
                raise SafariNotSent(
                    "the Safari tab shows another page than the one you last read: safari_read it again before acting",
                    {},
                )
            if answer.moved:
                address, follow = answer.url, False
                continue
            if reply.other and not pin.marked and not pin.opened:
                self._chats.pop(thread_id, None)
                raise SafariNotSent("the page in front of Safari was just changing: read it again", {})
            chat: _Chat = self._chats[thread_id]
            if reply.other and chat.leads_to(answer):
                follow = True
                continue
            if reply.other:
                self._lose(thread_id)
                raise SafariNotSent(_LOST, {})
            place: JsonObject = {"url": answer.url, "tab": answer.tab or pin.tab, "tabs": answer.tabs, "marked": True}
            self._keep(thread_id, replace(chat, pin=pin.model_copy(update=place)))
            return answer.out or "", answer.url
        raise SafariNotSent("the Safari tab kept going to other pages: read it again", {})

    async def read(self, thread_id: str, limit: int, text_chars: int, rule: PageRule) -> PageRead:
        """The elements and the visible text of the chat's tab, kept as the read its next batch is judged by."""
        command: JsonObject = {"op": "read", "limit": limit, "text_chars": text_chars}
        started: TabPin = await self.front(thread_id)
        if not started.marked and not started.opened:
            # The tab in front, and no other that took its place in the moment between.
            command["at"] = started.url
        said, address = await self._page(thread_id, command, rule, False)
        reply: ReadReply = parsed(ReadReply, said)
        if not reply.ok or reply.page is None:
            raise ToolExecutionError("the page did not let Dot read it: its own script stood in the way", {})
        _own_address_allowed(reply.page.url, rule)
        pin: TabPin = await self.front(thread_id)
        self.keep_read(thread_id, pin.model_copy(update={"url": address}), reply.page)
        return reply.page

    async def step(self, thread_id: str, command: JsonObject, rule: PageRule) -> StepAnswer:
        """One step of a batch in the chat's tab, which still shows the page it was read on. The read's own address
        goes with the step, and the page script checks the document against it before anything is done: the tab's
        address alone does not say which document is in it while a page loads over another."""
        read: PageRead | None = self.last_read(thread_id)
        guarded: JsonObject = {**command, "url": read.url} if read is not None else command
        try:
            command_of_step: JsonObject = {"op": "step", "step": guarded, "tally": PAYMENT_GUARD_BINDING}
            said, _ = await self._page(thread_id, command_of_step, rule, True, hold=True)
            reply: StepReply = parsed(StepReply, said)
        except SafariNotSent:
            raise
        except ToolExecutionError:
            # It may have gone, and the page with it.
            self._did(thread_id)
            raise
        if not reply.ok or reply.step is None or reply.step.done:
            self._did(thread_id)
        if not reply.ok or reply.step is None:
            raise ToolExecutionError("the page did not take the step: its own script stood in the way", {})
        return reply.step

    async def evaluate(
        self,
        thread_id: str,
        script: str,
        timeout_s: float,
        hide_secrets: bool,
        rule: PageRule,
        asked_page: Callable[[str], bool],
        keep: KeepCookies,
    ) -> ScriptRun:
        """Run ``script`` in the chat's tab, behind the payment guard, and wait at most ``timeout_s`` for its value
        (item 4377): only in the document Dot last read there, at an address ``asked_page`` says the call was judged
        for. With ``hide_secrets`` it is refused on a page that holds a password, code or card field. The cookies a
        script there can read are given to ``keep`` as soon as they are known, before the script runs, so that they
        stay hidden however the call ends. A script still running when the wait ends goes on in the page."""
        pin: TabPin = await self.front(thread_id)
        if not asked_page(pin.url):
            raise SafariNotSent("the Safari tab went to another page than the one the script was judged for", {})
        call: str = secrets.token_hex(_CALL_BYTES)
        guard: GuardReply = await self._guarded(thread_id, call, hide_secrets, rule)
        keep(guard.cookies)
        started: float = time.monotonic()
        report: ScriptReport = await self._start(thread_id, call, script)
        keep(report.cookies)
        asked: JsonObject = {"op": "poll", "call": call, "slot": SLOT, "hide_secrets": hide_secrets}
        surprise: str | None = None
        withheld: bool = False
        while True:
            # A script that ended is looked at once more: a press it put off is stopped and counted by then, a page it
            # left for shows, and so does a secret field it brought up.
            ended: bool = report.state != "running"
            if not ended and time.monotonic() >= started + timeout_s:
                break
            await asyncio.sleep(_POLL_S)
            try:
                said, _ = await self._page(thread_id, asked, rule, False)
            except SafariNotSent as error:
                surprise = error.message
                break
            reply: PollReply = parsed(PollReply, said)
            withheld = withheld or reply.secret
            if reply.run is None:
                surprise = _GONE
                break
            report = reply.run
            keep(report.cookies)
            if ended:
                break
        end: ScriptEnd = (
            report.state if report.state != "running" else ("navigated" if surprise is not None else "timeout")
        )
        now: TabPin | None = self.pinned(thread_id)
        return ScriptRun(
            end=end,
            text=report.text if end in ("value", "error") and not withheld else "",
            url=pin.url if now is None else now.url,
            surprise=_WITHHELD if withheld else surprise,
            seconds=time.monotonic() - started,
            cut=report.cut,
            stopped_presses=report.stopped,
            opened_presses=report.opened,
        )

    async def _guarded(self, thread_id: str, call: str, hide_secrets: bool, rule: PageRule) -> GuardReply:
        """Put the payment guard into the chat's document for the run ``call``; refused where no script may run."""
        command: JsonObject = {"op": "guard", "call": call, "hide_secrets": hide_secrets}
        said, _ = await self._page(thread_id, command, rule, True, hold=True)
        guard: GuardReply = parsed(GuardReply, said)
        if not guard.ok:
            raise SafariNotSent("Dot's payment guard could not be put into the page, so no script ran in it", {})
        _own_address_allowed(guard.url, rule)
        if guard.reached:
            raise SafariNotSent(
                "this tab was opened by another page, which a script could reach and press Pay in: open the page with "
                "safari_open and run the script there",
                {},
            )
        if guard.secret:
            raise SafariNotSent(
                "a script stays off a page that holds a password, one-time-code or card field: it could read what the "
                "field holds, a value Safari's AutoFill put there too. Use safari_read and safari_act, which hide such "
                "values",
                {},
            )
        return guard

    async def _start(self, thread_id: str, call: str, script: str) -> ScriptReport:
        """Send ``script`` to the document the guard of the run ``call`` is in, and how its run stands."""
        pin: TabPin = await self.front(thread_id)
        argv: tuple[str, ...] = ("js", str(pin.window), str(pin.tab), pin.url)
        try:
            answer: _Answer = await self._call(argv, start_source(call, script), hold=True)
        finally:
            # It may have gone, and the page with it.
            self._did(thread_id)
        if answer.gone or answer.moved:
            raise SafariNotSent("the tab changed before the script could run, so none of it ran: read it again", {})
        if not answer.out:
            raise ToolExecutionError(
                "Safari gave nothing back: most likely the script has a syntax error (give one expression or one "
                "function), else the page went away. Look at the page before you run it again",
                {},
            )
        return parsed(ScriptReport, answer.out)

    def _did(self, thread_id: str) -> None:
        """Note that Dot did something in the chat's tab now, which may take it to another page."""
        if (chat := self._chats.get(thread_id)) is not None:
            self._keep(thread_id, replace(chat, acted=time.monotonic()))

    async def _where(self, thread_id: str, text_chars: int, rule: PageRule, wanted: str = "") -> tuple[PlaceReply, str]:
        command: JsonObject = {"op": "where", "text_chars": text_chars, "wanted": wanted}
        said, address = await self._page(thread_id, command, rule, False)
        reply: PlaceReply = parsed(PlaceReply, said)
        if not reply.ok:
            raise ToolExecutionError("the page did not say where it is: its own script stood in the way", {})
        _own_address_allowed(reply.url, rule)
        return reply, address

    async def place(self, thread_id: str, text_chars: int, rule: PageRule) -> PlaceReply:
        """Where the chat's tab is now: its document's address, whether it loaded, the start of its text."""
        reply, _ = await self._where(thread_id, text_chars, rule)
        return reply

    async def _loaded(self, thread_id: str, url: str, rule: PageRule) -> None:
        """Wait until the chat's tab shows the document of the address Safari gives for it (not the one it showed
        before the load) and that document finished loading, at most :data:`_LOAD_S`; a page that never finishes is
        read as it stands."""
        ends: float = time.monotonic() + _LOAD_S
        while time.monotonic() < ends:
            place, address = await self._where(thread_id, 0, rule)
            if place.ready == "complete" and _without_fragment(place.url) == _without_fragment(address):
                return
            await asyncio.sleep(_POLL_S)
        _log.info("safari_page_still_loading", url=url[:200], waited_s=_LOAD_S)

    async def settle(self, thread_id: str, text_chars: int, rule: PageRule) -> PlaceReply:
        """Wait for the tab to settle after a step: a page that loads is waited for, one whose address and text stay
        as they were for two reads in a row is taken as it is, at most :data:`_SETTLE_S`."""
        ends: float = time.monotonic() + _SETTLE_S
        before: PlaceReply = await self.place(thread_id, text_chars, rule)
        while time.monotonic() < ends:
            await asyncio.sleep(_POLL_S)
            now: PlaceReply = await self.place(thread_id, text_chars, rule)
            if now.ready == "complete" and (now.url, now.text) == (before.url, before.text):
                return now
            before = now
        return before

    async def shows(self, thread_id: str, text: str, rule: PageRule) -> bool:
        """Whether ``text`` stands anywhere in the tab's visible text now, letter case and line breaks aside."""
        reply, _ = await self._where(thread_id, 0, rule, text)
        return reply.shows

    async def wait_for_text(self, thread_id: str, text: str, timeout_s: float, rule: PageRule) -> bool:
        """Whether ``text`` shows in the tab within ``timeout_s`` (:meth:`shows`)."""
        ends: float = time.monotonic() + timeout_s
        while not await self.shows(thread_id, text, rule):
            if time.monotonic() >= ends:
                return False
            await asyncio.sleep(_POLL_S)
        return True


def _without_fragment(url: str) -> str:
    return url.split("#", 1)[0]


def _new_mark() -> str:
    return secrets.token_hex(_MARK_BYTES)


def _own_address_allowed(url: str, rule: PageRule) -> None:
    """Refuse what a document says of itself when its own address is one Dot does not read: the tab's address is
    judged before the script runs, and a document still loading may be the one the tab showed before."""
    if rule(url) is not None:
        raise ToolExecutionError(_NOT_READ, {})


def parsed[Reply: BaseModel](model: type[Reply], said: str) -> Reply:
    """The page script's answer as ``model``; one that is not (a page that broke the script) is an error."""
    try:
        return model.model_validate(json.loads(said))
    except (ValueError, ValidationError, RecursionError) as error:
        # What the page answered is its own words: it is not repeated to the run, which reads errors unfenced.
        raise ToolExecutionError("the page answered Dot's script with something it could not read", {}) from error


def explained(error: DesktopError, op: str) -> ToolExecutionError:
    """What a failed call to Safari means for the run: no answer in time, Dot not allowed to script Safari, Safari not
    running, or, for a page script, the setting that lets it run off. macOS writes its own messages in the owner's
    language, so the number at the end is what is read."""
    if isinstance(error, ScriptTimedOut):
        return ToolExecutionError(
            f"Safari did not answer within {_CALL_TIMEOUT_S:g} s (a dialog of its own may be open). What was asked may "
            "still have been done: look at the page before you do it again",
            {"op": op},
        )
    stderr: str = str(error.context.get("stderr", ""))
    found: re.Match[str] | None = _ERROR_NUMBER.search(stderr.strip())
    number: int | None = None if found is None else int(found.group(1))
    if number == _NOT_ALLOWED:
        return SettingOff(
            "macOS does not let Dot control Safari: the owner allows Dot under System Settings › Privacy & Security › "
            "Automation › Safari. Tell them so in one line; do not retry until then.",
            {"op": op},
        )
    if number == _NOT_RUNNING:
        return ToolExecutionError("Safari is not running: open a page with safari_open first", {"op": op})
    if op == "js" and (number == _JAVASCRIPT_OFF or _JAVASCRIPT_OFF_WORDS in stderr):
        return SettingOff(JAVASCRIPT_SETTING, {})
    # What osascript said may hold a page's words (an error a page made Dot's script throw): only its number is told.
    return ToolExecutionError("Safari refused the call", {"op": op, "error_number": number})
