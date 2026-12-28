"""The guard that keeps a page script from pressing a control that pays (item 2976).

``browser_eval`` runs JavaScript with the page's full power, and its click passes no payment's ask: the policy judges a
click of ``browser_act`` by its control's name before it happens, and a script's ``el.click()`` is no such click. So,
before the first script of a chat runs, the guard goes into every document of the chat's tabs, the ones already open
(their frames too) and every one loaded after (an init script of the tab: a frame, the next page). In Dot's own
Chrome it is an init script of the whole browser context. In the Chrome of the user (attach, item 4050) nothing of it
goes into a tab of the owner's: each tab of Dot's carries it alone, given it as it is taken in once a script has run in
the connection, its current document too. A window that a script opens there (``window.open``, ``document.open`` with
three arguments) is given it by the page that opens it, before the script has the window back, and is woken as it loads
its page: a press in the turn that opened it paid. The window opens as it was asked for whatever comes of that. The
guard stays in a document for its life, so a timer, an observer or a listener a script leaves behind meets it too.

In a document it watches the events that press a control (a click, a pointer or mouse press, a touch, a key, a form's
submit), in the capture phase of the window, before the page's own listeners. An event a page script dispatched
(``isTrusted`` false: ``el.click()``, ``dispatchEvent``, a label's forwarded click) whose path holds a control that pays
is stopped and its default cancelled, so no handler of the page sees it and no form is sent, no link followed. A submit
is always trusted, so one whose button pays is stopped unless a trusted press on a paying control came just before
(:data:`ARMED_MS`). A trusted press (``browser_act``'s click, which the policy judged and the owner approved, or the
owner's own) passes, and within :data:`ARMED_MS` after a trusted press on a paying control the page's own next press on
another paying control, or the form's submit, passes too, once (as a page may press a hidden button of its own, or send
the form, from the handler of the one shown): that press disarms the window, and a script's press on the control that
was pressed never passes, so a leftover timer cannot pay again. When it is a submit button, the send it leads to in the
same turn passes with it. A send with no submitter is judged by every submit button of its form.

The guard is against a careless script that presses a control that pays, not one that sets out to pay: that one has
``fetch`` and ``form.submit()``.

A control pays when one of its labels (``aria-label``, ``aria-labelledby``, ``title``, ``alt``, an input's value, its
text) is a call to pay as :func:`dotagent.policy.elements.label_asks_to_pay` judges one (a control's children name it as
well: the ``alt`` of an image, the title of an svg, an icon's ``aria-label``; a label is read with the Turkish dotted
İ and dotless ı written i, which the ``iu`` flags do not fold): its patterns are sent to the
page (:func:`js_source`), and the amount it needs is found by a looser pattern than
:func:`dotagent.policy.spend.find_amounts`, so the page errs towards stopping. The path is read from the event's target
up to the first control (a button, a link, a field, an element with a role, ``onclick`` or ``tabindex``), at most
:data:`_PATH_ELEMENTS` elements.

Each stopped press is told through :data:`PAYMENT_GUARD_BINDING`, so a script that tried one fails. In the Chrome of
the user there is no binding: putting one in waits on every tab of the context, a tab of the owner's with a question
up among them (measured, item 4050), so there the guard tells by a console line that begins with
:data:`PAYMENT_GUARD_TELL`, which Dot hears on its own tabs alone. A document that silenced its console before the
guard reached it is stopped untold.

What it does not see: a press inside a closed shadow root (the event reaches the window with the host as its target),
a press that never reaches the window as an event (an element taken out of the page or into a document the guard is
not in, ``form.submit()``, the page's handler or its API called directly) and a control renamed before its press. A
``document.open()`` or ``document.write()`` erases the window's listeners; the guard wraps both and puts its
listeners back as they return, so a press later in the same script meets it, though a press an inline script
makes in what was written, before the call returns, is not seen. Nor is a press a script makes in a window it opened
while that window's page still loads, when the script looks for the control more often than the guard's own watch of
the window does (every 10 ms). In the Chrome of the user, what a script does in a
window before Dot has taken it in is seen in the documents the guard above reaches and not in a frame put into one, nor
in a second page it is sent on to within those moments, nor in a window that a link or a form opened.
A script runs with the page's whole power, so one that sets out to hide a payment can; as before, a script that
calls a payment API is not read as a payment.

In the owner's Safari (``safari_eval``, item 4377) the guard is put into a page that is already loaded
(:data:`SAFARI_GUARD_INSTALLER`, :mod:`dotagent.safari.eval_script`).
"""

import json
import re
import secrets
from typing import Final

