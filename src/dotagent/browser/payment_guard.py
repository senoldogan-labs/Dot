"""The guard that keeps a page script from pressing a control that pays (item 2976).

``browser_eval`` runs JavaScript with the page's full power, and its click passes no payment's ask: the policy judges a
click of ``browser_act`` by its control's name before it happens, and a script's ``el.click()`` is no such click. So,
before the first script of a chat runs, :data:`PAYMENT_GUARD_SCRIPT` goes into every document of Dot's browser context,
the ones already open (each script's tabs and their frames) and every one loaded after (an init script: a frame, a
window the script opens, the next page). It stays there for the document's life, so a timer, an observer or a listener a
script leaves behind meets it too.

In a document it watches the events that press a control (a click, a pointer or mouse press, a touch, a key, a form's
submit), in the capture phase of the window, before the page's own listeners. An event a page script dispatched
(``isTrusted`` false: ``el.click()``, ``dispatchEvent``, a label's forwarded click) whose path holds a control that pays
is stopped and its default cancelled, so no handler of the page sees it and no form is sent, no link followed. A submit
is always trusted, so one whose button pays is stopped unless a trusted press on a paying control came just before
(:data:`ARMED_MS`). A trusted press (``browser_act``'s click, which the policy judged and the owner approved, or the
owner's own) passes, and within :data:`ARMED_MS` after a trusted press on a paying control the page's own next press on
another paying control, or the form's submit, passes too, once (as a page may press a hidden button of its own, or send
the form, from the handler of the one shown): that press disarms the window, and a script's press on the control that
was pressed never passes, so a leftover timer cannot pay again.

A control pays when one of its labels (``aria-label``, ``aria-labelledby``, ``title``, ``alt``, an input's value, its
text) is a call to pay as :func:`dotagent.policy.elements.label_asks_to_pay` judges one (a control's children name it as
well: the ``alt`` of an image, the title of an svg, an icon's ``aria-label``; a label is read with the Turkish dotted
İ and dotless ı written i, which the ``iu`` flags do not fold): its patterns are sent to the
page (:func:`js_source`), and the amount it needs is found by a looser pattern than
:func:`dotagent.policy.spend.find_amounts`, so the page errs towards stopping. The path is read from the event's target
up to the first control (a button, a link, a field, an element with a role, ``onclick`` or ``tabindex``), at most
:data:`_PATH_ELEMENTS` elements.

Each stopped press is told through :data:`PAYMENT_GUARD_BINDING`, so a script that tried one fails.

What it does not see: a press inside a closed shadow root (the event reaches the window with the host as its target),
a ``document.open()`` inside a single script (it erases the window's listeners, and nothing puts them back before the
next call of ``browser_eval``), a press that never reaches the window as an event (an element taken out of the page or
into a document the guard is not in, ``form.submit()``, the page's handler or its API called directly) and a control
renamed before its press. A script runs with the page's whole power, so one that sets out to hide a payment can; as
before (``docs/safety.md``), a script that calls a payment API is not read as a payment.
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
  const SETTINGS = __SETTINGS__;
  // A document that has the guard keeps its revival under this name, a property nothing can replace (it is not
  // enumerable, but getOwnPropertyNames lists it): document.open() erases the window's listeners, and the next
  // script's call puts them back.
  const ON = SETTINGS.marker;
  if (Object.prototype.hasOwnProperty.call(window, ON)) { return window[ON](); }
  // What the guard reads with is taken now, before any script of the run: one that replaces a prototype's method
  // later changes nothing here.
  const apply = Reflect.apply;
  const getter = (proto, name) => Object.getOwnPropertyDescriptor(proto, name).get;
  const exec = RegExp.prototype.exec;
  const replaceAll = RegExp.prototype[Symbol.replace];
  const trim = String.prototype.trim;
  const slice = String.prototype.slice;
  const split = String.prototype.split;
  const getAttribute = Element.prototype.getAttribute;
  const hasAttribute = Element.prototype.hasAttribute;
  const querySelector = Element.prototype.querySelector;
  const querySelectorAll = Element.prototype.querySelectorAll;
  const listLength = getter(NodeList.prototype, "length");
  const listItem = NodeList.prototype.item;
  const getElementById = Document.prototype.getElementById;
  const isPrototypeOf = Object.prototype.isPrototypeOf;
  const elementProto = Element.prototype;
  const htmlProto = HTMLElement.prototype;
  const inputProto = HTMLInputElement.prototype;
  const formProto = HTMLFormElement.prototype;
  const textContent = getter(Node.prototype, "textContent");
  const ownerDocument = getter(Node.prototype, "ownerDocument");
  const innerText = getter(HTMLElement.prototype, "innerText");
  const inputValue = getter(HTMLInputElement.prototype, "value");
  const inputType = getter(HTMLInputElement.prototype, "type");
  const tagName = getter(Element.prototype, "tagName");
  const childCount = getter(Element.prototype, "childElementCount");
  const eventType = getter(Event.prototype, "type");
  const eventTarget = getter(Event.prototype, "target");
  const submitter = getter(SubmitEvent.prototype, "submitter");
  const composedPath = Event.prototype.composedPath;
  const preventDefault = Event.prototype.preventDefault;
  const stopImmediatePropagation = Event.prototype.stopImmediatePropagation;
  const addEventListener = EventTarget.prototype.addEventListener;
  const clock = performance;
  const now = Performance.prototype.now;
  const binding = window[SETTINGS.binding];
  const make = (source) => new RegExp(source, "iu");
  const pays = SETTINGS.pays.map(make);
  const offers = SETTINGS.offers.map(make);
  const amount = make(SETTINGS.amount);
  const blanks = /\\s+/gu;
  // The `iu` flags do not fold the Turkish capital dotted İ (and a dotless ı) to i as Python's ignore-case does, so
  // "SİPARİŞİ ONAYLA" would pass: the label is composed (an "I" and a combining dot above are one İ) and both are
  // written i before it is matched. The patterns spell ı and i as [ıi] alike.
  const normalize = String.prototype.normalize;
  const turkishI = /[İı]/gu;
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
    const total = Math.min(apply(listLength, found, []), SETTINGS.labelChildren);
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
  const submitEventProto = SubmitEvent.prototype;
  // A script's own submit event may be a plain Event, which has no submitter: its form's button is the one judged.
  const submitButton = (event) => {
    const named = apply(isPrototypeOf, submitEventProto, [event]) ? apply(submitter, event, []) : null;
    if (named) { return named; }
    const form = apply(eventTarget, event, []);
    return apply(isPrototypeOf, formProto, [form]) ? apply(querySelector, form, [SUBMIT_BUTTON]) : null;
  };
  // The control that pays on an event's way, or null: a submit's button, or the first control of a press's path.
  const payingControl = (event, type) => {
    if (type === "submit") {
      const button = submitButton(event);
      return button !== null && paying(button) ? button : null;
    }
    const path = apply(composedPath, event, []);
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
  const tell = (type) => {
    const told = typeof binding === "function" ? binding : window[SETTINGS.binding];
    // Only the telling depends on the binding: the press is stopped already.
    if (typeof told === "function") { told(JSON.stringify({ event: type })); }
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
    if (control === null && failure === null) { return; }
    // The approved press pays once: the first press of the page after it, on another control than the one pressed or
    // the form's submit, passes and disarms, so a timer that presses every few milliseconds gets nothing through,
    // not one press for each tick of the window. A press the guard could not judge neither passes nor uses it up.
    if (failure === null && apply(now, clock, []) < armedUntil && (type === "submit" || control !== armedFor)) {
      armedUntil = -Infinity;
      armedFor = null;
      return;
    }
    apply(preventDefault, event, []);
    apply(stopImmediatePropagation, event, []);
    tell(type);
    if (failure !== null) { throw failure; }
  };
  const dispatchEvent = EventTarget.prototype.dispatchEvent;
  const PlainEvent = Event;
  const ping = "dot-payment-guard-" + apply(slice, String(Math.random()), [2]);
  let answered = false;
  const answer = () => { answered = true; };
  const listen = () => {
    for (let index = 0; index < SETTINGS.events.length; index += 1) {
      apply(addEventListener, window, [SETTINGS.events[index], guard, { capture: true }]);
    }
    apply(addEventListener, window, [ping, answer]);
  };
  // Whether the listeners are still there, and them again when they are not: true when they were put in.
  const revive = () => {
    answered = false;
    apply(dispatchEvent, window, [new PlainEvent(ping)]);
    if (answered) { return false; }
    listen();
    return true;
  };
  Object.defineProperty(window, ON, { value: revive });
  listen();
  return true;
})()
"""

# The events a press of a control is made of, and a form's submit.
_PRESS_EVENTS: Final[tuple[str, ...]] = (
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

PAYMENT_GUARD_SCRIPT: Final[str] = _GUARD_TEMPLATE.replace(
    "__SETTINGS__",
    json.dumps(
        {
            "binding": PAYMENT_GUARD_BINDING,
            "marker": _GUARD_MARKER,
            "pays": [js_source(FINANCIAL_ACTION)],
            "offers": [js_source(PRICED_ACTION), js_source(BOOKING_LABEL), js_source(PAYING_END)],
            "amount": _amount_source(),
            "events": list(_PRESS_EVENTS),
            "armedMs": ARMED_MS,
            "pathElements": _PATH_ELEMENTS,
            "labelChildren": _LABEL_CHILDREN,
            "labelChars": _LABEL_CHARS,
        },
        ensure_ascii=False,
    ),
)