from dotagent.policy.elements import BOOKING_LABEL, FINANCIAL_ACTION, PAYING_END, PRICED_ACTION
from dotagent.policy.spend import CURRENCY_CODES, CURRENCY_SIGNS

# What a page calls to tell Dot of a press it stopped.
# Both names are new for each Dot process, so no fixed name tells Dot's browser; their shape still can, as can the
# rest of a browser driven over the DevTools protocol.
PAYMENT_GUARD_BINDING: Final[str] = f"__p{secrets.token_hex(6)}"
_GUARD_MARKER: Final[str] = f"__g{secrets.token_hex(6)}"
# What the console line of a stopped press begins with, where there is no binding (the Chrome of the user, item 4050).
PAYMENT_GUARD_TELL: Final[str] = f"__t{secrets.token_hex(6)}"
# How long after a trusted press on a paying control the page's own presses and submits pass: Chrome's transient
# user activation lasts as long.
ARMED_MS: Final[int] = 5000
# How many elements of an event's path, from its target outwards, are read for a label that pays.
_PATH_ELEMENTS: Final[int] = 8
# An element whose text is read as a label has at most this many child elements: a control's label is short, and the
# text of a large part of the page is no control's.
_LABEL_CHILDREN: Final[int] = 20
# The characters of a label that are read.
_LABEL_CHARS: Final[int] = 500

# A word's character as Python's ``\b`` sees one (``str.isalnum`` or ``_``); a JavaScript ``\b`` sees ASCII alone, so
# "şimdi öde" would have no word edge before its "ş".
_JS_WORD: Final[str] = r"[\p{L}\p{N}_]"
_JS_WORD_EDGE: Final[str] = rf"(?:(?<={_JS_WORD})(?!{_JS_WORD})|(?<!{_JS_WORD})(?={_JS_WORD}))"
_WORD_EDGE: Final[re.Pattern[str]] = re.compile(r"(?<!\\)\\b")
# What a JavaScript regular expression reads otherwise than Python's: word classes, inline flags past the start.
_UNPORTABLE: Final[re.Pattern[str]] = re.compile(r"(?<!\\)\\[wWB]|\(\?[aiLmsux]")


def js_source(pattern: re.Pattern[str]) -> str:
    """The source of a JavaScript regular expression, used with the flags ``iu``, that matches what ``pattern`` (case
    insensitive, starting with ``(?i)``) does: ``\\b`` becomes a word edge of any script. Raises :class:`ValueError` on
    a pattern that holds something it cannot carry over, so a change of the payment words cannot drift apart from the
    page's copy unseen."""
    source: str = pattern.pattern
    if not source.startswith("(?i)") or pattern.flags & ~(re.IGNORECASE | re.UNICODE):
        raise ValueError(f"the guard carries over only case-insensitive patterns: {source[:60]!r}")
    body: str = source.removeprefix("(?i)")
    if _UNPORTABLE.search(body) is not None:
        raise ValueError(f"the guard cannot carry over this pattern to JavaScript: {body[:60]!r}")
    return _WORD_EDGE.sub(lambda _: _JS_WORD_EDGE, body)


def _amount_source() -> str:
    """An amount of money as the page reads one: a currency sign or code right before or after a digit. Looser than
    :func:`dotagent.policy.spend.find_amounts`, which reads the number whole, so every label it finds an amount in has
    one here too."""
    code: str = rf"(?<!\p{{L}})(?:{CURRENCY_CODES})(?!\p{{L}})"
    return rf"(?:{CURRENCY_SIGNS}|{code})\s?\d|\d[   ]?\s?(?:{CURRENCY_SIGNS}|{code})"


_GUARD_TEMPLATE: Final[str] = """
(() => {
  const install = function install(SETTINGS, target, tellFromOpener) {
  const win = target || globalThis;
  // A document that has the guard keeps its revival under this name, a property nothing can replace (it is not
  // enumerable, but getOwnPropertyNames lists it): document.open() erases the window's listeners, and the next
  // script's call puts them back.
  const ON = SETTINGS.marker;
  // Every global and prototype the guard reads with is this window's, taken now, before any script of the
  // run: one that replaces a prototype's method later changes nothing here.
  const Object = win.Object;
  const JSON = win.JSON;
  const Math = win.Math;
  const RegExp = win.RegExp;
  const String = win.String;
  const apply = win.Reflect.apply;
  const getter = (proto, name) => Object.getOwnPropertyDescriptor(proto, name).get;
  const existing = Object.prototype.hasOwnProperty.call(win, ON) ? win[ON] : null;
  if (existing) {
    // Dot taking this window in evaluates the guard here itself: the telling moves from the opener's console to
    // this window's own, which Dot hears by then, so it does not end with the opener (item 4050).
    if (!tellFromOpener && existing.setTell) {
      const consoleNow = win.console;
      const debugNow = consoleNow ? consoleNow.debug : undefined;
      if (typeof debugNow === "function" && String(debugNow).includes("[native code]")) {
        existing.setTell((words) => { apply(debugNow, consoleNow, [SETTINGS.tell + words]); return true; });
      }
    }
    return [existing, existing()];
  }
  const exec = RegExp.prototype.exec;
  const replaceAll = RegExp.prototype[win.Symbol.replace];
  const trim = String.prototype.trim;
  const slice = String.prototype.slice;
  const split = String.prototype.split;
  const isPrototypeOf = Object.prototype.isPrototypeOf;
  const setIntervalFn = win.setInterval;
  const clearIntervalFn = win.clearInterval;
  const WeakSet = win.WeakSet;
  const weakHas = WeakSet.prototype.has;
  const weakAdd = WeakSet.prototype.add;
  const WeakMap = win.WeakMap;
  const mapGet = WeakMap.prototype.get;
  const mapSet = WeakMap.prototype.set;
  // What the guard reads a document with. It is taken again as this window goes to another document (item 4050): the
  // elements there are of another realm, and with the first one's functions the guard judged nothing (measured).
  let Proxy, getAttribute, hasAttribute, querySelectorAll, listLength, listItem, getElementById,
    elementProto, htmlProto, inputProto, formProto, textContent, ownerDocument, innerText, inputValue,
    inputType, tagName, childCount, eventType, eventTarget, submitter, composedPath, preventDefault,
    stopImmediatePropagation, addEventListener, clock, now, submitEventProto, dispatchEvent, PlainEvent,
    nodeProto, formElements, matchesElement, containsNode, queue, binding;
  const takeRealm = () => {
    Proxy = win.Proxy;
    getAttribute = win.Element.prototype.getAttribute;
    hasAttribute = win.Element.prototype.hasAttribute;
    querySelectorAll = win.Element.prototype.querySelectorAll;
    listLength = getter(win.NodeList.prototype, "length");
    listItem = win.NodeList.prototype.item;
    getElementById = win.Document.prototype.getElementById;
    elementProto = win.Element.prototype;
    htmlProto = win.HTMLElement.prototype;
    inputProto = win.HTMLInputElement.prototype;
    formProto = win.HTMLFormElement.prototype;
    textContent = getter(win.Node.prototype, "textContent");
    ownerDocument = getter(win.Node.prototype, "ownerDocument");
    innerText = getter(win.HTMLElement.prototype, "innerText");
    inputValue = getter(win.HTMLInputElement.prototype, "value");
    inputType = getter(win.HTMLInputElement.prototype, "type");
    tagName = getter(win.Element.prototype, "tagName");
    childCount = getter(win.Element.prototype, "childElementCount");
    eventType = getter(win.Event.prototype, "type");
    eventTarget = getter(win.Event.prototype, "target");
    submitter = getter(win.SubmitEvent.prototype, "submitter");
    composedPath = win.Event.prototype.composedPath;
    preventDefault = win.Event.prototype.preventDefault;
    stopImmediatePropagation = win.Event.prototype.stopImmediatePropagation;
    addEventListener = win.EventTarget.prototype.addEventListener;
    clock = win.performance;
    now = win.Performance.prototype.now;
    submitEventProto = win.SubmitEvent.prototype;
    dispatchEvent = win.EventTarget.prototype.dispatchEvent;
    PlainEvent = win.Event;
    nodeProto = win.Node.prototype;
    formElements = getter(win.HTMLFormElement.prototype, "elements");
    matchesElement = win.Element.prototype.matches;
    containsNode = win.Node.prototype.contains;
    queue = win.queueMicrotask;
    binding = win[SETTINGS.binding];
  };
  takeRealm();
  // The console a stopped press is told on, taken now: a page that silences its console after the guard is in
  // silences its own lines, not the guard's telling.
  let tellConsole = win.console;
  let tellDebug = tellConsole ? tellConsole.debug : undefined;
  const make = (source) => new RegExp(source, "iu");
  // A text's replacement asks the pattern it is given for its `exec` and its flags, by names a script can replace
  // on the prototype, after which every label read as nothing (item 4377): the patterns that replace carry their own.
  const replacing = (pattern) => {
    Object.defineProperty(pattern, "exec", { value: exec });
    Object.defineProperty(pattern, "flags", { value: "gu" });
    Object.defineProperty(pattern, "global", { value: true });
    Object.defineProperty(pattern, "unicode", { value: true });
    return pattern;
  };
  // By index, not by map: the settings are the opener's objects when this guard goes into a window it opened, and
  // a page that replaced Array.prototype.map must not bend the child's (item 4050).
  const compiled = (sources) => {
    const patterns = [];
    for (let index = 0; index < sources.length; index += 1) { patterns[index] = make(sources[index]); }
    return patterns;
  };
  const pays = compiled(SETTINGS.pays);
  const offers = compiled(SETTINGS.offers);
  const amount = make(SETTINGS.amount);
  const blanks = replacing(/\\s+/gu);
  // The `iu` flags do not fold the Turkish capital dotted İ (and a dotless ı) to i as Python's ignore-case does, so
  // "SİPARİŞİ ONAYLA" would pass: the label is composed (an "I" and a combining dot above are one İ) and both are
  // written i before it is matched. The patterns spell ı and i as [ıi] alike.
  const normalize = String.prototype.normalize;
  const min = Math.min;
  const turkishI = replacing(/[İı]/gu);
  const matches = (pattern, text) => apply(exec, pattern, [text]) !== null;
  const anyMatches = (patterns, text) => {
    for (let index = 0; index < patterns.length; index += 1) {
      if (matches(patterns[index], text)) { return true; }
    }
    return false;
  };
  const asksToPay = (raw) => {
    if (typeof raw !== "string" || raw.length === 0) { return false; }
    const clipped = apply(slice, raw, [0, SETTINGS.labelChars]);
    const folded = apply(replaceAll, turkishI, [apply(normalize, clipped, ["NFC"]), "i"]);
    const label = apply(trim, apply(replaceAll, blanks, [folded, " "]), []);
    return anyMatches(pays, label) || (anyMatches(offers, label) && matches(amount, label));
  };
  const CONTROL_TAGS = ["A", "BUTTON", "INPUT", "SELECT", "TEXTAREA", "SUMMARY", "OPTION", "LABEL"];
  const VALUE_TYPES = ["submit", "button", "reset", "image"];
  const NAMING_ATTRIBUTES = ["aria-label", "title", "alt"];
  const isControl = (element) => {
    const tag = apply(tagName, element, []);
    for (let index = 0; index < CONTROL_TAGS.length; index += 1) {
      if (CONTROL_TAGS[index] === tag) { return true; }
    }
    return apply(hasAttribute, element, ["role"]) || apply(hasAttribute, element, ["onclick"])
      || apply(hasAttribute, element, ["tabindex"]);
  };
  const labelledBy = (element) => {
    const ids = apply(getAttribute, element, ["aria-labelledby"]);
    if (!ids) { return ""; }
    const doc = apply(ownerDocument, element, []);
    const parts = apply(split, ids, [" "]);
    let text = "";
    for (let index = 0; index < parts.length; index += 1) {
      const named = parts[index] ? apply(getElementById, doc, [parts[index]]) : null;
      if (named) { text += " " + apply(textContent, named, []); }
    }
    return text;
  };
  const namedBy = (element) => {
    for (let index = 0; index < NAMING_ATTRIBUTES.length; index += 1) {
      if (asksToPay(apply(getAttribute, element, [NAMING_ATTRIBUTES[index]]))) { return true; }
    }
    return false;
  };
  // A control named by what it holds, as its accessible name is: the alt of an image, the title of an svg, the
  // aria-label or title of an icon inside it. Only a control reads its children so, as a page's own text is no
  // control's name.
  const CHILD_NAMES = "img, svg > title, [aria-label], [title]";
  const namedByChild = (element) => {
    const found = apply(querySelectorAll, element, [CHILD_NAMES]);
    const total = min(apply(listLength, found, []), SETTINGS.labelChildren);
    for (let index = 0; index < total; index += 1) {
      const child = apply(listItem, found, [index]);
      if (namedBy(child)) { return true; }
      if (apply(tagName, child, []).toLowerCase() === "title" && asksToPay(apply(textContent, child, []))) {
        return true;
      }
    }
    return false;
  };
  const paying = (element) => {
    if (namedBy(element)) { return true; }
    if (asksToPay(labelledBy(element))) { return true; }
    if (apply(isPrototypeOf, inputProto, [element])) {
      const type = apply(inputType, element, []);
      for (let index = 0; index < VALUE_TYPES.length; index += 1) {
        if (VALUE_TYPES[index] === type) {
          return asksToPay(apply(inputValue, element, [])) || asksToPay(apply(getAttribute, element, ["value"]));
        }
      }
      return false;
    }
    if (apply(childCount, element, []) > SETTINGS.labelChildren) { return false; }
    if (asksToPay(apply(textContent, element, []))) { return true; }
    if (isControl(element) && namedByChild(element)) { return true; }
    return apply(isPrototypeOf, htmlProto, [element]) && asksToPay(apply(innerText, element, []));
  };
  const SUBMIT_BUTTON = "button:not([type]), button[type=submit], input[type=submit], input[type=image]";
  const listed = (list) => apply(listLength, list, []);
  // The button that pays among those a send with no submitter may stand for: every submit button of the form, those
  // it holds by their `form` attribute too (item 4377), and its image buttons, which `form.elements` leaves out.
  const payingSender = (form) => {
    const elements = apply(formElements, form, []);
    for (let index = 0; elements[index]; index += 1) {
      const element = elements[index];
      if (apply(matchesElement, element, [SUBMIT_BUTTON]) && paying(element)) { return element; }
    }
    const images = apply(querySelectorAll, form, ["input[type=image]"]);
    for (let index = 0; index < listed(images); index += 1) {
      const image = apply(listItem, images, [index]);
      if (paying(image)) { return image; }
    }
    return null;
  };
  const sender = (form, submitter) => (submitter ? (paying(submitter) ? submitter : null) : payingSender(form));
  // The control that pays on an event's way, or null: a submit's button, or the first control of a press's path.
  const payingControl = (event, type) => {
    if (type === "submit") {
      // A script's own submit event may be a plain Event, which has no submitter.
      const named = apply(isPrototypeOf, submitEventProto, [event]) ? apply(submitter, event, []) : null;
      const form = apply(eventTarget, event, []);
      if (named) { return sender(form, named); }
      return apply(isPrototypeOf, formProto, [form]) ? payingSender(form) : null;
    }
    return firstPaying(apply(composedPath, event, []));
  };
  const firstPaying = (path) => {
    let read = 0;
    for (let index = 0; index < path.length && read < SETTINGS.pathElements; index += 1) {
      const node = path[index];
      if (!apply(isPrototypeOf, elementProto, [node])) { continue; }
      read += 1;
      if (paying(node)) { return node; }
      if (isControl(node)) { return null; }
    }
    return null;
  };
  const ARMING = ["click", "keydown"];
  // After a trusted press on a paying control: until when one press of the page's own may pass, and the control that
  // was pressed, whose own press by a script (a timer's) never passes.
  let armedUntil = -Infinity;
  let armedFor = null;
  // The submit button whose press the allowance just let through: the send it leads to is that press.
  let sending = null;
  // The element a step of Dot's own presses now, which the policy judged by what it says before it was let through
  // (item 4377): that press and the send it leads to are no script's.
  let judged = null;
  const isJudged = (event, type) => {
    if (judged === null) { return false; }
    if (type !== "submit") { return apply(composedPath, event, [])[0] === judged; }
    const named = apply(isPrototypeOf, submitEventProto, [event]) ? apply(submitter, event, []) : null;
    return named !== null && apply(containsNode, named, [judged]);
  };
  const allowed = (control, type) => (type === "submit" && control === sending)
    || (apply(now, clock, []) < armedUntil && (type === "submit" || control !== armedFor));
  // Whether the console taken at install can tell at all: a page that silenced it before the guard reached it
  // left a function of its own there, and calling that tells nothing. The native debug is the one that tells.
  let tellNative = typeof tellDebug === "function" && String(tellDebug).includes("[native code]");
  const ownTell = (words) => {
    if (!tellNative) { return false; }
    apply(tellDebug, tellConsole, [SETTINGS.tell + words]);
    return true;
  };
  // A guard its opener put into a window tells on the opener's console, which Dot hears: the window's own has no
  // listener of Dot's until Dot takes the window in.
  let tellOwn = tellFromOpener || ownTell;
  const tell = (type) => {
    const told = typeof binding === "function" ? binding : win[SETTINGS.binding];
    // Only the telling depends on the channel: the press is stopped already.
    if (typeof told === "function") { told(JSON.stringify({ event: type })); return; }
    // No binding (the Chrome of the user, item 4050): a console line Dot hears on its own tabs.
    tellOwn(type);
  };
  const guard = (event) => {
    const type = apply(eventType, event, []);
    // A trusted press only arms: an error in judging it leaves the guard unarmed, which stops more, not less.
    if (event.isTrusted && type !== "submit") {
      for (let index = 0; index < ARMING.length; index += 1) {
        if (ARMING[index] !== type) { continue; }
        const pressed = payingControl(event, type);
        if (pressed !== null) {
          armedUntil = apply(now, clock, []) + SETTINGS.armedMs;
          armedFor = pressed;
        }
      }
      return;
    }
    let control = null;
    let failure = null;
    try {
      control = payingControl(event, type);
    } catch (error) {
      // A press the guard could not judge is stopped, and the error still surfaces in the page's console.
      failure = error;
    }
    if ((control === null && failure === null) || isJudged(event, type)) { return; }
    // The approved press pays once: the first press of the page after it, on another control than the one pressed or
    // the form's submit, passes and disarms, so a timer that presses every few milliseconds gets nothing through,
    // not one press for each tick of the window. A press the guard could not judge neither passes nor uses it up.
    if (failure === null && allowed(control, type)) {
      armedUntil = -Infinity;
      armedFor = null;
      sending = null;
      // A click on a submit button sends its form before it returns (item 4377: a page whose Pay button presses a
      // hidden one was never paid): that send passes too, and nothing after this turn.
      if (type === "click" && control.form) {
        sending = control;
        apply(queue, win, [() => { sending = null; }]);
      }
      return;
    }
    apply(preventDefault, event, []);
    apply(stopImmediatePropagation, event, []);
    tell(type);
    if (failure !== null) { throw failure; }
  };
  const ping = "dot-payment-guard-" + apply(slice, String(Math.random()), [2]);
  let answered = false;
  // The callbacks listening now, replaced at each revival: a window that went from its blank document to a
  // loaded one kept the ping's listener while the guard's press listeners, the same callbacks added again,
  // never fired (measured, item 4050), so an answered ping alone does not say the guard is listening, and
  // listening again with the same callbacks changes nothing.
  let listening = null;
  // One dispatch judged once, however many of this guard's callbacks a navigation left listening: the first
  // to run spends an approved press's allowance, and a second would stop the press it let through. A callback
  // hears a dispatch once, so an event it hears again was sent again and is judged again (item 4228): a script
  // may send one event object to a harmless control and then to one that pays. Kept: the callbacks that heard
  // the dispatch judged last, each linked to the one before.
  let heard = new WeakMap();
  const judge = (event, callback) => {
    const last = apply(mapGet, heard, [event]);
    let again = last === undefined;
    for (let one = last; one; one = one.before) { again = again || one.callback === callback; }
    apply(mapSet, heard, [event, { callback, before: again ? null : last }]);
    if (again) { guard(event); }
  };
  // A callback to listen with in a document: what the ones before it heard is no dispatch this one has a part in.
  const hearer = () => {
    heard = new WeakMap();
    const callback = (event) => judge(event, callback);
    return callback;
  };
  const listen = () => {
    // The document the listeners below are added for: a window that went from its blank document to a loaded
    // one is a new document, and its listeners are put in again however the ping answered.
    const callback = hearer();
    const answer = () => { answered = true; };
    // This document's own add and remove: the ones captured in an earlier document of this window
    // register where nothing fires after a later navigation (measured, item 4050).
    const add = win.EventTarget.prototype.addEventListener;
    const remove = win.EventTarget.prototype.removeEventListener;
    if (listening !== null) {
      for (let index = 0; index < SETTINGS.events.length; index += 1) {
        apply(remove, win, [SETTINGS.events[index], listening.callback, true]);
      }
      apply(remove, win, [ping, listening.answer]);
    }
    for (let index = 0; index < SETTINGS.events.length; index += 1) {
      apply(add, win, [SETTINGS.events[index], callback, true]);
    }
    apply(add, win, [ping, answer]);
    listening = { callback, answer, doc: win.document };
  };
  // Whether the listeners are still there, and them again when they are not: true when they were put in. Where
  // they are still there, for this same document, they stay where they are: listening anew would move the guard
  // behind a capture listener the page added on the window since, and the page would pay on a script's press
  // before the guard saw it (item 4050). Listen again only when the ping goes unanswered (the
  // listeners are gone: document.open() erased them) or the document changed (the blank window that loaded,
  // whose ping listener survived while its press listeners never fired).
  const revive = (erased) => {
    if (!erased && listening !== null && listening.doc !== win.document) {
      takeRealm();
      // What an approved press allowed does not carry into another document.
      armedUntil = -Infinity;
      armedFor = null;
    }
    answered = false;
    apply(dispatchEvent, win, [new PlainEvent(ping)]);
    if (!erased && listening !== null && listening.doc !== win.document) {
      // The document changed under the same window (the blank window that loaded, a popup that moved):
      // its listeners are still registered first, but dormant, the ping's among them after a move, and
      // removing and re-adding them would put the guard behind a capture listener the page added before
      // its load, which then pays before the guard sees the press (item 4050). Adding one
      // fresh capture listener of each type wakes the old ones where they stand after the blank document
      // loads; at a later navigation it does not (measured), so the fresh listener judges
      // itself, and one event is judged once however many of them a navigation left behind.
      const callback = hearer();
      const add = win.EventTarget.prototype.addEventListener;
      for (let index = 0; index < SETTINGS.events.length; index += 1) {
        apply(add, win, [SETTINGS.events[index], callback, true]);
      }
      listening.callback = callback;
      const answer = () => { answered = true; };
      apply(add, win, [ping, answer]);
      listening.answer = answer;
      listening.doc = win.document;
      // The marker does not survive this navigation (measured, item 4050): put it back, so
      // Dot taking the window in finds this guard rather than putting a second one beside it.
      try { Object.defineProperty(win, ON, { value: revive }); } catch (error) { /* still there */ }
      // The loaded document has its own Document.prototype, whose open and write erase listeners with no
      // revival of their own: wrap what is not wrapped yet (item 4050).
      wrap();
      return false;
    }
    if (answered && listening !== null && listening.doc === win.document) { return false; }
    listen();
    wrap();
    return !answered;
  };
  // The listeners and the marker go in first: a page that set window.open or Document.prototype.write to
  // null before the guard reached it must not keep the guard out with a proxy of nothing (item 4050). Only what is
  // still a function is wrapped below.
  revive.setTell = (tell) => { tellOwn = tell; };
  // A script's press judged before it is sent, for a page whose own listener on the window was there before the guard
  // (item 4377): true, and told, when it must not be sent. What the listeners would let through goes on to them, and
  // the trusted press's allowance with it.
  const stops = (control, type) => {
    if (control === null || allowed(control, type)) { return false; }
    tell(type);
    return true;
  };
  revive.stopsPress = (target, type) => {
    if (target === judged || !apply(isPrototypeOf, nodeProto, [target])) { return false; }
    const path = [];
    let node = target;
    for (; node; node = node.assignedSlot || node.parentNode || node.host) { path[path.length] = node; }
    return stops(firstPaying(path), type);
  };
  // Do `act`, the press of `element` by a step the policy judged, which the guard lets through; what the page presses
  // from its handlers is judged as ever.
  revive.pressJudged = (element, act) => {
    judged = element;
    try { return act(); } finally { judged = null; }
  };
  revive.stopsSend = (form, submitter) => stops(sender(form, submitter), "submit");
  Object.defineProperty(win, ON, { value: revive });
  listen();
  // The wrappers are proxies of the native functions, so their name, length and [native code] stay the native
  // ones: a page that reads them sees the functions it was given.
  // A guard in a window's blank first document goes dormant as that window loads its page, and no init script of the
  // context runs in the loaded one (measured, item 4050): a press there in the same script paid. The opener therefore
  // wakes the child's guard as its document arrives, before a handler the script adds for that arrival.
  const watchOpened = (child, reviveChild) => {
    if (!child || child === win) { return child; }
    // The child's revival itself where the opener put the guard in: the marker on the child does not
    // survive its second navigation (measured), and the watch must wake it there too.
    const wake = () => {
      try {
        if (typeof reviveChild === "function") { reviveChild(false); }
        else if (typeof child[ON] === "function") { child[ON](false); }
      } catch (error) {}
    };
    try {
      apply(addEventListener, child, ["DOMContentLoaded", wake, { capture: true }]);
      apply(addEventListener, child, ["load", wake, { capture: true }]);
      wake();
      // A press before DOMContentLoaded, by an opener polling the child's document, meets dormant
      // listeners: poll from here, registered before any interval of the script's, and wake as the
      // document changes. The watch stays while the child is open, through its later navigations too (a
      // log-in redirect chain goes dormant again at each one, and a wake listener registered in one
      // document does not fire in the next, measured): only a changed document is woken, and a child of
      // another origin is waited out, as it may come back. It ends after 30 s: by then Dot has taken the
      // window in, and its guard goes into each document it loads.
      let seen = null;
      let wokenComplete = false;
      try { seen = child.document; } catch (error) { /* another origin for now */ }
      let polls = 0;
      const timer = apply(setIntervalFn, win, [() => {
        polls += 1;
        let done = polls > 3000;
        try { done = done || child.closed; } catch (error) { done = true; }
        if (!done) {
          try {
            const doc = child.document;
            if (doc !== seen) { seen = doc; wokenComplete = false; wake(); }
            // Listeners put in as a document arrives can be discarded with the rest of that arrival
            // (measured at a second navigation): wake once more when it has loaded, where a revival
            // whose ping goes unanswered listens again.
            else if (!wokenComplete && doc.readyState === "complete") { wokenComplete = true; wake(); }
          } catch (error) { /* another origin for now: keep watching for its return */ }
        }
        if (done) { apply(clearIntervalFn, win, [timer]); }
      }, 10]);
    } catch (error) { /* another origin: nothing of the child's is read */ }
    return child;
  };
  revive.watch = watchOpened;
  // A window a script opens has the guard before the script gets it back (item 4050): in Dot's own Chrome the context's
  // init script put it there already; in the Chrome of the user nothing else does until Dot takes the window in, and a
  // press in the turn that opened it paid. It opens as it was asked for, whatever comes of this: a window of another
  // origin takes no guard, and no script of this page can press in it.
  const guardOpened = (child) => {
    if (!child || child === win) { return child; }
    let reviveChild = null;
    try { reviveChild = install(SETTINGS, child, tellOwn)[0]; } catch (error) { /* another origin */ }
    return watchOpened(child, reviveChild);
  };
  // What this guard has wrapped, so a revival in a loaded document wraps its fresh Document.prototype
  // without wrapping window.open a second time where its proxy survived the navigation (item 4050).
  const wrapped = new WeakSet();
  const wrap = () => {
    if (typeof win.open === "function" && !apply(weakHas, wrapped, [win.open])) {
      win.open = new Proxy(win.open, {
        apply: (target, thisArg, args) => guardOpened(apply(target, thisArg, args)),
      });
      apply(weakAdd, wrapped, [win.open]);
    }
    // document.open() and document.write() erase the window's listeners: put the guard's back as they
    // return, so a press later in the same script meets it (item 4050).
    for (let index = 0; index < 3; index += 1) {
      const name = ["open", "write", "writeln"][index];
      if (typeof win.Document.prototype[name] !== "function") { continue; }
      if (apply(weakHas, wrapped, [win.Document.prototype[name]])) { continue; }
      win.Document.prototype[name] = new Proxy(win.Document.prototype[name], {
        apply: (target, thisArg, args) => {
          const result = apply(target, thisArg, args);
          // With three arguments document.open is window.open by another name; with two it is itself (measured).
          if (name === "open" && args.length >= 3) { return guardOpened(result); }
          // The document written may be another window's, reached through this realm's prototype: its own
          // guard's revival is the one to call.
          const view = thisArg.defaultView;
          if (view === win) { revive(true); }
          else { try { if (view && typeof view[ON] === "function") { view[ON](true); } } catch (error) {} }
          return result;
        },
      });
      apply(weakAdd, wrapped, [win.Document.prototype[name]]);
    }
  };
  wrap();
  return [revive, true];
  };
  return install(__SETTINGS__)[1];
})()
"""

# The events a press of a control is made of, and a form's submit.
PRESS_EVENTS: Final[tuple[str, ...]] = (
    "click",
    "dblclick",
    "auxclick",
    "mousedown",
    "mouseup",
    "pointerdown",
    "pointerup",
    "touchstart",
    "touchend",
    "keydown",
    "keyup",
    "keypress",
    "submit",
)


_SETTINGS: Final[str] = json.dumps(
    {
        "binding": PAYMENT_GUARD_BINDING,
        "marker": _GUARD_MARKER,
        "tell": PAYMENT_GUARD_TELL,
        "pays": [js_source(FINANCIAL_ACTION)],
        "offers": [js_source(PRICED_ACTION), js_source(BOOKING_LABEL), js_source(PAYING_END)],
        "amount": _amount_source(),
        "events": list(PRESS_EVENTS),
        "armedMs": ARMED_MS,
        "pathElements": _PATH_ELEMENTS,
        "labelChildren": _LABEL_CHILDREN,
        "labelChars": _LABEL_CHARS,
    },
    ensure_ascii=False,
)
# What the guard's script ends on: it goes into the document that evaluates it.
_HERE: Final[str] = "return install(__SETTINGS__)[1];"
# The guard put into the document that evaluates it: true when its listeners were put in.
PAYMENT_GUARD_SCRIPT: Final[str] = _GUARD_TEMPLATE.replace("__SETTINGS__", _SETTINGS)
# For the owner's Safari (item 4377): an expression whose value puts the guard into the window it is given and returns
# that window's guard.
SAFARI_GUARD_INSTALLER: Final[str] = _GUARD_TEMPLATE.replace(
    _HERE, "return (target) => install(__SETTINGS__, target)[0];"
).replace("__SETTINGS__", _SETTINGS)
