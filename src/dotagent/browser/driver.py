"""Playwright calls that touch one page. Each function does one thing and turns driver errors into ``BrowserError``."""

import asyncio
import contextlib
import json
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, NamedTuple, Self
from urllib.parse import urlsplit

from playwright.async_api import (
    CDPSession,
    Cookie,
    ElementHandle,
    Frame,
    JSHandle,
    Locator,
    Page,
    Request,
    Response,
    Route,
)
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from pydantic import BaseModel, ConfigDict, JsonValue, ValidationError

from dotagent.browser import pointer
from dotagent.browser.safety import element_in, key_enters_text, secret_kind, secret_selector
from dotagent.browser.snapshot import (
    SnapshotLine,
    closest_first,
    entries_of,
    filled_fields,
    fold_options,
    has_option,
    hide_values,
    parse_snapshot,
    render_options,
)
from dotagent.browser.types import (
    Dropdown,
    DropdownOption,
    HeldValue,
    ScriptEnd,
    SecretField,
    SecretFieldCheck,
    SecretKind,
    Step,
    VaultFieldKind,
    Viewport,
)
from dotagent.core.errors import BrowserError, RefGoneError, StepNotSent, TabSilentError
from dotagent.core.logs import get_logger
from dotagent.core.outcomes import OutcomeCheck, judge_added, judge_chosen, judge_replaced, judge_ticked
from dotagent.core.text import truncate_middle
from dotagent.policy.elements import Element, names_card_field, names_card_secret
from dotagent.safari.card_fields import CARD_FIELD_PATTERNS
from dotagent.vault.hosts import SameOrigin

_log = get_logger("dotagent.browser.driver")

_REF_FORMAT: re.Pattern[str] = re.compile(r"^(f\d+)?e\d+$")
# How long a page may take to say whether a filled field is secret (item 467): short, as every view waits on it.
_FIELD_PROBE_TIMEOUT_MS: int = 1500
# How many fields of a page are asked at once whether they are secret, and for how long in all (item 3717): a page of
# thousands of filled fields sent as many questions to Chrome in one go.
_FIELDS_ASKED_AT_ONCE: int = 16
_FIELDS_ASK_S: float = 10.0
# How long a page may take to count the elements a locator names (item 471): Playwright's count takes no timeout, and
# a frame whose script holds its main thread never answers.
_COUNT_TIMEOUT_S: float = 2.0
# How long a page that has already answered may take to hand over an element for a script, and then its frame.
# The count's two seconds say a page that answers nothing is stuck. A page that just answered can still be slow to
# hand an element over when Chrome is busy: one budget of those two seconds for both calls cancels the second while
# it is running, and a free page (a fixture of a few lines) is reported as stuck. Each call is given as long as an
# action, the default of ``action_timeout_s``, and a page that never hands the element over still fails.
_ELEMENT_TIMEOUT_S: float = 8.0
# The shortest cookie value that the value of a script is searched for (item 533).
_MIN_HIDDEN_VALUE_CHARS: int = 8
# A cookie value that is a word of lower case letters (a consent: ``dismissed``) is no session.
_PLAIN_WORD: re.Pattern[str] = re.compile(r"[a-z][a-z_-]*")
# What a screenshot shows over a secret field (item 467).
_MASK_COLOUR: str = "#333333"
# Playwright's text for a ref whose frame generation died with a navigation.
_STALE_GENERATION: str = "Invalid frame in aria-ref selector"
_ERROR_CHARS: int = 900
_WHEEL_TO_END: float = 1_000_000.0
# Where the page stands under a wheel: the window's scroll and that of every element from ``node`` up, which one of them
# the wheel moves. A wheel lands after the call that sent it returns, a few tens of milliseconds on a Mac at rest and
# later than the page's settle on a busy one, which then read the page as it was before ("no change"). How long a wheel
# that moves nothing (a page at its end) is waited for, in frames' time.
_SCROLL_STATE: str = """(node) => {
  const parts = [window.scrollX, window.scrollY];
  for (let at = node; at !== null; at = at.parentElement) {
    parts.push(at.scrollTop, at.scrollLeft);
  }
  return parts.join(",");
}"""
_SCROLL_AT_POINT: str = f"([x, y]) => ({_SCROLL_STATE})(document.elementFromPoint(x, y))"
_WHEEL_LANDS_S: float = 1.0
_WHEEL_POLL_S: float = 0.03

# Chromium commits its error page asynchronously after a failed navigation, and a goto issued in that window fails
# with "interrupted by another navigation" (measured: 0 of 8 succeed without a delay, 8 of 8 with 50 ms or more).
_TRANSIENT_NAVIGATION: tuple[str, ...] = (
    "interrupted by another navigation",
    "ERR_CONNECTION_RESET",
    "ERR_CONNECTION_CLOSED",
    "ERR_NETWORK_CHANGED",
    "ERR_EMPTY_RESPONSE",
    "ERR_HTTP2_PROTOCOL_ERROR",
    "ERR_SOCKET_NOT_CONNECTED",
)

# DOMContentLoaded as the document itself tells it: a page the back-forward cache brings back fires it no more, and
# Playwright's own wait for it then lasted the whole navigation timeout (item 339).
_PARSED_SCRIPT: str = """() => document.readyState !== 'loading' || new Promise((resolve) => {
  document.addEventListener('DOMContentLoaded', () => resolve(true), { once: true });
})"""
# One turn of the page's event loop (item 342): a task queued now runs after those a step queued for right after it.
_TURN_SCRIPT: str = "() => new Promise((resolve) => setTimeout(resolve, 0))"
# Resolves once the DOM has been quiet for quietMs, or after maxMs at the latest.
_QUIET_SCRIPT: str = """([quietMs, maxMs]) => new Promise((resolve) => {
  let quietTimer = 0;
  const finish = () => { observer.disconnect(); clearTimeout(quietTimer); clearTimeout(hardTimer); resolve(null); };
  const observer = new MutationObserver(() => { clearTimeout(quietTimer); quietTimer = setTimeout(finish, quietMs); });
  observer.observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
  quietTimer = setTimeout(finish, quietMs);
  const hardTimer = setTimeout(finish, maxMs);
})"""

# An editor is the editing host of a contenteditable element: the nearest element whose contenteditable attribute is not
# "false". A form control inside one is no editor, and neither is a document in designMode, which has no such host.
# Editors such as Draft.js and Lexical take text only through their own input handling and drop what comes before they
# are ready after taking the focus, without an error. So the editor gets the focus when it does not have it, and the
# step waits until the editor and the selection have been quiet for quietMs (at most maxMs) also when it has: a click
# into the editor just before gave it the focus too, and nothing tells that apart from a focus taken long ago. Then the
# editor's text is watched. The answer is "plain" for an element in no editor, "replaced" when the editor left the page
# during the wait, "ready" otherwise.
_EDITOR_READY_SCRIPT: str = """async (element, [quietMs, maxMs]) => {
  if (!element.isContentEditable || element.matches('input, textarea')) return 'plain';
  const host = element.closest('[contenteditable]:not([contenteditable="false"])');
  if (!host) return 'plain';
  if (!host.contains(host.getRootNode().activeElement)) host.focus();
  await new Promise((resolve) => {
    let quietTimer = 0;
    const settle = () => { clearTimeout(quietTimer); quietTimer = setTimeout(finish, quietMs); };
    const finish = () => {
      observer.disconnect();
      document.removeEventListener('selectionchange', settle);
      clearTimeout(quietTimer);
      clearTimeout(hardTimer);
      resolve(null);
    };
    const observer = new MutationObserver(settle);
    observer.observe(host, { subtree: true, childList: true, attributes: true, characterData: true });
    document.addEventListener('selectionchange', settle);
    settle();
    const hardTimer = setTimeout(finish, maxMs);
  });
  if (!host.isConnected) return 'replaced';
  if (element.__dotEditorWatch) element.__dotEditorWatch.observer.disconnect();
  const watch = { host, before: host.textContent, changed: false, wake: null };
  watch.observer = new MutationObserver(() => {
    if (watch.changed || host.textContent === watch.before) return;
    watch.changed = true;
    if (watch.wake) watch.wake();
  });
  watch.observer.observe(host, { subtree: true, childList: true, characterData: true });
  element.__dotEditorWatch = watch;
  return 'ready';
}"""
# After the write: "took" once the editor's text differs from what it was when the watch began (at once, or as soon as
# it does within maxMs), or when the element holds `expected` (fill's text, so filling an editor with what it holds
# already is no failure; null for type and insert); "replaced" when the editor left the page with its text unchanged;
# "dropped" otherwise. Text is compared without zero-width characters and with its white space collapsed.
_EDITOR_TOOK_SCRIPT: str = """async (element, [maxMs, expected]) => {
  const watch = element.__dotEditorWatch;
  if (!watch) return 'dropped';
  delete element.__dotEditorWatch;
  const plain = (text) => text.replace(/[\\u200B-\\u200D\\uFEFF]/g, '').replace(/\\s+/g, ' ').trim();
  const holds = () => expected !== null && plain(element.innerText) === plain(expected);
  if (!watch.changed && !holds())
    await new Promise((resolve) => { watch.wake = resolve; setTimeout(resolve, maxMs); });
  watch.observer.disconnect();
  if (watch.changed || holds()) return 'took';
  return watch.host.isConnected ? 'dropped' : 'replaced';
}"""
_EDITOR_QUIET_MS: int = 50
_EDITOR_MAX_MS: int = 500
_DRAG_MOVES: int = 10  # mouse moves on the way: some drag libraries start a drag only after the pointer moved

# The element a step writes into when it is given ``element``: a label, or an element inside one (the AI snapshot gives
# a div, a span or a b in a label a ref of its own), is its label's control, which is where Playwright's fill writes
# (its retarget(node, "follow-label")). It is one definition: the marking of the field, the control a login is filled
# into (:func:`fill_login_field`) and everything that is asked of it are made on the element this gives (item 621; a
# check that read the element a ref names while the fill wrote the control let a password into a form that sends by
# GET).
_CONTROL_OF: str = """const controlOf = (element) => {
  let field = element;
  if (!field.matches('input, textarea, select') && !field.isContentEditable)
    field = field.closest('button, [role=button], [role=checkbox], [role=radio]') || field;
  if (!field.matches('a, input, textarea, button, select, [role=link], [role=button], [role=checkbox], [role=radio]')
      && !field.isContentEditable) {
    const label = field.closest('label');
    if (label && label.control) field = label.control;
  }
  return field;
};"""
_CONTROL_SCRIPT: str = "(element) => {\n" + _CONTROL_OF + "\n  return controlOf(element);\n}"
# What the field a step writes into says about the secret it takes: "password" for a password input, then its
# autocomplete tokens; null for an element that takes no typed text and no choice (a dropdown takes one: a card's
# expiry month and year are often dropdowns, item 554). The model never sees this check and cannot disable it. A field
# Dot filled a value into says "off" in its own autocomplete (:data:`_MARK_FIELD`, item 621) and keeps what the page
# wrote there in ``data-dot-autocomplete``, which is what counts as its marking.
_FIELD_MARKING_SCRIPT: str = (
    "(element) => {\n"
    + _CONTROL_OF
    + """
  const field = controlOf(element);
  const takesValue = field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement
    || field instanceof HTMLSelectElement;
  if (!takesValue) return null;
  const filled = field.hasAttribute('data-dot-vault') ? ' dot-vault' : '';
  const written = field.hasAttribute('data-dot-autocomplete')
    ? field.getAttribute('data-dot-autocomplete') : field.getAttribute('autocomplete');
  const marking = (written || '') + filled;
  return field instanceof HTMLInputElement && field.type === 'password' ? `password ${marking}` : marking;
}"""
)
# What the marking of a field says when Dot filled a login into it (item 621): the value of such a field shows as
# hidden in every view of the page, in every mode.
_VAULT_MARK: str = "dot-vault"
# The secrets each part of a login may go into (item 493): a password into a password field alone, so that it shows in
# no text; a one-time code into a field marked for one or a plain one; a username into anything but a password field.
_PASSWORD_KINDS: frozenset[SecretKind] = frozenset({"password", "current-password", "new-password"})
# The form a field is in, made to send by POST before a password or a code goes into the field (item 775; item 493
# refused the field instead, and a sign-in page whose script sends its form, which names no method, got no login):
# - a form whose method is GET (``form.method`` is what a browser makes of the attribute: GET for none, and for a word
#   no browser knows) gets ``method="post"``, and a control of it that names ``formmethod`` GET loses it; a dialog form
#   sends nothing and is left alone;
# - a browser reads the method once the ``submit`` event has run its listeners, so the window's first and last
#   listeners put the form back to POST, undoing a script of the page that set GET again; a form in a shadow root,
#   whose ``submit`` never reaches the window, gets them on its root;
# - ``form.submit()`` fires no event: the form gets an own ``submit`` that sets POST first, unless a control named
#   ``submit`` hides the method (the page cannot call it either).
# A control named ``method``, ``elements`` or ``setAttribute`` hides the form's own of that name, so they are read from
# the prototypes. It is asked of the control (:data:`_CONTROL_OF`) and of no other element: a div has no form. It
# returns whether the form would have sent by GET. A page whose script sends the form itself is not changed: the guard
# of Dot's Chrome refuses a fetch or a frame of the page whose address carries a password or a one-time code (item 621).
_POSTS_SCRIPT: str = """(field) => {
  const form = field.form;
  if (!form) return false;
  const own = (name) => Object.getOwnPropertyDescriptor(HTMLFormElement.prototype, name).get;
  const methodOf = own('method');
  const elementsOf = own('elements');
  const { hasAttribute, setAttribute, removeAttribute } = Element.prototype;
  const byGet = (target) => methodOf.call(target) === 'get'
    || [...elementsOf.call(target)].some((control) => hasAttribute.call(control, 'formmethod')
      && control.formMethod === 'get');
  const post = (target) => {
    if (methodOf.call(target) === 'get') setAttribute.call(target, 'method', 'post');
    for (const control of elementsOf.call(target))
      if (hasAttribute.call(control, 'formmethod') && control.formMethod === 'get')
        removeAttribute.call(control, 'formmethod');
  };
  const was = byGet(form);
  post(form);
  if (!hasAttribute.call(form, 'data-dot-posts')) {
    setAttribute.call(form, 'data-dot-posts', '');
    const atSubmit = (event) => { if (event.target === form) post(form); };
    const root = Node.prototype.getRootNode.call(form);
    for (const at of root instanceof ShadowRoot ? [window, root] : [window]) {
      at.addEventListener('submit', atSubmit, true);
      at.addEventListener('submit', atSubmit, false);
    }
    const native = HTMLFormElement.prototype.submit;
    if (form.submit === native) {
      const submit = function () { post(form); native.call(form); };
      Object.defineProperty(form, 'submit', { configurable: true, value: submit });
    }
  }
  return was;
}"""
# The mark of a field a login was filled into (items 493 and 621), which every screenshot covers, in every mode: the
# field shows the username, and a password once the page shows it.
_FILLED_SELECTOR: str = "[data-dot-vault]"
# What Dot does to a field it fills a value into, before the value goes in, and again to a field of a later document
# that holds a value it filled (:func:`remark_held`):
# - the field is marked (``data-dot-vault``), so that every view of the page shows its value as hidden and every
#   screenshot covers it;
# - its autocomplete says "off", and what the page wrote there moves to ``data-dot-autocomplete``. Chrome keeps no value
#   of such a field in the state it saves for a page: not to give it back when the page is gone back to or forward to,
#   not in the files of its session on disk, not among the entries it makes of a form that was sent (measured for an
#   input and for a dropdown).
_MARK_FIELD: str = """const markField = (element) => {
  if (!element.hasAttribute('data-dot-autocomplete'))
    element.setAttribute('data-dot-autocomplete', element.getAttribute('autocomplete') || '');
  element.setAttribute('autocomplete', 'off');
  element.setAttribute('data-dot-vault', '');
};"""
_PREPARE_SCRIPT: str = f"(element) => {{ {_MARK_FIELD} markField(element); }}"
# Writes a value into a field from within the field's own document (item 4464), where the browser's keyboard writes into
# whatever holds the focus as the text arrives: a frame of another site that keeps taking it was given a login. The page
# hears of it as of something typed: ``input`` from the browser itself, ``change`` as the field is left. Where the page
# moved the focus on, or took the command away, the value is set as a script of the page would set it. It is written
# once: a page may take a code as it comes and empty the field. Says whether the field was seen to hold something, as
# the page heard of it or afterwards. Nothing is written into a control that takes no text (a tick box, a button), into
# a field of a number that cannot hold the value, nor into one the page took out or hid as it got the focus, to put
# another in its place.
_WRITE_SCRIPT: str = """(field, value) => {
  const page = field.ownerDocument;
  const view = page.defaultView;
  const takesText = field instanceof view.HTMLTextAreaElement || (field instanceof view.HTMLInputElement &&
    ['text', 'password', 'email', 'tel', 'url', 'search', 'number'].includes(field.type));
  if (!takesText) return false;
  if (field.type === 'number') {
    const like = Object.assign(page.createElement('input'), { type: 'number', value });
    if (like.value === '') return false;
  }
  field.focus({ preventScroll: true });
  field.select();
  if (!field.isConnected || !field.checkVisibility({ visibilityProperty: true })) return false;
  let held = false;
  const look = () => { held = held || field.value !== ''; };
  view.addEventListener('input', look, true);
  if (field.getRootNode().activeElement !== field || !page.execCommand?.('insertText', false, value)) {
    const kind = field instanceof view.HTMLTextAreaElement ? view.HTMLTextAreaElement : view.HTMLInputElement;
    Object.getOwnPropertyDescriptor(kind.prototype, 'value').set.call(field, value);
    const told = { bubbles: true, composed: true, inputType: 'insertText', data: value };
    field.dispatchEvent(new view.InputEvent('input', told));
    field.dispatchEvent(new view.Event('change', { bubbles: true }));
  }
  view.removeEventListener('input', look, true);
  look();
  return held;
}"""
_REMARK_SCRIPT: str = (
    f"(elements, indexes) => {{ {_MARK_FIELD} for (const index of indexes) markField(elements[index]); }}"
)
# Every field of a document, in the open shadow roots it holds too, in page order, up to a limit; and what each holds:
# its value and, for a dropdown, the label of the option it shows (a text longer than a password may be is left out,
# so that a page with a long text in a box sends none of it). Given the address the frame had when Dot read it, it
# returns before it touches a field when the document is another (``null``): a frame that moves between Dot's reading
# of its address and this script (item 621, N1) is a frame Dot has not looked at.
_FIELDS_LIMIT: int = 2000
_ALL_FIELDS_SCRIPT: str = f"""(expected) => {{
  if (document.URL !== expected) return null;
  const found = [];
  const walk = (root) => {{
    for (const element of root.querySelectorAll('input, textarea, select')) {{
      if (found.length < {_FIELDS_LIMIT}) found.push(element);
    }}
    for (const host of root.querySelectorAll('*')) {{
      if (host.shadowRoot && found.length < {_FIELDS_LIMIT}) walk(host.shadowRoot);
    }}
  }};
  walk(document);
  return found;
}}"""
_MOST_HELD_CHARS: int = 600
_FIELD_VALUES_SCRIPT: str = f"""(elements) => elements.map((element) => {{
  const short = (text) => (text.length <= {_MOST_HELD_CHARS} ? text : '');
  return element instanceof HTMLSelectElement
    ? [short(element.value), element.selectedOptions.length ? short(element.selectedOptions[0].label) : '']
    : [short(element.value)];
}})"""
# The shortest value (letters and digits only) that a field is marked for holding: a month is two digits and a number
# in any quantity field would be taken for it.
_HELD_FROM_CHARS: int = 3
# Whether the element has the keyboard focus and takes typed text: a text input or a textarea, not disabled or
# read-only.
_TAKES_TEXT_SCRIPT: str = """(element) => element.getRootNode().activeElement === element
  && ['text', 'search', 'url', 'tel', 'email', 'password', 'number', 'textarea'].includes(element.type)
  && element.matches('input, textarea') && !element.disabled && !element.readOnly"""
# The element of a frame's document that has the keyboard focus, inside open shadow roots.
_FOCUSED_SCRIPT: str = """() => {
  let element = document.activeElement;
  while (element && element.shadowRoot && element.shadowRoot.activeElement) element = element.shadowRoot.activeElement;
  return element;
}"""

# Lists the options of a native <select> in page order, or null for any other element. A plain loop, not
# Array.from(options, mapper): a page's library may replace Array.from with one that ignores the mapper (Prototype.js
# does), which handed back the <option> elements themselves (item 1177).
_DROPDOWN_SCRIPT: str = """(element) => {
  if (!(element instanceof HTMLSelectElement)) return null;
  const group = (option) => option.parentElement instanceof HTMLOptGroupElement && option.parentElement.disabled;
  const options = [];
  for (let index = 0; index < element.options.length; index += 1) {
    const option = element.options[index];
    options.push({
      label: option.label, value: option.value, selected: option.selected, disabled: option.disabled || group(option),
    });
  }
  return { options };
}"""
# A script may still be filling a dropdown when a step asks for one of its options, for example a list of states.
_OPTION_GRACE_S: float = 1.0
_OPTION_POLL_S: float = 0.1
_OPTIONS_ERROR_CHARS: int = 1000

# The most characters of a page's or an element's text, and of a script's value, that are read (item 3704), with
# CUT_MARGIN_CHARS past them: what the page cut is cut again once what Dot holds back is masked (:func:`cut_masked`).
PAGE_TEXT_CHARS: int = 2_000_000
SCRIPT_VALUE_CHARS: int = 1_000_000
CUT_MARGIN_CHARS: int = 8_192
_BODY_TEXT_SCRIPT: str = """(most) => {
  const text = document.body ? document.body.innerText : '';
  return [text.slice(0, most), text.length > most];
}"""
_ELEMENT_TEXT_SCRIPT: str = """(element, most) => {
  if (!(element instanceof HTMLElement)) throw new Error('Node is not an HTMLElement');
  const text = element.innerText;
  return [text.slice(0, most), text.length > most];
}"""
# Whether a script's value holds more than ``room`` characters, and the value: as it is when it does not, else a copy
# cut there. A Map or a Set, which holds its entries where no own key names them, comes as the pairs or values JSON
# can hold, cut the same way (item 3996). A DOM node, a window and a value that holds nothing of its own (a date)
# are left for Playwright to write.
_BOUNDED_VALUE_SCRIPT: str = """(value, room) => {
  let left = room, cut = false, changed = false;
  const path = new Set();
  const kind = (v) => Object.prototype.toString.call(v).slice(8, -1);
  const text = (s) => {
    const kept = s.slice(0, Math.max(left, 0));
    if (kept.length < s.length) cut = true;
    left -= kept.length + 2;
    return kept;
  };
  const whole = (v, s) => {
    if (s.length > left) return text(s);
    left -= s.length;
    return v;
  };
  const shorten = (v) => {
    if (typeof v === 'string') return text(v);
    if (typeof v === 'bigint') return whole(v, String(v));
    if (v === null || typeof v !== 'object') { left -= 1; return v; }
    if (v.window === v || v instanceof Node) return v;
    if (['Error', 'RegExp', 'URL'].includes(kind(v))) return whole(v, String(v.stack || v));
    if (ArrayBuffer.isView(v) || kind(v) === 'ArrayBuffer') {
      if (v.byteLength <= left) { left -= v.byteLength; return v; }
      changed = true;
      return `[${v.byteLength} bytes of binary data left out]`;
    }
    if (path.has(v)) { changed = true; return '[circular]'; }
    path.add(v);
    let out = v;
    if (Array.isArray(v)) {
      out = [];
      for (const item of v) {
        if (left <= 0) { cut = true; break; }
        left -= 1;
        out.push(shorten(item));
      }
    } else if (kind(v) === 'Map') {
      changed = true;
      out = shorten(Array.from(v.entries()));
    } else if (kind(v) === 'Set') {
      changed = true;
      out = shorten(Array.from(v.values()));
    } else if (Object.keys(v).length > 0) {
      const entries = [];
      for (const key of Object.keys(v)) {
        if (left <= 0) { cut = true; break; }
        let item;
        try { item = v[key]; } catch (e) { continue; }
        entries.push([text(key), shorten(item)]);
      }
      out = Object.fromEntries(entries);
    } else if (kind(v) !== 'Date' && typeof v.toJSON === 'function') {
      out = shorten(v.toJSON());
    }
    path.delete(v);
    return out;
  };
  const kept = shorten(value);
  return [cut, cut || changed ? kept : value];
}"""


def cut_masked(text: str, mask: Callable[[str], str], longest: int, most: int) -> str:
    """At most ``most`` characters of ``text``, which was cut short in the page, with ``mask`` applied. The cut may
    have left the start of a value to mask at the end, where no mask finds it, so the end goes: ``longest``, the
    characters of the longest form masked, with :data:`CUT_MARGIN_CHARS` for what closes the JSON of a script's value
    after it, and more where masks inside that start made it longer (item 3841)."""
    end: int = longest + CUT_MARGIN_CHARS
    masked: str = mask(text)
    return masked[: max(len(masked) - max(end, len(mask(text[-end:]))), 0)][:most]


def told_cut(text: str) -> str:
    """``text``, what is kept of a page's or an element's text, with a last line that says it was cut."""
    return f"{text}\n[Dot cut the text here: it reads about {PAGE_TEXT_CHARS} characters of one at most]"


_VIEWPORT_SCRIPT: str = "() => [window.innerWidth, window.innerHeight]"
_CONSENT_BANNERS: str = ", ".join(
    (
        "#onetrust-banner-sdk",
        "#CybotCookiebotDialog",
        "#didomi-popup",
        ".qc-cmp2-container",
        "#usercentrics-root",
        "#truste-consent-track",
        ".osano-cm-window",
        ".klaro",
        ".fc-consent-root",
        "#cmpbox",
        ".cc-window",
        "#cookie-law-info-bar",
        ".cky-consent-container",
        "#iubenda-cs-banner",
        "#cmplz-cookiebanner-container",
        "#BorlabsCookieBox",
        "#cookiescript_injected",
        "[role='region'][aria-label*='cookie' i]",
        "[aria-modal='true'][aria-label*='cookie' i]",
        "[role='dialog'][aria-label*='cookie' i]",
        "[role='dialog'][aria-label*='consent' i]",
        "[role='dialog'][aria-label*='privacy' i]",
        "[role='dialog'][aria-label*='çerez' i]",
        "[role='alertdialog'][aria-label*='cookie' i]",
        "[id*='cookie-banner' i]",
        "[id*='cookie-consent' i]",
        "[class*='cookie-banner' i]",
        "[class*='cookie-consent' i]",
        "[class*='cookiebanner' i]",
        "[id*='consent-banner' i]",
        "[class*='consent-banner' i]",
    )
)
_DECLINE_BUTTON: re.Pattern[str] = re.compile(  # flags go in the argument: Playwright turns this into a JS RegExp
    r"reject all|decline all|deny all|reject|decline|refuse|necessary only|only necessary|essential only"
    r"|only essential|continue without accepting|do not accept|don't accept"
    r"|tümünü reddet|reddet|yalnızca gerekli|sadece gerekli|kabul etmeden devam"
    r"|alle ablehnen|ablehnen|nur notwendige|tout refuser|refuser|continuer sans accepter"
    r"|rechazar todo|rechazar|rifiuta tutto|rifiuta|alles weigeren|weigeren",
    re.IGNORECASE,
)
# Playwright's log line for a click another element takes: ``- <div id="modal">…</div> intercepts pointer events``, or
# ``- <p>Deals</p> from <div role="dialog">…</div> subtree intercepts pointer events``.
_INTERCEPTOR: re.Pattern[str] = re.compile(
    r"- (<[^\n]+?>)(?:…</[\w-]+>)?(?: from (<[^\n]+?>)(?:…</[\w-]+>)? subtree)? intercepts pointer events"
)
_COVERING_CHARS: int = 160
# The steps that press an element with the pointer, which something in front of it can take, and those of them that
# go through the element's own label when that is what lies in front (a double or right press on a label means
# nothing a person would do).
_PRESSES: frozenset[str] = frozenset({"click", "double_click", "right_click", "check", "uncheck"})
_LABEL_PRESSES: frozenset[str] = frozenset({"click", "check", "uncheck"})
# How long each of a press's two looks waits for its element to take it before the step itself waits its whole time
# (``action_timeout_s``): the same thing still in front of it on both looks is said at once. On the owner's Dot, 24
# presses of a week waited 8 s each to be told so (2026-11-13); a cover that goes or changes between the looks (an
# animation, a toast, a loading mask, a cookie banner its decliner closes) leaves the press to wait as before.
_COVER_LOOK_MS: int = 1500
_COVER_LOOKS: int = 2
# Whether what lies in front of the middle of an element is its own label (``target`` the element): a styled checkbox or
# radio, whose field hides under the label drawn over it. Only the label whose control the element is, and only where
# no other control (a link of the label's text, a button) is the point's: a press there would go to that one. Looked up
# in the element's own root, a shadow root's for a control of a web component; an element of no size has no middle.
_OWN_LABEL_SCRIPT: str = """(target) => {
  const box = target.getBoundingClientRect();
  const root = target.getRootNode();
  if (!root.elementFromPoint || box.width <= 0 || box.height <= 0) return false;
  const hit = root.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
  if (!hit) return false;
  const control = hit.closest('a, button, input, select, textarea, [role=button], [role=link]');
  if (control !== null && control !== target) return false;
  const label = hit.closest('label');
  return label !== null && label.control === target;
}"""
_CONSENT_HANDLER_TIMES: int = 6
_CONSENT_CLICK_TIMEOUT_MS: float = 2000.0


# Playwright's log of a press: it says that it tries the press, and, once the element is shown, still and takes the
# pointer, that it makes it. A log with the first and without the second is of a press that never reached the page.
# Only the actions whose making Playwright logs are read so (a click, which a check and an uncheck are too, a double
# click, a hover, a tap): it never says that it makes a fill, so a fill that failed stays one that may have gone out.
_PRESS_TRIED: re.Pattern[str] = re.compile(r"attempting (click|dblclick|hover|tap) action")
_PRESS_MADE: str = "performing {} action"
# The key of a failed call's context that says so (item 1158): such a step was not sent.
NEVER_PRESSED: str = "never_pressed"


def never_pressed(log: str) -> bool:
    """Whether Playwright's ``log`` of a failed press says that it tried the press and never made it (the element
    was not shown and still in time, nor, for a click, enabled: hidden, a button that stayed disabled, one that kept
    moving; a hover does not wait for its element to be enabled): nothing went to the page."""
    tried: re.Match[str] | None = _PRESS_TRIED.search(log)
    return tried is not None and _PRESS_MADE.format(tried.group(1)) not in log


# The key of a failed call's context for a press Playwright made and nothing is said to have taken afterwards (item
# 3684): it may have landed, whatever an earlier try's log says lay in front of its element.
MAY_HAVE_LANDED: str = "may_have_landed"
# Playwright's log of a drag's first half, once the pointer goes down on what is dragged.
_DRAG_PRESSED: str = "performing move and down action"


def press_may_have_landed(log: str) -> bool:
    """Whether Playwright's ``log`` of a failed press has the press made with no other element taking it after. A press
    another element took is logged as made and then as intercepted, and tried again. A drag that pressed may have
    landed whatever its log says next: the button is let go where the pointer stands when the drag fails
    (:func:`_drag_ref`), which can be a drop or a click."""
    if _DRAG_PRESSED in log:
        return True
    tried: re.Match[str] | None = _PRESS_TRIED.search(log)
    if tried is None:
        return False
    made: int = log.rfind(_PRESS_MADE.format(tried.group(1)))
    return made >= 0 and _INTERCEPTOR.search(log, made) is None


def _failure(message: str, page: Page, fields: dict[str, str | None], error: PlaywrightError) -> BrowserError:
    """The error for a failed call; when another element took the click, ``covered_by`` names it, and a press that
    never reached the page is marked (:data:`NEVER_PRESSED`); both are read from the whole Playwright log, before
    the log is shortened."""
    raw: str = str(error)
    covering: re.Match[str] | None = _INTERCEPTOR.search(raw)
    context: dict[str, str | None] = {**fields, "url": page.url, "error": truncate_middle(raw, _ERROR_CHARS)}
    if covering is not None:
        # A covering text names the element whose subtree it belongs to, which is the one to close.
        context["covered_by"] = truncate_middle(covering.group(2) or covering.group(1), _COVERING_CHARS)
    if never_pressed(raw):
        context[NEVER_PRESSED] = "true"
    if press_may_have_landed(raw):
        context[MAY_HAVE_LANDED] = "true"
    return BrowserError(message, context)


def _document_replaced(error: PlaywrightError) -> bool:
    """Whether ``error`` means the page navigated while a call was running, so the call may be repeated once."""
    message: str = str(error)
    return "Execution context was destroyed" in message or "navigat" in message.lower()


# How many documents a read goes through when each is replaced under it (item 752): a sign-in hops through several
# pages by itself (entra.microsoft.com, login.microsoftonline.com, its error page, back), and a read that met the second
# hop failed the whole call. How long it waits for each new document to be parsed before it reads again.
_NAVIGATION_TRIES: int = 5
_NEW_DOCUMENT_WAIT_MS: int = 5000


async def _again_after_navigation[T](page: Page, what: str, call: Callable[[], Awaitable[T]]) -> T:
    """Run ``call``; while the document is replaced under it (a page that sends itself on, a sign-in's chain of
    redirects), wait for the new document to be parsed and run it again there, :data:`_NAVIGATION_TRIES` times at
    most. Any other failure, or the last, fails at once."""
    for attempt in range(1, _NAVIGATION_TRIES + 1):
        try:
            return await call()
        except PlaywrightError as error:
            if attempt == _NAVIGATION_TRIES or not _document_replaced(error) or page.is_closed():
                raise _failure(what, page, {"attempts": str(attempt)}, error) from error
            _log.info("browser_document_replaced", what=what, attempt=attempt, url=truncate_middle(page.url, 200))
        with contextlib.suppress(PlaywrightError):
            await page.wait_for_load_state("domcontentloaded", timeout=_NEW_DOCUMENT_WAIT_MS)
    raise AssertionError("unreachable")


# The part of a page a snapshot falls back to when the whole is too heavy for it (item 743): the biggest element around
# the middle of the window that holds at most this many elements, found by sampling the window on a grid.
_PARTIAL_BUDGET: int = 3000
# How many times the snapshot's own time the naming of the part may wait for the page to finish the whole snapshot that
# timed out (item 923): a page whose whole takes up to about three times that time still gives a part.
_PARTIAL_WAIT_TIMES: int = 2
_PARTIAL_ROOT_SCRIPT: str = """(budget) => {
  const count = (node) => node.getElementsByTagName('*').length;
  const chunks = new Map();
  for (let column = 0; column < 6; column++) {
    for (let row = 0; row < 4; row++) {
      let node = document.elementFromPoint(innerWidth * (2 * column + 1) / 12, innerHeight * (2 * row + 1) / 8);
      while (node && node.parentElement && count(node.parentElement) <= budget) node = node.parentElement;
      if (node) chunks.set(node, (chunks.get(node) || 0) + 1);
    }
  }
  let best = null;
  for (const [node, seen] of chunks) {
    const better = best === null || seen > chunks.get(best)
      || (seen === chunks.get(best) && count(node) > count(best));
    if (better) best = node;
  }
  if (best === null || best === document.documentElement || best === document.body) return null;
  const path = [];
  for (let node = best; node && node !== document.documentElement; node = node.parentElement) {
    const siblings = node.parentElement ? Array.from(node.parentElement.children) : [];
    path.unshift(node.tagName.toLowerCase() + ':nth-child(' + (siblings.indexOf(node) + 1) + ')');
  }
  return {selector: 'html > ' + path.join(' > '), elements: count(best) + 1, tag: best.tagName.toLowerCase()};
}"""


class PageLines(NamedTuple):
    """What :func:`capture_page` read: the lines of the snapshot and, when the page was too heavy for a snapshot of the
    whole and only a part was read, a sentence that says which, and lines naming drawn frames left unread (4265)."""

    lines: tuple[SnapshotLine, ...]
    partial: str = ""
    unread: tuple[str, ...] = ()


# A child frame that replaced its document this many times in two seconds never rests (item 4265): beside a drawn
# one the snapshot waits at most _RESTLESS_CAP_MS, and the frames a read left unread are named when it spent most of
# the limit it had, whichever read it was.
_RESTLESS_NAVS: int = 3
_RESTLESS_CAP_MS: int = 1000
_NAMING_SHARE: float = 0.9
_UNDRAWN_PX: float = 4.0  # a frame of no size is laid out 4 by 4, so that is not drawn either
# What a host may look like in a note of Dot's: anything else a page wrote is not said (item 4265).
_HOST_SHAPE: re.Pattern[str] = re.compile(r"[a-z0-9-]{1,63}(\.[a-z0-9-]{1,63}){0,8}")


def _host_of(address: str) -> str:
    """The host of ``address`` when it looks like one, else ``""``: an address a page wrote may not parse at all
    (``http://[``) or carry words of its own where the host stands, and neither reaches a note of Dot's."""
    try:
        host: str = urlsplit(address).hostname or ""
    except ValueError:
        return ""
    return host if _HOST_SHAPE.fullmatch(host) else ""


async def _restless_drawn(page: Page, frame_navs: Mapping[int, Sequence[float]]) -> set[int]:
    """The drawn frames that never rest, asked side by side under one cap for the whole asking (item 4292): however
    many there are, the asking costs the cap once. A frame that cannot be asked in time counts as drawn, as before."""
    now: float = time.monotonic()
    asked: list[Frame] = [
        frame
        for frame in page.frames
        if frame is not page.main_frame
        and sum(at > now - 2.0 for at in frame_navs.get(id(frame), ())) >= _RESTLESS_NAVS
    ]
    until: float = now + _RESTLESS_CAP_MS / 1000

    async def drawn(frame: Frame) -> bool:
        try:
            element: ElementHandle = await asyncio.wait_for(frame.frame_element(), max(0.0, until - time.monotonic()))
            box = await asyncio.wait_for(element.bounding_box(), max(0.0, until - time.monotonic()))
        except (PlaywrightError, TimeoutError):
            return True
        return box is not None and (box["width"] > _UNDRAWN_PX or box["height"] > _UNDRAWN_PX)

    answers: list[bool] = await asyncio.gather(*(drawn(frame) for frame in asked))
    return {id(frame) for frame, is_drawn in zip(asked, answers, strict=True) if is_drawn}


def _left_unread(lines: tuple[SnapshotLine, ...]) -> list[SnapshotLine]:
    """The drawn frame lines the snapshot holds no content for (item 4265)."""
    found: list[SnapshotLine] = []
    for index, line in enumerate(lines):
        if line.role != "iframe" or line.ref is None or line.box is None:
            continue
        if line.box.width <= _UNDRAWN_PX and line.box.height <= _UNDRAWN_PX:
            continue
        end: int = next((j for j in range(index + 1, len(lines)) if lines[j].depth <= line.depth), len(lines))
        children: tuple[SnapshotLine, ...] = lines[index + 1 : end]
        if (line.nests and children) or any(c.name or c.inline or c.role not in ("", "generic") for c in children):
            continue  # an empty frame, or one whose content the snapshot holds
        found.append(line)
    return found


async def _unread_frames(
    page: Page, lines: tuple[SnapshotLine, ...], restless: set[int], budget_s: float
) -> tuple[str, ...]:
    """A line for each drawn frame left without content (item 4265), named from its own ref. All are asked side by
    side under ``budget_s`` for the whole naming (item 4292); one not asked in time is named from what is known."""
    candidates: list[SnapshotLine] = _left_unread(lines)
    until: float = time.monotonic() + budget_s

    async def note_of(line: SnapshotLine) -> str | None:
        left_ms: float = max(1.0, (until - time.monotonic()) * 1000)  # 0 would wait without an end
        try:
            handle: ElementHandle | None = await page.locator(f"aria-ref={line.ref}").element_handle(timeout=left_ms)
            frame: Frame | None = await handle.content_frame() if handle is not None else None
            src: str | None = None
            if handle is not None:
                src = await handle.get_attribute("src") or await handle.get_attribute("srcdoc")
        except PlaywrightTimeoutError:  # not asked in time: which frame it is is not known
            return (
                "a frame here keeps reloading: not read" if restless else "a frame here was not ready yet: look again"
            )
        except PlaywrightError:
            return None
        if frame is None or (frame.url in ("", "about:blank", "about:srcdoc") and not src):
            return None  # gone, or an empty frame with neither address nor source
        try:
            return await asyncio.wait_for(
                _frame_note(frame, src, id(frame) in restless), max(0.0, until - time.monotonic())
            )
        except TimeoutError:
            host: str = _host_of(frame.url) or _host_of(src or "")
            where: str = f"a frame at {host}" if host else "a frame here"
            return (
                f"{where} keeps reloading: not read"
                if id(frame) in restless
                else f"{where} was not ready yet: look again"
            )

    notes: list[str] = []
    for note in await asyncio.gather(*(note_of(line) for line in candidates)):
        if note is not None and note not in notes:
            notes.append(note)
    return tuple(notes)


async def _frame_note(frame: Frame, src: str | None, restless: bool) -> str | None:
    """The line naming one drawn frame left without content, or ``None`` when its document is there and holds no
    words (a canvas, empty boxes): that frame was read. A loaded frame whose words did not come is named (item
    4292). A frame still on its way has no address yet; its ``src`` names where it is going."""
    if not restless:
        try:
            await frame.wait_for_load_state("domcontentloaded", timeout=50)
        except PlaywrightError:
            pass  # still on its way: named below
        else:
            try:
                words: object = await asyncio.wait_for(
                    frame.evaluate("() => document.body ? document.body.innerText.trim() : ''"),
                    _RESTLESS_CAP_MS / 1000,
                )
            except (PlaywrightError, TimeoutError):
                words = "unread"  # its script is at work: the content did not come
            if not (isinstance(words, str) and words):
                return None
    host: str = _host_of(frame.url) or _host_of(src or "")
    where: str = f"a frame at {host}" if host else "a frame here"
    return f"{where} keeps reloading: not read" if restless else f"{where} was not ready yet: look again"


async def _partial_snapshot(page: Page, timeout_ms: int) -> tuple[str, str] | None:
    """The AI snapshot of the part of the page around the middle of the window (:data:`_PARTIAL_ROOT_SCRIPT`) and the
    sentence that says it is a part; ``None`` when no part smaller than the page can be named or it cannot be read
    either. Taking it replaces the ref table as a whole snapshot does, so its refs are the ones that work."""
    try:
        # The whole snapshot that timed out is not stopped in the page: it runs on to its end and anything asked of the
        # page waits behind it (item 923, measured with Chrome: a snapshot of 4.4 s given 1 s kept the page busy for
        # 1.4 s more). The naming of the part waits for that end too, so it gets :data:`_PARTIAL_WAIT_TIMES` times the
        # time of the whole; the part itself gets the same time as the whole, no more.
        async with asyncio.timeout(_PARTIAL_WAIT_TIMES * timeout_ms / 1000):
            root: object = await page.evaluate(_PARTIAL_ROOT_SCRIPT, _PARTIAL_BUDGET)
        if not isinstance(root, dict) or not isinstance(root.get("selector"), str):
            return None
        raw: str = await page.locator(root["selector"]).aria_snapshot(mode="ai", boxes=True, timeout=timeout_ms)
    except (PlaywrightError, TimeoutError) as error:
        _log.warning(
            "browser_partial_snapshot_failed",
            url=page.url,
            error=truncate_middle(str(error) or "timeout", _ERROR_CHARS),
        )
        return None
    note: str = (
        f"Partial view: the page was too heavy to read whole in {timeout_ms / 1000:g} s, so this holds only a part of "
        f"it, a <{root.get('tag')}> of {root.get('elements')} elements around the middle of the window. Its refs "
        "work; for the rest use browser_find or browser_read_text, or scroll and look again."
    )
    return raw, note


async def _capped_snapshot(page: Page) -> tuple[str | None, float]:
    """The read beside frames that never rest (item 4265): at most a second, and once more when that ran out, since the
    page has done most of the work by then (item 4292). ``None`` when neither gave one, which leaves it to the whole
    read; and how long the answer took, the first try with it."""
    started: float = time.monotonic()
    for _ in range(2):
        try:
            return await page.aria_snapshot(mode="ai", boxes=True, timeout=_RESTLESS_CAP_MS), time.monotonic() - started
        except PlaywrightError as error:
            _log.warning(
                "browser_capped_snapshot_failed",
                url=page.url,
                error=truncate_middle(str(error).splitlines()[0] if str(error) else "timeout", _ERROR_CHARS),
            )
            if not isinstance(error, PlaywrightTimeoutError):
                break
    return None, 0.0


async def capture_page(
    page: Page,
    timeout_ms: int,
    hide_secrets: bool,
    vault_filled: bool,
    held: Collection[HeldValue],
    frame_navs: Mapping[int, Sequence[float]],
) -> PageLines:
    """One AI snapshot with boxes, the options of collapsed dropdowns folded onto their lines. Taking it replaces the
    ref table of every frame, so refs always mean the latest. A page too heavy to be read within ``timeout_ms`` gives
    a snapshot of a part of it instead (item 743), and says so. Beside a drawn frame that never rests (item 4265)
    the snapshot waits at most a second and names the frames it left unread; otherwise a slow frame is waited for
    and read. With ``hide_secrets`` (every mode but yolo, item 467)
    the value of a field the page marks secret shows as ``[hidden]``; once a login was filled into the tab
    (``vault_filled``, item 621) so does the value of a field Dot filled it into, in every mode, and so does a field
    of a later document of the same origin that holds one of the values ``held`` (:func:`remark_held`)."""
    partial: str = ""
    unread: tuple[str, ...] = ()
    raw: str | None = None
    restless = await _restless_drawn(page, frame_navs) if frame_navs and timeout_ms > _RESTLESS_CAP_MS else set()
    # How long the read that answered took, and from when on its unread frames are named (item 4265): once it spent most
    # of its limit, and whatever it took after a capped read that failed beside a frame that never rests.
    named_from_s: float = _NAMING_SHARE * timeout_ms / 1000
    waited_s: float = 0.0
    if restless:
        raw, waited_s = await _capped_snapshot(page)
        # A capped read that fails falls to today's whole read, once, and its unread frames are named.
        named_from_s = 0.0 if raw is None else _NAMING_SHARE * _RESTLESS_CAP_MS / 1000
    if raw is None:
        started = time.monotonic()
        try:
            raw = await _again_after_navigation(
                page,
                "taking the page snapshot failed",
                lambda: page.aria_snapshot(mode="ai", boxes=True, timeout=timeout_ms),
            )
            waited_s = time.monotonic() - started
        except BrowserError as failed:
            part: tuple[str, str] | None = (
                await _partial_snapshot(page, timeout_ms) if "Timeout" in str(failed.context.get("error", "")) else None
            )
            if part is None:
                raise
            raw, partial = part
    if not partial and waited_s >= named_from_s:
        unread = await _unread_frames(page, parse_snapshot(raw), restless, _RESTLESS_CAP_MS / 1000)
    lines: tuple[SnapshotLine, ...] = parse_snapshot(raw)
    if vault_filled and held:
        await remark_held(page, held)
    if hide_secrets or vault_filled:
        lines = hide_values(lines, await secret_refs(page, filled_fields(lines), hide_secrets))
    return PageLines(fold_options(lines), partial, unread)


async def _count(locator: Locator) -> int:
    """How many elements ``locator`` names; ``TimeoutError`` when the page does not say within ``_COUNT_TIMEOUT_S``."""
    async with asyncio.timeout(_COUNT_TIMEOUT_S):
        return await locator.count()


async def _is_secret(page: Page, ref: str, every_secret: bool = True) -> bool:
    """Whether the field ``ref`` is marked secret, or (item 621) is one Dot filled a login into. With
    ``every_secret`` false it is the second alone that counts. A ref of another shape is never put into a selector, and
    a field that cannot be asked (gone since the snapshot, its frame closed, too slow) counts as secret: a value is
    never shown for want of an answer."""
    if _REF_FORMAT.fullmatch(ref) is None:
        return True
    locator: Locator = page.locator(f"aria-ref={ref}")
    try:
        if await _count(locator) == 0:
            _log.warning("browser_field_unreadable", ref=ref, url=page.url, error="gone since the snapshot")
            return True
        marking: object = await locator.evaluate(_FIELD_MARKING_SCRIPT, timeout=_FIELD_PROBE_TIMEOUT_MS)
    except TimeoutError:
        _log.warning("browser_field_unreadable", ref=ref, url=page.url, error="the page did not answer in time")
        return True
    except PlaywrightError as error:
        _log.warning("browser_field_unreadable", ref=ref, url=page.url, error=str(error))
        return True
    if isinstance(marking, str) and _VAULT_MARK in marking.split():
        return True
    return every_secret and secret_kind(marking) is not None


async def secret_refs(page: Page, fields: tuple[SnapshotLine, ...], every_secret: bool = True) -> frozenset[str]:
    """The refs of ``fields`` that the page marks secret (item 467) and those Dot filled a login into (item 621), each
    field asked by its own ref, :data:`_FIELDS_ASKED_AT_ONCE` at a time; with ``every_secret`` false, the second
    alone. A field not asked within :data:`_FIELDS_ASK_S` counts as secret, as one that does not answer. What the page
    is like now does not decide for the snapshot taken before: a field added and taken away since, in a frame that went
    or not, is gone, and so is hidden; only the field the snapshot showed answers for its value."""
    refs: list[str] = [field.ref for field in fields if field.ref is not None]
    turns: asyncio.Semaphore = asyncio.Semaphore(_FIELDS_ASKED_AT_ONCE)
    until: float = time.monotonic() + _FIELDS_ASK_S

    async def answer(ref: str) -> bool | None:
        async with turns:
            return None if time.monotonic() > until else await _is_secret(page, ref, every_secret)

    answers: list[bool | None] = await asyncio.gather(*(answer(ref) for ref in refs))
    if None in answers:
        _log.warning(
            "browser_fields_not_all_asked", fields=len(refs), not_asked=answers.count(None), url=page.url,
            seconds=_FIELDS_ASK_S,
        )  # fmt: skip
    return frozenset(ref for ref, secret in zip(refs, answers, strict=True) if secret is not False)


def _held_core(text: str) -> str:
    """``text`` as its letters and digits alone, in one case: how a page writes a number, an expiry or a code (``4242
    4242``, ``08 / 39``) does not make it another value."""
    return "".join(char for char in text.casefold() if char.isalnum())


def _holding(values: object, wanted: frozenset[str]) -> list[int]:
    """The places in ``values`` (what each field of a document holds, :data:`_FIELD_VALUES_SCRIPT`) of a field that
    holds one of ``wanted``."""
    if not isinstance(values, list):
        return []
    return [
        index
        for index, candidates in enumerate(values)
        if isinstance(candidates, list)
        and any(isinstance(candidate, str) and _held_core(candidate) in wanted for candidate in candidates)
    ]


_BLANK_DOCUMENTS: frozenset[str] = frozenset({"", "about:blank", "about:srcdoc"})


def document_of(frame: Frame) -> str | None:
    """The address of the document ``frame`` shows, for telling which site it is of: its own; for a blank one
    (``about:blank`` and ``about:srcdoc`` are made by a script of the frame they lie in, and are of its site) that of
    the frame it lies in, and so on up; for a blob (``blob:https://site/id``) the address it was made at. ``None`` when
    no document can be named: a blank main frame (a tab just opened, whose opener is not known here) or a frame that is
    gone. Nothing is done by what a value is to a document of which no site is named."""
    current: Frame | None = frame
    while current is not None:
        address: str = current.url.removeprefix("blob:")
        if address not in _BLANK_DOCUMENTS:
            return address
        current = current.parent_frame
    return None


@contextlib.asynccontextmanager
async def _session_of(page: Page) -> AsyncIterator[CDPSession]:
    """A DevTools session with the tab of ``page``, for a question or two. Letting it go waits for a navigation under
    way, so that is bounded, as :func:`go_back` has it."""
    cdp: CDPSession = await page.context.new_cdp_session(page)
    try:
        yield cdp
    finally:
        with contextlib.suppress(PlaywrightError, TimeoutError):
            async with asyncio.timeout(_BACK_DETACH_S):
                await cdp.detach()


async def forget_history(page: Page) -> None:
    """Have the tab forget each place of its history but the one it is at (item 4459): nothing goes back to them, and no
    page reads what an earlier one of its origin left there (``navigation.entries()`` gives the address and the state of
    each)."""
    try:
        async with asyncio.timeout(_ELEMENT_TIMEOUT_S), _session_of(page) as cdp:
            await cdp.send("Page.resetNavigationHistory")
    except (PlaywrightError, TimeoutError) as error:
        raise BrowserError(
            "the tab's history could not be emptied; wait, then try again",
            {"url": page.url, "error": type(error).__name__},
        ) from error


# What a document reads of the tab's session storage, by each entry's number: a plain read of it leaves out one that is
# named as something of the storage's own is (``key``, ``length``). A document of no origin has none.
_STORED: str = """self.origin === 'null' ? [] : Array.from({ length: sessionStorage.length },
  (_, n) => [sessionStorage.key(n), sessionStorage.getItem(sessionStorage.key(n))])"""
_LOOK_TITLE: str = "Dot looks"


async def stored_for(page: Page, origin: SameOrigin) -> JsonValue:
    """What the tab of ``page`` keeps in its session storage for ``origin`` (item 4459), read in an empty page that Dot
    answers itself there, so that the site is not asked and no script of it takes a copy out first. ``None`` when
    another page came in its place, or none."""

    def asked(url: str) -> bool:
        return origin(url)

    async def answer(route: Route) -> None:
        await route.fulfill(status=200, content_type="text/html", body=f"<!doctype html><title>{_LOOK_TITLE}</title>")

    try:
        async with asyncio.timeout(_ELEMENT_TIMEOUT_S), _session_of(page) as cdp:
            await page.route(asked, answer)
            # A worker that the site registered in the sign-in window would answer in Dot's place.
            await cdp.send("Network.enable")
            await cdp.send("Network.setBypassServiceWorker", {"bypass": True})
            await page.goto(origin.address, wait_until="domcontentloaded")
            at, title, entries = await page.evaluate(f"() => [self.origin, document.title, {_STORED}]")
            return entries if title == _LOOK_TITLE and origin(at) else None
    except (PlaywrightError, TimeoutError) as error:
        _log.warning("browser_storage_untold", url=origin.address, error=truncate_middle(str(error), _ERROR_CHARS))
        return None
    finally:
        with contextlib.suppress(PlaywrightError):
            await page.unroute(asked, answer)


async def _tells(frame: Frame, script: str, given: str | None) -> JsonValue:
    """What ``script`` gives of the tab in the document of ``frame``. Raises when it does not say."""
    try:
        async with asyncio.timeout(_ELEMENT_TIMEOUT_S):
            said: object = await frame.evaluate(script, given)
    except (PlaywrightError, TimeoutError) as error:
        raise BrowserError(
            "the page did not say what the tab keeps; wait, then try again",
            {"url": frame.url, "error": type(error).__name__},
        ) from error
    told: JsonValue = json.loads(json.dumps(said, default=str))
    return told


async def stored_in(frame: Frame) -> JsonValue:
    """What the document of ``frame`` reads of the tab's session storage."""
    return await _tells(frame, f"() => {_STORED}", None)


async def window_name(page: Page) -> str:
    """The name of the window of ``page``, none when it does not say."""
    with contextlib.suppress(BrowserError):
        return str(await _tells(page.main_frame, "() => window.name", None))
    return ""


async def unname_window(page: Page, before: str) -> None:
    """Empty the name of the window of ``page``, a blank one, unless it is the one it had ``before``."""
    await _tells(page.main_frame, "(before) => { if (window.name !== before) window.name = ''; }", before)


async def remark_held(page: Page, held: Collection[HeldValue]) -> None:
    """Mark again every field that holds a value Dot filled into the tab, in each document of the origin the value was
    typed into (item 621): the page and its frames, a frame of another origin never looked into. A tab that goes back
    or forward is in a new document, whose fields Chrome, or the page's own script, may fill with the value again,
    without Dot's mark: a field that holds one of the values (their letters and digits alone compared, none shorter
    than :data:`_HELD_FROM_CHARS`) is marked as it was filled, so that every view hides its value and every screenshot
    covers it. What is compared stays in Dot: the values never go into the page, and no script runs in a document that
    was not given them: by which of its fields Dot marked, a page that never held a value would read it. The script is
    told the address the frame had when Dot read it and touches no field of a document that is another by then (a frame
    that moves between the reading and the script is one Dot has not looked at). A frame that does not answer in time
    is left and the log says so; the view asks each of its fields about its mark all the same, and a field that cannot
    be asked counts as secret."""
    await _any_field_holds(page, [one for one in held if one.typed], mark=True)


async def _any_field_holds(page: Page, held: Collection[HeldValue], mark: bool) -> bool:
    """Whether a field of ``page`` holds one of ``held``, in the documents each covers, or a frame did not say; with
    ``mark`` each such field is marked."""
    work: list[Awaitable[bool]] = []
    for frame in page.frames:
        if frame.is_detached():
            continue
        expected: str = frame.url
        document: str | None = document_of(frame)
        if document is None:
            continue
        wanted: frozenset[str] = frozenset(
            core
            for core in (_held_core(one.value) for one in held if one.covers(document))
            if len(core) >= _HELD_FROM_CHARS
        )
        if wanted:
            work.append(_remark_frame(frame, expected, wanted, mark))
    return any(await asyncio.gather(*work))


async def _remark_frame(frame: Frame, expected: str, wanted: frozenset[str], mark: bool = True) -> bool:
    """:func:`_any_field_holds` in one frame, which has :data:`_FIELD_PROBE_TIMEOUT_MS` twice over to answer.
    ``expected`` is the address the frame had when Dot read it: the script returns before it touches a field if the
    document is another."""
    try:
        async with asyncio.timeout(2 * _FIELD_PROBE_TIMEOUT_MS / 1000):
            fields: JSHandle = await frame.evaluate_handle(_ALL_FIELDS_SCRIPT, expected)
            try:
                if await fields.evaluate("(found) => found === null"):
                    _log.debug("browser_frame_moved", url=truncate_middle(expected, _ERROR_CHARS))
                    return True
                found: list[int] = _holding(await fields.evaluate(_FIELD_VALUES_SCRIPT), wanted)
                if found and mark:
                    await fields.evaluate(_REMARK_SCRIPT, found)
                return bool(found)
            finally:
                await fields.dispose()
    except (PlaywrightError, TimeoutError) as error:
        _log.warning(
            "browser_fields_not_checked",
            url=truncate_middle(frame.url, _ERROR_CHARS),
            error=truncate_middle(str(error), _ERROR_CHARS),
        )
        return True


async def page_title(page: Page) -> str:
    return await _again_after_navigation(page, "reading the page title failed", page.title)


class _PageSilent(PlaywrightTimeoutError):
    """The page answered nothing within the bound (:func:`_answer`), told as :class:`TabSilentError`."""


async def _answer(page: Page, timeout_ms: int) -> None:
    """The page answers a call within ``timeout_ms``, or :class:`_PageSilent` says it is stuck."""
    try:
        async with asyncio.timeout(timeout_ms / 1000):
            await page.evaluate("1")
    except TimeoutError as error:
        raise _PageSilent(
            f"the tab did not answer within {timeout_ms / 1000:g} s: its page is stuck, or Chrome is overloaded. Close "
            "this tab (browser_close_tab) and open the page in a new one"
        ) from error


def _told_silent(error: BrowserError) -> BrowserError:
    """``error`` as :class:`TabSilentError` when the page answered nothing (:class:`_PageSilent`), else as it is."""
    if isinstance(error.__cause__, _PageSilent):
        return TabSilentError(error.message, error.context)
    return error


async def _wait_quiet(page: Page, quiet_ms: int, max_ms: int, timeout_ms: int) -> None:
    """The document parsed, then quiet for ``quiet_ms`` (at most ``max_ms``). A tab whose page answers nothing at all
    within ``timeout_ms`` is told apart from one still parsing (item 753): a page stuck in a script, or a Chrome that
    stopped answering, was reported as a document not yet parsed. A page busy for a while (a heavy app starting on a
    loaded Mac) has the whole ``timeout_ms`` to answer, as before; the parse has what is left of it."""
    started: float = time.monotonic()
    await _answer(page, timeout_ms)
    try:
        async with asyncio.timeout(max(timeout_ms / 1000 - (time.monotonic() - started), 0.001)):
            await page.evaluate(_PARSED_SCRIPT)
    except TimeoutError as error:
        raise PlaywrightTimeoutError(f"the document was not parsed within {timeout_ms} ms") from error
    try:
        # The script ends itself after max_ms; the bound is for a page that stops answering while it waits.
        async with asyncio.timeout((max_ms + timeout_ms) / 1000):
            await page.evaluate(_QUIET_SCRIPT, [quiet_ms, max_ms])
    except TimeoutError as error:
        raise PlaywrightTimeoutError(
            f"the tab stopped answering while the page settled ({max_ms} ms at most)"
        ) from error


async def wait_dom_quiet(page: Page, quiet_ms: int, max_ms: int, timeout_ms: int) -> None:
    """Wait for DOMContentLoaded and then for a DOM quiet window (never ``networkidle``, which analytics defeat). A tab
    whose page answers nothing raises :class:`TabSilentError`, a page that answers and does not settle in time
    :class:`BrowserError` (item 954): the caller may still read the one, not the other."""
    try:
        await _again_after_navigation(
            page,
            "waiting for the page to settle failed",
            lambda: _wait_quiet(page, quiet_ms, max_ms, timeout_ms),
        )
    except BrowserError as error:
        raise _told_silent(error) from error.__cause__


async def tab_answers(page: Page, timeout_ms: int) -> None:
    """The page of a tab answers a call within ``timeout_ms`` (a document replaced under the call is asked again), or
    :class:`TabSilentError` says it is stuck (item 2079): asked before a wait for a navigation to commit, so that a tab
    that answers nothing is said after one bound rather than after that wait and another."""
    try:
        await _again_after_navigation(page, "asking the tab failed", lambda: _answer(page, timeout_ms))
    except BrowserError as error:
        raise _told_silent(error) from error.__cause__


# What a step that should change the page did to it (item 739): how many changes the page's documents have had since
# Dot first asked (a MutationObserver of each frame's document), the alerts and live regions it shows, and the fields
# it marks invalid with what it says of each. Read in every frame, as a control may be in one.
_PULSE_SCRIPT: str = """() => {
  const w = window;
  if (!w.__dotPulse) {
    // `last` is when the page last changed (item 1744): a page that changes by itself tells nothing by a change.
    w.__dotPulse = { changes: 0, last: null };
    try {
      const changed = (count) => { w.__dotPulse.changes += count; w.__dotPulse.last = performance.now(); };
      new MutationObserver((list) => changed(list.length))
        .observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
      // What changes a page with no mutation: a box ticked, a field typed in, a <details> opened.
      for (const kind of ["input", "change", "toggle"]) {
        document.addEventListener(kind, () => changed(1), true);
      }
    } catch (error) { w.__dotPulse.changes = -1; }
  }
  const quiet = w.__dotPulse.last === null ? null : performance.now() - w.__dotPulse.last;
  const shown = (el) => { const box = el.getBoundingClientRect(); return box.width > 0 && box.height > 0; };
  const words = (el) => (el.innerText || el.textContent || "").trim().replace(/\\s+/g, " ").slice(0, 160);
  const alerts = [...document.querySelectorAll("[role=alert], [aria-live=assertive], [aria-live=polite]")]
    .filter(shown).map(words).filter(Boolean).slice(0, 8);
  const invalid = [...document.querySelectorAll(
    "[aria-invalid=true], input:invalid, select:invalid, textarea:invalid"
  )].filter(shown).slice(0, 8).map((el) => {
    const label = (el.labels && el.labels[0] ? words(el.labels[0]) : "") || el.getAttribute("aria-label")
      || el.getAttribute("name") || el.getAttribute("placeholder") || el.tagName.toLowerCase();
    return `${label.slice(0, 60)}: ${(el.validationMessage || "invalid").slice(0, 120)}`;
  });
  // Where the keyboard is, when that is a field (item 1142): a click at a pixel has no ref, so the focus check of a
  // ref click cannot see it. The path tells fields apart; the caret tells two clicks in one field apart. A button,
  // and the page itself, are not a field.
  const focusOf = () => {
    let field = document.activeElement;
    if (field && field.shadowRoot && field.shadowRoot.activeElement) field = field.shadowRoot.activeElement;
    if (!field || field === document.body || field === document.documentElement) return "";
    const takes = field.isContentEditable || (typeof field.matches === "function" && field.matches(
      "input:not([type=button]):not([type=submit]):not([type=reset]):not([type=image]), textarea, select"
    ));
    if (!takes) return "";
    const path = [];
    let node = field;
    while (node && node.parentElement) {
      path.push(Array.prototype.indexOf.call(node.parentElement.children, node));
      node = node.parentElement;
    }
    let caret = "";
    try {
      if (typeof field.selectionStart === "number") caret = `${field.selectionStart}:${field.selectionEnd}`;
      else if (field.tagName === "SELECT") caret = String(field.selectedIndex);
    } catch (error) { caret = ""; }
    if (!caret && field.isContentEditable) {
      const sel = field.ownerDocument.getSelection();
      if (sel && sel.rangeCount && field.contains(sel.anchorNode)) {
        caret = `${sel.anchorOffset}:${sel.focusOffset}`;
      }
    }
    return `${path.join(".")}:${caret}`;
  };
  return { changes: w.__dotPulse.changes, alerts, invalid, focus: focusOf(), quiet };
}"""
_PULSE_FRAMES: int = 10
_PULSE_TIMEOUT_S: float = 1.0


@dataclass(frozen=True, slots=True)
class Pulse:
    """The page as :data:`_PULSE_SCRIPT` reads it: the changes its documents had (``None`` when one could not be
    read, which then counts as a change), what it shows of alerts and invalid fields, and where the keyboard is in
    each frame when that is a field (``focus``, empty for a frame whose keyboard is not in one; item 1142), and how
    long ago it last changed (``quiet_ms``)."""

    changes: int | None
    alerts: tuple[str, ...]
    invalid: tuple[str, ...]
    focus: tuple[str, ...] = ()
    # How long ago, in milliseconds, any frame read last changed (item 1744): ``None`` when none changed since Dot first
    # asked, which says nothing of what came before.
    quiet_ms: float | None = None


def focus_landed(before: tuple[str, ...], after: tuple[str, ...]) -> bool:
    """Whether the keyboard is in a field it was not in, caret included (item 1142).

    An empty slot is not a field: the page itself, or a button. A field that stays put, caret included, is not a
    landing, and neither is the keyboard leaving a field. Frames line up in the order they were read; a field that
    shows up in one that had none is a landing."""
    for index in range(max(len(before), len(after))):
        was: str = before[index] if index < len(before) else ""
        now: str = after[index] if index < len(after) else ""
        if now and now != was:
            return True
    return False


async def page_pulse(page: Page) -> Pulse:
    """What :data:`_PULSE_SCRIPT` reads of ``page``'s first :data:`_PULSE_FRAMES` frames, summed (item 739)."""
    frames: list[Frame] = [frame for frame in page.frames if not frame.is_detached()][:_PULSE_FRAMES]

    async def one(frame: Frame) -> object:
        try:
            async with asyncio.timeout(_PULSE_TIMEOUT_S):
                return await frame.evaluate(_PULSE_SCRIPT)
        except (TimeoutError, PlaywrightError):
            return None

    answers: list[object] = list(await asyncio.gather(*(one(frame) for frame in frames)))
    changes: int | None = 0
    alerts: list[str] = []
    invalid: list[str] = []
    focus: list[str] = []
    quiet: list[float] = []
    for answer in answers:
        # One slot per frame, in order, so a frame that cannot be read does not shift the field of the next.
        if not isinstance(answer, dict) or not isinstance(answer.get("changes"), int) or answer["changes"] < 0:
            changes = None
            focus.append("")
            continue
        if changes is not None:
            changes += answer["changes"]
        alerts.extend(str(one) for one in answer.get("alerts") or [] if isinstance(one, str))
        invalid.extend(str(one) for one in answer.get("invalid") or [] if isinstance(one, str))
        where: object = answer.get("focus")
        focus.append(where if isinstance(where, str) else "")
        since: object = answer.get("quiet")
        if isinstance(since, int | float):
            quiet.append(float(since))
    return Pulse(
        changes=changes,
        alerts=tuple(dict.fromkeys(alerts)),
        invalid=tuple(dict.fromkeys(invalid)),
        focus=tuple(focus),
        quiet_ms=min(quiet) if quiet else None,
    )


# Whether the element a click named now has the focus as a field that takes input (a text field, a box, a dropdown,
# an edited element), itself, inside it or as the field of its label: a change no element of the page shows.
_HOLDS_FIELD_FOCUS_SCRIPT: str = """(el) => {
  const focused = el.ownerDocument.activeElement;
  if (!focused || !(focused === el || el.contains(focused) || el.control === focused)) return false;
  return focused.isContentEditable || focused.matches(
    "input:not([type=button]):not([type=submit]):not([type=reset]):not([type=image]), textarea, select"
  );
}"""


async def holds_field_focus(page: Page, ref: str) -> bool:
    """Whether the element ``ref`` names took the focus as a field (:data:`_HOLDS_FIELD_FOCUS_SCRIPT`, item 739): a
    click that focused a text field or opened a dropdown changed the page. ``False`` when that cannot be read."""
    try:
        target: Locator = await live_locator(page, ref, "click")
        async with asyncio.timeout(_PULSE_TIMEOUT_S):
            return await target.evaluate(_HOLDS_FIELD_FOCUS_SCRIPT) is True
    except (TimeoutError, PlaywrightError, BrowserError):
        return False


async def let_page_turn(page: Page, timeout_ms: int) -> None:
    """Let ``page`` take one turn of its event loop (item 342). When it has, Chrome has told what a step set off at once
    or for right after it: a dialog, a file chooser, a navigation in the document, a tab it made for the page. A
    navigation the step started has committed too, as Playwright holds a call into a page with a navigation under way
    until it commits (measured: a link that answers in 300 ms holds the turn about as long). A page that navigates or
    closes under the turn has moved on, which is what the turn waits for; one still busy after ``timeout_ms`` is let
    be, and the next step meets it as it is."""
    try:
        async with asyncio.timeout(timeout_ms / 1000):
            await page.evaluate(_TURN_SCRIPT)
    except TimeoutError:
        _log.warning("browser_page_turn_slow", url=truncate_middle(page.url, _ERROR_CHARS), waited_ms=timeout_ms)
    except PlaywrightError as error:
        if not page.is_closed() and _CONTEXT_DESTROYED not in str(error):
            raise _failure("waiting for the page to take its turn failed", page, {}, error) from error


# A navigation Chrome cut off before it committed ("net::ERR_ABORTED"): a redirect, a script or the site's own meta
# refresh started another one. The tab may already stand on the page it was sent to (item 1296).
_ABORTED: str = "net::ERR_ABORTED"
# How long, after such a cut, the tab is given to commit the page that cut it, and to parse it.
_ABORT_COMMIT_MS: int = 2000
_ABORT_PARSE_MS: int = 5000
# What a tab shows that is no page the run was sent to: its blank start, or Chrome's own error page.
_NO_PAGE: tuple[str, ...] = ("", "about:blank", "chrome-error://")


@dataclass(frozen=True, slots=True)
class Navigation:
    """How a navigation ended: the HTTP status of the page (``None`` when it started a download or the status is not
    known), and, when Chrome cut the navigation off and the tab stood on another real page, that page's address."""

    status: int | None
    redirected_to: str | None = None


# Chrome's own error page in place of a page whose server answered an error status with an empty body (a site that
# refuses a reader with a bare 403, an address that is not there with a bare 404), and of a host the DNS does not know.
_EMPTY_ERROR_PAGE: str = "net::ERR_HTTP_RESPONSE_CODE_FAILURE"
_NAME_NOT_RESOLVED: str = "net::ERR_NAME_NOT_RESOLVED"


def navigation_failure_words(error: str, status: int | None) -> str:
    """What a failed navigation says first, from Chrome's ``error`` and the HTTP ``status`` of the page's answer
    (``None`` when none came): the cause when Chrome's error names one the run can act on, an address that is not there
    or a site that refuses, rather than the bare "navigation failed" a run met and tried the same address again on
    (item 2418)."""
    if _NAME_NOT_RESOLVED in error:
        return "the host name could not be resolved"
    if _EMPTY_ERROR_PAGE in error and status is not None:
        return f"the page got HTTP {status} and an empty body"
    return "navigation failed"


def _is_page(url: str) -> bool:
    return not any(url == mark if mark in ("", "about:blank") else url.startswith(mark) for mark in _NO_PAGE)


async def _landed_after_abort(
    page: Page, before: str, committed: list[str], commit_seen: asyncio.Event, timeout_ms: int
) -> str | None:
    """The address of the real page the tab stands on after Chrome cut a navigation off, ``None`` when it stands on
    none (it is where it was, blank, or on Chrome's error page). The page that cut the navigation off is given a moment
    to commit and to be parsed (bounded: this is the failure path), then the tab's own address is read."""
    if not commit_seen.is_set():
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(commit_seen.wait(), min(timeout_ms, _ABORT_COMMIT_MS) / 1000)
    with contextlib.suppress(PlaywrightTimeoutError):
        await page.wait_for_load_state("domcontentloaded", timeout=min(timeout_ms, _ABORT_PARSE_MS))
    landed: str = page.url
    if not _is_page(landed):
        return None
    if landed == before and not any(_is_page(url) for url in committed):
        return None
    return landed


@dataclass(frozen=True, slots=True)
class _NavigationState:
    """Retry state carried across :func:`navigate` attempts."""

    cut: bool = False
    failures: int = 0


@dataclass(frozen=True, slots=True)
class _NavigationFailure:
    """Terminal navigation failure: the message words and the attempt count to report."""

    words: str
    attempts: int


class _NavigationWatch:
    """Tracks main-frame commits and navigation responses for one ``page.goto`` attempt."""

    def __init__(self, page: Page) -> None:
        self._page: Page = page
        self.before: str = page.url
        self.committed: list[str] = []
        self.commit_seen: asyncio.Event = asyncio.Event()
        self.answers: list[int] = []

    def _note_commit(self, frame: Frame) -> None:
        if frame.parent_frame is None:
            self.committed.append(frame.url)
            self.commit_seen.set()

    def _note_answer(self, response: Response) -> None:
        if response.frame == self._page.main_frame and response.request.is_navigation_request():
            self.answers.append(response.status)

    def __enter__(self) -> Self:
        self._page.on("framenavigated", self._note_commit)
        self._page.on("response", self._note_answer)
        return self

    def __exit__(self, *_: object) -> None:
        self._page.remove_listener("framenavigated", self._note_commit)
        self._page.remove_listener("response", self._note_answer)


def _is_transient_navigation(error_text: str) -> bool:
    """Whether ``error_text`` names a transient navigation failure worth retrying."""
    return any(marker in error_text for marker in _TRANSIENT_NAVIGATION)


def _decide_aborted_navigation(
    landed: str | None, state: _NavigationState
) -> Navigation | _NavigationFailure | _NavigationState:
    """Outcome after Chrome cut a navigation off (``net::ERR_ABORTED``): return the page it landed on, fail after a
    second cut with no page, or mark the cut and try once more."""
    if landed is not None:
        return Navigation(None, landed)
    if state.cut:
        return _NavigationFailure("navigation failed", state.failures + 2)
    return _NavigationState(cut=True, failures=state.failures)


def _decide_failed_navigation(
    error_text: str, state: _NavigationState, attempts: int, answers: Sequence[int]
) -> tuple[bool, _NavigationFailure | _NavigationState]:
    """Classify a non-abort navigation error as ``(transient, outcome)``: a terminal failure or the retry state."""
    failures: int = state.failures + 1
    transient: bool = _is_transient_navigation(error_text)
    if not transient or failures >= attempts:
        words: str = navigation_failure_words(error_text, answers[-1] if answers else None)
        return transient, _NavigationFailure(words, failures)
    return transient, _NavigationState(cut=state.cut, failures=failures)


async def _handle_aborted_navigation(
    page: Page, url: str, timeout_ms: int, state: _NavigationState, watch: _NavigationWatch, error: PlaywrightError
) -> Navigation | _NavigationState:
    landed: str | None = await _landed_after_abort(page, watch.before, watch.committed, watch.commit_seen, timeout_ms)
    _log.warning(
        "browser_navigation_aborted",
        url=url,
        landed=truncate_middle(landed or page.url, 400),
        retried=state.cut,
    )
    outcome: Navigation | _NavigationFailure | _NavigationState = _decide_aborted_navigation(landed, state)
    if isinstance(outcome, _NavigationFailure):
        raise _failure(outcome.words, page, {"target": url, "attempts": str(outcome.attempts)}, error) from error
    return outcome


def _handle_failed_navigation(
    page: Page, url: str, attempts: int, state: _NavigationState, answers: Sequence[int], error: PlaywrightError
) -> _NavigationState:
    error_text: str = str(error)
    transient, outcome = _decide_failed_navigation(error_text, state, attempts, answers)
    _log.warning(
        "browser_navigation_failed",
        url=url,
        attempt=state.failures + 1,
        attempts=attempts,
        transient=transient,
        error=truncate_middle(error_text, 400),
    )
    if isinstance(outcome, _NavigationFailure):
        raise _failure(outcome.words, page, {"target": url, "attempts": str(outcome.attempts)}, error) from error
    return outcome


async def _handle_navigation_error(
    page: Page,
    url: str,
    timeout_ms: int,
    attempts: int,
    state: _NavigationState,
    watch: _NavigationWatch,
    error: PlaywrightError,
) -> Navigation | _NavigationState:
    error_text: str = str(error)
    if "Download is starting" in error_text:
        return Navigation(None)
    if _ABORTED in error_text:
        return await _handle_aborted_navigation(page, url, timeout_ms, state, watch, error)
    return _handle_failed_navigation(page, url, attempts, state, watch.answers, error)


async def navigate(page: Page, url: str, timeout_ms: int, attempts: int, backoff_ms: int) -> Navigation:
    """Go to ``url`` and return how it ended. Transient network errors are retried; other failures raise at once.

    A navigation Chrome cut off (``net::ERR_ABORTED``) is not a failure when the tab stands on a real page after it:
    the page it was sent to redirected, and the answer says to which address (item 1296). When it stands on none, the
    navigation is tried once more, whatever ``attempts`` says; a second cut with no page raises."""
    state: _NavigationState = _NavigationState()
    while True:
        with _NavigationWatch(page) as watch:
            try:
                response = await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            except PlaywrightError as error:
                outcome: Navigation | _NavigationState = await _handle_navigation_error(
                    page, url, timeout_ms, attempts, state, watch, error
                )
                if isinstance(outcome, Navigation):
                    return outcome
                state = outcome
            else:
                return Navigation(response.status if response is not None else None)
        await asyncio.sleep(backoff_ms / 1000)


# How long letting go of the history session may take after a step back (item 4141).
_BACK_DETACH_S: float = 1.0


class _HistoryEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    url: str


class _History(BaseModel):
    model_config = ConfigDict(extra="ignore")

    currentIndex: int
    entries: list[_HistoryEntry]


@dataclass(frozen=True, slots=True)
class BackStep:
    """One step back in a tab's history (item 4141): whether the page itself moved or only a frame in it, and the
    status the page gone back to answered with (``None`` for a frame's step, a page the back-forward cache brought
    back, and a step within the same document, none of which has a response of its own)."""

    moved: Literal["page", "frame", "stayed"]
    status: int | None
    why: str | None = None


class _BackWatch:
    """What a step back commits, heard from before it is sent. The main frame committing is the page's step,
    whenever it comes: a frame already on its way can commit first while the page's step is still loading, so a
    frame's commit alone does not settle whose step it was (``_send_back`` asks the history). A main-frame answer
    along the way is the page's status, the last of a redirect's answers; a main-frame navigation that fails
    leaves the error page it lands on with no status, not the redirect's."""

    def __init__(self, page: Page, stood_id: int) -> None:
        self._page: Page = page
        # The entry of the tab's history it stood on before the step.
        self.stood_id: int = stood_id
        self.committed: asyncio.Event = asyncio.Event()
        self.page_committed: asyncio.Event = asyncio.Event()
        self.sending()

    def sending(self) -> None:
        """The step goes out now: what committed while it was being prepared is not its doing."""
        self._before: str = self._page.url
        self.moved: Literal["page", "frame"] | None = None
        self._status: int | None = None
        self.stayed: bool = False
        self.failed: bool = False
        self.why: str | None = None
        self.committed.clear()
        self.page_committed.clear()

    def _note_commit(self, frame: Frame) -> None:
        if frame.parent_frame is None:
            self.moved = "page"
            self.page_committed.set()
        elif self.moved is None:
            self.moved = "frame"
        self.committed.set()

    def _note_answer(self, response: Response) -> None:
        if response.frame == self._page.main_frame and response.request.is_navigation_request():
            self._status = response.status
            download: bool = "attachment" in response.headers.get("content-disposition", "").lower()
            self.why = "no content" if response.status == 204 else "download" if download else None

    def _note_failure(self, request: Request) -> None:
        if request.frame == self._page.main_frame and request.is_navigation_request():
            self._status = None
            self.failed = True
            self.committed.set()

    def __enter__(self) -> Self:
        self._page.on("framenavigated", self._note_commit)
        self._page.on("response", self._note_answer)
        self._page.on("requestfailed", self._note_failure)
        return self

    def __exit__(self, *_: object) -> None:
        self._page.remove_listener("framenavigated", self._note_commit)
        self._page.remove_listener("response", self._note_answer)
        self._page.remove_listener("requestfailed", self._note_failure)

    def step(self) -> BackStep:
        if self.stayed:
            return BackStep(moved="stayed", status=None, why=self.why or "nothing moved")
        moved: Literal["page", "frame"] = "page" if self.moved == "page" or self._page.url != self._before else "frame"
        return BackStep(moved=moved, status=self._status if moved == "page" else None)


async def _history(cdp: CDPSession, page: Page) -> _History:
    """Where the tab stands in its joint history, as Chrome keeps it: an entry for the page and for every frame
    navigation in it, each entry's address the page's own."""
    try:
        history: _History = _History.model_validate(await cdp.send("Page.getNavigationHistory"))
    except ValidationError:
        raise BrowserError("Chrome did not say where the tab stands in its history", {"url": page.url}) from None
    if not 0 <= history.currentIndex < len(history.entries):
        raise BrowserError("Chrome did not say where the tab stands in its history", {"url": page.url})
    return history


class _FrameId(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str


class _FrameNode(BaseModel):
    model_config = ConfigDict(extra="ignore")

    frame: _FrameId


class _FrameTree(BaseModel):
    model_config = ConfigDict(extra="ignore")

    frameTree: _FrameNode


class _World(BaseModel):
    model_config = ConfigDict(extra="ignore")

    executionContextId: int


class _Evaluated(BaseModel):
    model_config = ConfigDict(extra="ignore")

    exceptionDetails: dict[str, object] | None = None


class NoEarlierPage(BrowserError):
    """The tab stands at its first page: nothing was sent."""


class BackStillLoading(BrowserError):
    """The step back was sent, once, and what it goes to has not come: sent again, it would go back twice."""


# Chrome's words in place of an answer when the page left before it gave one, as a step back can make it (item 4324).
_PAGE_LEFT: str = "Inspected target navigated or closed"


def _sent_once(page: Page, waited_s: float) -> BackStillLoading:
    return BackStillLoading(
        "going back did not finish in time: the step back was sent once and the page is still loading; "
        "do not go back again, read the page again to see where it stands",
        {"url": page.url, "waited_s": waited_s},
    )


async def _await_back_commit(cdp: CDPSession, page: Page, watch: _BackWatch, limit_s: float) -> None:
    """Wait for the step's commit. A frame committing first is checked against the history, whose current entry
    names the page the step is taking the tab to while the page on screen is still the old one; if that is a
    different page, the page's own commit is still to come."""
    await watch.committed.wait()
    while watch.failed and not watch.page_committed.is_set():
        # A 204 and a download both end so, with the history where it stood (item 4230).
        watch.failed = False
        watch.committed.clear()
        now: _History | None = None
        with contextlib.suppress(BrowserError, PlaywrightError):
            now = await _history(cdp, page)
        if now is not None and now.entries[now.currentIndex].id == watch.stood_id and not watch.page_committed.is_set():
            watch.stayed = True
            return
        if watch.moved is not None:
            break
        await watch.committed.wait()
    if watch.moved == "frame" and not watch.page_committed.is_set():
        try:
            history: _History = await _history(cdp, page)
        except (BrowserError, PlaywrightError):
            raise _sent_once(page, limit_s) from None
        if history.entries[history.currentIndex].url != page.url:
            await watch.page_committed.wait()


async def _stands_earlier(cdp: CDPSession, page: Page, stood_id: int) -> bool:
    """Whether the tab stands before the entry ``stood_id`` in its history, as only a step back leaves it: a page that
    went on by itself stands after it, or in its place."""
    try:
        history: _History = await _history(cdp, page)
    except (BrowserError, PlaywrightError):
        return False
    return any(entry.id == stood_id for entry in history.entries[history.currentIndex + 1 :])


async def _await_unanswered(
    cdp: CDPSession, page: Page, watch: _BackWatch, limit_s: float, error: PlaywrightError
) -> None:
    """Wait for the commit of a step whose answer went with the page it left (item 4324). ``error`` came in the
    answer's place; it is raised when it says anything else, and when the tab does not stand earlier afterwards."""
    if _PAGE_LEFT not in str(error) or page.is_closed():
        raise error
    await _await_back_commit(cdp, page, watch, limit_s)
    if not await _stands_earlier(cdp, page, watch.stood_id):
        raise error


async def _send_back(cdp: CDPSession, page: Page, watch: _BackWatch, deadline: float, limit_s: float) -> None:
    """Send the one step back and wait for what it moves to commit, within ``deadline``. The step is relative --
    ``history.back()`` in a world of Dot's own, where nothing the page changed counts -- so it goes one entry back
    from wherever the tab stands when it runs. Sent to the entry a history read had named, it went two back when
    the page added an entry (a frame navigating, a ``pushState``, a redirect) between the read and the sending:
    the named entry was then two steps back, and the entry current at the sending was skipped. Reading the
    history again just before sending only narrows that gap, and checking the index after the commit cannot undo
    a page already loaded a step too far, so neither is done. The commit is what is waited for, as the history's
    index drops as soon as the step is sent, long before the page or frame it moves has loaded. A page that never
    loads ends here at the limit, said as sent once, so that no second step follows it; a page holding its main
    thread can hold the step itself the same way, and the step may then run after the limit, which the same words
    cover."""
    sent: bool = False
    try:
        async with asyncio.timeout(max(deadline - time.monotonic(), 0.0)):
            try:
                tree: _FrameTree = _FrameTree.model_validate(await cdp.send("Page.getFrameTree"))
                world: _World = _World.model_validate(
                    await cdp.send("Page.createIsolatedWorld", {"frameId": tree.frameTree.frame.id})
                )
            except ValidationError:
                raise BrowserError("going back failed", {"url": page.url}) from None
            sent = True
            watch.sending()
            try:
                said: _Evaluated = _Evaluated.model_validate(
                    await cdp.send(
                        "Runtime.evaluate", {"expression": "history.back()", "contextId": world.executionContextId}
                    )
                )
            except ValidationError:
                raise _sent_once(page, limit_s) from None
            except PlaywrightError as error:
                await _await_unanswered(cdp, page, watch, limit_s, error)
                return
            if said.exceptionDetails is not None:
                raise BrowserError("going back failed", {"url": page.url})
            await _await_back_commit(cdp, page, watch, limit_s)
    except TimeoutError:
        if not sent:
            raise BrowserError("going back failed", {"url": page.url}) from None
        raise _sent_once(page, limit_s) from None
    except PlaywrightError:
        if not sent:
            raise
        raise _sent_once(page, limit_s) from None


async def go_back(page: Page, timeout_ms: int) -> BackStep:
    """Go back one step in the tab's joint history and say what moved (item 4141). The newest entry may be a
    frame's: ``page.go_back(wait_until="commit")`` then waited for the main frame, which never commits, so the step
    timed out after the frame had already gone back and a run that tried again went back twice. The history is read
    only to say whether there is anywhere to go back to; the step itself is sent once, relative to wherever the
    tab stands when it runs (``_send_back``), and what it moves is waited for at its commit, within ``timeout_ms``
    in all: done at the commit, as the caller settles it, since a page the back-forward cache brings back fires no
    load and no DOMContentLoaded again (item 339). A step within the same document commits the same way and answers
    nothing."""
    deadline: float = time.monotonic() + timeout_ms / 1000
    try:
        cdp: CDPSession = await page.context.new_cdp_session(page)
    except PlaywrightError as error:
        raise _failure("going back failed", page, {}, error) from error
    try:
        history: _History = await _history(cdp, page)
        before: _HistoryEntry | None = history.entries[history.currentIndex - 1] if history.currentIndex else None
        # A tab of Dot's starts blank before its first page: that entry is nowhere to go back to. An entry's address
        # is the page's own, so a frame's step in a blank page is blank too, and is a step back like any other.
        if before is None or (before.url.startswith("about:blank") and not page.url.startswith("about:blank")):
            raise NoEarlierPage("there is no earlier page in this tab's history", {"url": page.url})
        with _BackWatch(page, history.entries[history.currentIndex].id) as watch:
            await _send_back(cdp, page, watch, deadline, timeout_ms / 1000)
        return watch.step()
    except PlaywrightError as error:
        raise _failure("going back failed", page, {}, error) from error
    finally:
        # Letting the session go waits for a navigation still under way, so a page that never loads held the step
        # for as long as it hung (measured); bounded, and a session left behind says nothing the step has not said.
        with contextlib.suppress(PlaywrightError, TimeoutError):
            async with asyncio.timeout(_BACK_DETACH_S):
                await cdp.detach()


async def live_locator(page: Page, ref: str, action: str) -> Locator:
    """Resolve a ref against the latest snapshot; a dead ref fails in milliseconds instead of at the action timeout."""
    if _REF_FORMAT.fullmatch(ref) is None:  # refs come from model output: never splice free text into a selector
        raise BrowserError(
            "the ref has the wrong format; use a ref from the latest snapshot, for example e12",
            {"action": action, "ref": ref, "url": page.url},
        )
    locator: Locator = page.locator(f"aria-ref={ref}")
    try:
        match_count: int = await _count(locator)
    except TimeoutError as error:
        raise BrowserError(
            "the page did not answer in time (a script may be holding it); wait, then take a new snapshot",
            {"action": action, "ref": ref, "url": page.url, "waited_s": _COUNT_TIMEOUT_S},
        ) from error
    except PlaywrightError as error:
        if _STALE_GENERATION in str(error):
            raise BrowserError(
                "the page navigated since the snapshot; take a new snapshot and use its refs",
                {"action": action, "ref": ref, "url": page.url},
            ) from error
        raise _failure(f"{action} failed", page, {"ref": ref}, error) from error
    if match_count == 0:
        raise RefGoneError(
            "the ref is not in the latest snapshot (the element changed or the page re-rendered); take a new snapshot",
            {"action": action, "ref": ref, "url": page.url},
        )
    return locator


async def _dropdown_of(page: Page, locator: Locator, ref: str, timeout_ms: int) -> Dropdown | None:
    try:
        raw: object = await locator.evaluate(_DROPDOWN_SCRIPT, timeout=timeout_ms)
    except PlaywrightError as error:
        raise _failure("reading the options failed", page, {"ref": ref}, error) from error
    return None if raw is None else Dropdown.model_validate(raw)


def _ref_of(step: Step) -> str:
    if step.ref is None:
        raise StepNotSent("the step needs a ref", {"action": step.action})
    return step.ref


def _to_ref_of(step: Step) -> str:
    if step.to_ref is None:
        raise StepNotSent("the step needs a to_ref", {"action": step.action})
    return step.to_ref


def _text_of(step: Step) -> str:
    if step.text is None:
        raise StepNotSent("the step needs text", {"action": step.action})
    return step.text


def _key_of(step: Step) -> str:
    if step.key is None:
        raise StepNotSent("the step needs a key", {"action": step.action})
    return step.key


async def _step_locator(page: Page, ref: str, action: str) -> Locator:
    """:func:`live_locator` for a step of a batch: a ref that cannot be reached means nothing went to the page (item
    1145)."""
    try:
        return await live_locator(page, ref, action)
    except BrowserError as error:
        raise StepNotSent(error.message, error.context) from error


# What a form field holds, read for the check of a step that wrote into it (item 1145), on the control the step
# writes (:data:`_CONTROL_OF`). The value of a field that takes a secret, or that Dot filled a login into, never
# leaves the page: the script answers "secret" for it. "none" for what holds no text to read back (a box, a button,
# an editor, which has its own check) and for a text longer than a form field's.
_READ_BACK_CHARS: int = 20_000
_FIELD_READ_SCRIPT: str = (
    "(element, [secret, most]) => {\n"
    + _CONTROL_OF
    + """
  const field = controlOf(element);
  const takesValue = field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement
    || field instanceof HTMLSelectElement;
  if (!takesValue) return { kind: 'none' };
  if (field.matches(secret)) return { kind: 'secret' };
  if (field instanceof HTMLSelectElement) {
    const shown = field.selectedOptions.length ? field.selectedOptions[0].label : '';
    return { kind: 'value', value: field.value, label: shown };
  }
  const typed = ['checkbox', 'radio', 'file', 'button', 'submit', 'reset', 'image', 'range', 'color'];
  if (field instanceof HTMLInputElement && typed.includes(field.type)) return { kind: 'none' };
  if (field.value.length > most) return { kind: 'none' };
  return { kind: 'value', value: field.value, label: '' };
}"""
)
# One answer of the page where a step asked two, one after the other (item 1151: three more round trips to the page
# for each field a form's batch wrote made a form of eleven steps 0.2 s slower, measured on a local page).
# Before the step: the marking its secret check reads, exactly as :data:`_FIELD_MARKING_SCRIPT` gives it, with what
# the field holds. A reading that throws is no reading and leaves the marking as it is: the secret check never
# depends on it.
_MARKED_READ_SCRIPT: str = (
    "(element, args) => ({ marking: ("
    + _FIELD_MARKING_SCRIPT
    + ")(element), reading: (() => { try { return ("
    + _FIELD_READ_SCRIPT
    + ")(element, args); } catch (error) { return null; } })() })"
)
# After the step: the field once the page took a turn of its event loop, so that a page that puts its own value back
# has done so; the turn is the frame's own, which a field in a frame of another site needs.
_TURN_SCRIPT_HEAD: str = "await new Promise((resolve) => setTimeout(resolve, 0));"
_TURN_READ_SCRIPT: str = (
    "async (element, args) => { " + _TURN_SCRIPT_HEAD + " return (" + _FIELD_READ_SCRIPT + ")(element, args); }"
)
# After a tick: whether the box is ticked once the page took its turn; null for what is no box this script knows (a
# state that is neither true nor false), which Playwright is then asked.
_TURN_TICKED_SCRIPT: str = (
    "async (element) => {\n"
    + _CONTROL_OF
    + "\n  "
    + _TURN_SCRIPT_HEAD
    + """
  const field = controlOf(element);
  if (field instanceof HTMLInputElement && (field.type === 'checkbox' || field.type === 'radio')) return field.checked;
  const state = field.getAttribute('aria-checked');
  return state === 'true' ? true : state === 'false' ? false : null;
}"""
)
# How long a field that is as it was is looked at again before a step is said not to have written into it: a page
# that takes a key a moment late has it by then.
_READ_BACK_WAIT_S: float = 0.3
_READ_BACK_POLL_S: float = 0.05
_NOT_READ_BACK: str = "a field that takes a secret is not read back"
_UNREADABLE: str = "the field could not be read after the step"


@dataclass(frozen=True, slots=True)
class FieldReading:
    """A form field as :data:`_FIELD_READ_SCRIPT` reads it: ``value`` (with the ``label`` of the option a dropdown
    shows chosen) for one that holds a text, ``secret`` for one whose value is never read, ``none`` for an element
    with no text to read back, ``unreadable`` when the page did not say."""

    kind: Literal["value", "secret", "none", "unreadable"]
    value: str
    label: str


_UNREAD: FieldReading = FieldReading(kind="unreadable", value="", label="")


def _read_args() -> list[str | int]:
    """What :data:`_FIELD_READ_SCRIPT` is given: the fields whose value never leaves the page, and the longest text a
    reading carries."""
    return [f"{secret_selector()}, {_FILLED_SELECTOR}", _READ_BACK_CHARS]


def _log_unread(locator: Locator, error: BaseException) -> None:
    """Keep why a field could not be read; the step's check says that it could not."""
    why: str = truncate_middle(str(error), _ERROR_CHARS) or type(error).__name__
    _log.warning("browser_field_unread", url=truncate_middle(locator.page.url, _ERROR_CHARS), error=why)


async def _asked[T](asking: Awaitable[T], timeout_ms: float) -> T:
    """What the page answers to ``asking`` within ``timeout_ms``. Playwright's own time on an ``evaluate`` is for
    finding the element only: a script that waits for a turn the page never takes (a frame that is frozen, or held by
    work of its own) would wait without end (item 1151's review). ``TimeoutError`` past that time."""
    async with asyncio.timeout(timeout_ms / 1000):
        return await asking


def _reading_of(raw: object, locator: Locator) -> FieldReading:
    """What :data:`_FIELD_READ_SCRIPT` answered, as a reading; anything else is ``unreadable``."""
    if not isinstance(raw, dict) or raw.get("kind") not in ("value", "secret", "none"):
        _log.warning("browser_field_unread", url=truncate_middle(locator.page.url, _ERROR_CHARS), error="no answer")
        return _UNREAD
    value: object = raw.get("value")
    label: object = raw.get("label")
    return FieldReading(
        kind=raw["kind"], value=value if isinstance(value, str) else "", label=label if isinstance(label, str) else ""
    )


async def _read_field(locator: Locator) -> FieldReading:
    """What the field ``locator`` names holds (:class:`FieldReading`); a page that does not answer, or an element that
    is gone, is ``unreadable``."""
    try:
        raw: object = await _asked(
            locator.evaluate(_FIELD_READ_SCRIPT, _read_args(), timeout=_FIELD_PROBE_TIMEOUT_MS),
            _FIELD_PROBE_TIMEOUT_MS,
        )
    except (PlaywrightError, TimeoutError) as error:
        _log_unread(locator, error)
        return _UNREAD
    return _reading_of(raw, locator)


async def _marked_reading(locator: Locator, timeout_ms: int) -> tuple[object, FieldReading]:
    """The marking of the field ``locator`` names, which the step's secret check reads, and what the field holds
    before the step, in one answer of the page (:data:`_MARKED_READ_SCRIPT`, item 1151), within the time a step is
    given. A page that does not answer fails the step before anything went to it, as does an answer that is not the
    script's: neither is a marking to go by."""
    try:
        raw: object = await _asked(locator.evaluate(_MARKED_READ_SCRIPT, _read_args(), timeout=timeout_ms), timeout_ms)
    except TimeoutError as error:
        raise StepNotSent(
            "the page did not answer in time when the field was read before the step (a script may be holding it); "
            "wait, then take a new snapshot",
            {"url": locator.page.url, "waited_ms": timeout_ms},
        ) from error
    if not isinstance(raw, dict) or "marking" not in raw:
        raise StepNotSent("the field could not be read before the step; take a new snapshot", {"url": locator.page.url})
    return raw["marking"], _reading_of(raw.get("reading"), locator)


def _shows_option(reading: FieldReading, wanted: str) -> bool:
    """Whether the option a dropdown shows chosen is ``wanted``, by its value or its label as a choice finds it."""
    shown: Dropdown = Dropdown(
        options=(DropdownOption(label=reading.label, value=reading.value, selected=True, disabled=False),)
    )
    return has_option(shown, wanted)


def _never(reading: FieldReading) -> bool:
    """What a field that is as it was shows of a text put in at its caret: nothing, as the text is there no more
    often than before."""
    del reading
    return False


async def _read_after(
    locator: Locator, before: FieldReading, timeout_ms: int, holds: Callable[[FieldReading], bool]
) -> FieldReading:
    """The field once the page took a turn after a step wrote into it, so that a page that puts its own value back
    has done so, the turn and the reading in one answer of the page (:data:`_TURN_READ_SCRIPT`), given the time a
    step is given: a page at work is slow, not unreadable. A field that is as it was is read again for
    :data:`_READ_BACK_WAIT_S`, since only then did it not take what was written; unless it holds what was asked
    already (``holds``), which leaves nothing to wait for."""
    try:
        raw: object = await _asked(locator.evaluate(_TURN_READ_SCRIPT, _read_args(), timeout=timeout_ms), timeout_ms)
    except (PlaywrightError, TimeoutError) as error:
        _log_unread(locator, error)
        return _UNREAD
    after: FieldReading = _reading_of(raw, locator)
    waited: float = 0.0
    while after == before and after.kind == "value" and not holds(after) and waited < _READ_BACK_WAIT_S:
        await asyncio.sleep(_READ_BACK_POLL_S)
        waited += _READ_BACK_POLL_S
        after = await _read_field(locator)
    return after


@dataclass(frozen=True, slots=True)
class StepResult:
    """What a step that went through checked of itself (item 1145): ``checks``, and ``note`` for the step's line when a
    value is never read back. ``submits`` says that the step clicked the button that sends its form (item 1158)."""

    checks: tuple[OutcomeCheck, ...]
    note: str
    submits: bool = False


_NO_CHECK: StepResult = StepResult(checks=(), note="")
# What a rich editor made of a write (:func:`_into_editor`): its text changed, or holds what a fill wrote; or it did
# not, which fails the step.
_EDITOR_TOOK: OutcomeCheck = OutcomeCheck(
    condition="the editor took the text", status="verified", evidence="its text changed", reason=""
)
_EDITOR_DROPPED: OutcomeCheck = OutcomeCheck(
    condition="the editor took the text",
    status="contradicted",
    evidence="its text did not change",
    reason="the editor did not take the text: its text did not change. Look at the page, then try the step again",
)


# Whether the element a click names is the button that sends its form (item 1158): a button or an input of a form
# whose type is submit (a button's when it names none) or image. The button of a dialog's form closes the dialog and
# sends nothing by design, so it is none.
_SUBMITS_SCRIPT: str = """(element) => {
  const control = element.closest('button, input');
  if (!control || !control.form || (control.type !== 'submit' && control.type !== 'image')) return false;
  const method = control.getAttribute('formmethod') || control.form.getAttribute('method') || '';
  return method.toLowerCase() !== 'dialog';
}"""


async def _submits_form(locator: Locator) -> bool:
    """Whether a click on ``locator`` presses the button that sends its form (:data:`_SUBMITS_SCRIPT`), asked before
    the click. A page that does not say is taken for one whose click sends none: nothing is then said of the form."""
    try:
        return (
            await _asked(locator.evaluate(_SUBMITS_SCRIPT, timeout=_FIELD_PROBE_TIMEOUT_MS), _FIELD_PROBE_TIMEOUT_MS)
            is True
        )
    except (PlaywrightError, TimeoutError) as error:
        why: str = truncate_middle(str(error), _ERROR_CHARS) or type(error).__name__
        _log.warning("browser_press_unasked", url=truncate_middle(locator.page.url, _ERROR_CHARS), error=why)
        return False


def _unreadable(condition: str) -> StepResult:
    check: OutcomeCheck = OutcomeCheck(
        condition=condition,
        status="uncertain",
        evidence=_UNREADABLE,
        reason="take a new snapshot and read the field before going on",
    )
    return StepResult(checks=(check,), note="")


def _written(
    before: FieldReading, after: FieldReading, text: str, judge: Callable[[str, str, str], OutcomeCheck]
) -> StepResult:
    """The check of a step that wrote ``text`` into a field read ``before`` and ``after`` it, by ``judge``
    (:func:`judge_replaced` for a fill, :func:`judge_added` for keys). A field that takes a secret at either reading
    is not checked: a page may turn a password field into a plain one while the step runs."""
    if "secret" in (before.kind, after.kind):
        return StepResult(checks=(), note=_NOT_READ_BACK)
    if before.kind == "none":
        return _NO_CHECK
    if before.kind == "unreadable" or after.kind != "value":
        return _unreadable("the field holds the text written")
    return StepResult(checks=(judge(before.value, after.value, text),), note="")


def _chosen(before: FieldReading, after: FieldReading, wanted: str) -> StepResult:
    """The check of a step that chose ``wanted`` in a dropdown, by the option it shows chosen after it."""
    if "secret" in (before.kind, after.kind):
        return StepResult(checks=(), note=_NOT_READ_BACK)
    if before.kind == "none":
        return _NO_CHECK
    if before.kind == "unreadable" or after.kind != "value":
        return _unreadable("the dropdown shows the option chosen")
    return StepResult(checks=(judge_chosen(_shows_option(after, wanted), after == before),), note="")


async def _ticked(locator: Locator, asked: bool, timeout_ms: int) -> StepResult:
    """The check of a step that ticked or cleared a box, read once the page took a turn, in one answer of the page
    (:data:`_TURN_TICKED_SCRIPT`): a page that puts the box back has done so by then. A box whose state the script
    does not know is asked of Playwright."""
    try:
        raw: object = await _asked(locator.evaluate(_TURN_TICKED_SCRIPT, timeout=timeout_ms), timeout_ms)
        now: bool = raw if isinstance(raw, bool) else await locator.is_checked(timeout=_FIELD_PROBE_TIMEOUT_MS)
    except (PlaywrightError, TimeoutError) as error:
        _log_unread(locator, error)
        return _unreadable(f"the box is {'ticked' if asked else 'clear'}")
    return StepResult(checks=(judge_ticked(asked, now),), note="")


# What Playwright says when the box is not as asked at its own reading, right after its click.
_TICK_NOT_KEPT: str = "did not change its state"


async def _tick(locator: Locator, asked: bool, timeout_ms: int, through_label: bool) -> StepResult:
    """Tick or clear a box, and say what it holds once the page took a turn (:func:`_ticked`). ``through_label`` is
    a press that goes to the box's own label in front of it (item 1153).

    Playwright reads the box itself right after its click and raises when it is not as asked. That reading is not
    the step's (item 1157): the click went out, and the page may put the box back before it (a timer of its own,
    which came first on a slow machine, where the step then read "failed, may have been sent" with no check) or
    set it only after it (a box a script draws). Either way the reading after the page's turn says which, as for a
    box Playwright saw as asked. Any other failure of the click is the step's."""
    try:
        if asked:
            await locator.check(timeout=timeout_ms, force=through_label)
        else:
            await locator.uncheck(timeout=timeout_ms, force=through_label)
    except PlaywrightError as error:
        if _TICK_NOT_KEPT not in str(error):
            raise
        # Kept in the log: where the step's own reading then finds the box as asked, Playwright had read too early.
        _log.info("browser_box_read_early", url=truncate_middle(locator.page.url, _ERROR_CHARS), asked=asked)
    return await _ticked(locator, asked, timeout_ms)


async def _check_secret_field(
    page: Page, marking: object, ref: str | None, check: SecretFieldCheck, text: str | None = None
) -> None:
    """Hand a field that takes a secret, by its ``marking`` (:data:`_FIELD_MARKING_SCRIPT`), to ``check`` before any
    text goes into it, with the text the step would write (``None`` when it writes none)."""
    kind: SecretKind | None = secret_kind(marking)
    if kind is not None:
        await check(SecretField(ref=ref, kind=kind, url=page.url), text)


async def _ask_focused(page: Page, script: str, argument: bool | None) -> object:
    """What ``script`` says of the element that has the keyboard focus, followed from the page into the frame that holds
    it; ``None`` when nothing has it."""
    frame: Frame = page.main_frame
    while True:
        handle: JSHandle = await frame.evaluate_handle(_FOCUSED_SCRIPT)
        try:
            element: ElementHandle | None = handle.as_element()
            if element is None:
                return None
            inner: Frame | None = await element.content_frame()
            if inner is None:
                return await element.evaluate(script, argument)
        finally:
            await handle.dispose()
        frame = inner


async def _focused_marking(page: Page) -> object:
    """The marking of the element that has the keyboard focus: the keys of ``type`` and ``press`` go there, whatever
    element their ref names."""
    return await _ask_focused(page, _FIELD_MARKING_SCRIPT, None)


async def _dropdown_offering(page: Page, locator: Locator, ref: str, wanted: str, timeout_ms: int) -> Dropdown | None:
    """The dropdown as soon as it offers ``wanted`` or, failing that, as it is after a short wait; ``None`` when the
    element is not a native ``<select>``."""
    loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
    deadline: float = loop.time() + _OPTION_GRACE_S
    while True:
        dropdown: Dropdown | None = await _dropdown_of(page, locator, ref, timeout_ms)
        if dropdown is None or has_option(dropdown, wanted) or loop.time() >= deadline:
            return dropdown
        await asyncio.sleep(_OPTION_POLL_S)


async def _select_option(page: Page, locator: Locator, ref: str, wanted: str, timeout_ms: int) -> None:
    """Choose an option by value or label. Playwright waits the whole action timeout for an option that is not there;
    a native dropdown without it answers after a second at most, with the options it has."""
    dropdown: Dropdown | None = await _dropdown_offering(page, locator, ref, wanted, timeout_ms)
    if dropdown is not None and not has_option(dropdown, wanted):
        raise StepNotSent(
            "the dropdown has no option with that value or label",
            {
                "action": "select",
                "ref": ref,
                "url": page.url,
                "wanted": wanted,
                "error": render_options(entries_of(closest_first(dropdown.options, wanted)), _OPTIONS_ERROR_CHARS),
            },
        )
    await locator.select_option(wanted, timeout=timeout_ms)


async def _into_editor(
    page: Page,
    locator: Locator,
    ref: str,
    timeout_ms: int,
    secret_field: SecretFieldCheck,
    expected: str | None,
    write: Callable[[], Awaitable[None]],
) -> StepResult | None:
    """Run ``write`` into the editor the element is in (:data:`_EDITOR_READY_SCRIPT`): once the editor has the focus and
    is ready, the field that has the focus goes to ``secret_field``; after the write, what the editor made of it is the
    step's check (:data:`_EDITOR_TOOK_SCRIPT`, with ``expected`` as there): verified when its text changed, and
    contradicted, which fails the step instead of reporting done, when it did not. ``None``, with nothing done, when
    the element is in no editor."""
    element: ElementHandle = await locator.element_handle(timeout=timeout_ms)
    try:
        state: object = await element.evaluate(_EDITOR_READY_SCRIPT, [_EDITOR_QUIET_MS, _EDITOR_MAX_MS])
        if state == "plain":
            return None
        if state == "replaced":
            raise StepNotSent(
                "the editor was replaced when it took the focus; take a new snapshot", {"ref": ref, "url": page.url}
            )
        await _check_secret_field(page, await _focused_marking(page), ref, secret_field, expected)
        await write()
        try:
            took: object = await element.evaluate(_EDITOR_TOOK_SCRIPT, [_EDITOR_MAX_MS, expected])
        except PlaywrightError as error:
            if not _document_replaced(error):
                raise
            return _NO_CHECK  # the write made the page navigate, as Enter in a search box does
    finally:
        await element.dispose()
    if took == "dropped":
        return StepResult(checks=(_EDITOR_DROPPED,), note="")
    if took == "replaced":
        raise BrowserError(
            "the editor was replaced while the text went in, so it is not known whether it took the text: look at the "
            "page before writing again",
            {"ref": ref, "url": page.url},
        )
    return StepResult(checks=(_EDITOR_TOOK,), note="")


# Why a value is not typed into an element that is no form field: only an input, a textarea or a dropdown is hidden in
# every view and every picture of the page, and has the autocomplete that keeps Chrome from storing what is in it (an
# editable element that is none of those, a ``contenteditable`` or a ``role=textbox``, is neither). A ref that names
# something that is not the control of a form field is refused for every part of a login, the username too.
_NOT_A_FORM_FIELD: str = (
    "the element {ref} is not a form field (an input, a textarea or a dropdown): Dot types the login's {kind} only "
    "into one, since only a form field is hidden in what the page shows of it"
)


# Whether a form field is read-only, as Playwright reads it before it types (``readonly`` on an input, a textarea or a
# dropdown): its fill waits the whole action time for a field that takes no typing, then fails. A sign-in in two steps
# keeps the username so once it went on to the password (auth.webmail.zone.fi: ``readonly: activeStep !== 1``), and a
# run that gave that field again with the password waited 8 s for "the field did not take the login" (item 1175).
_READ_ONLY_SCRIPT: str = "(element) => Element.prototype.hasAttribute.call(element, 'readonly')"
_READ_ONLY: str = (
    "the field {ref} is read-only: the page takes no typing there, so nothing of the login went into it. A sign-in in "
    "two steps keeps the username so once it asks for the password: give only the refs of the fields that take "
    "typing (the password alone, there)"
)


# A field in a frame the login names no site of (App Store Connect signs in in a frame of idmsa.apple.com, item 1342):
# the refusal says what the run does, as one on a page of another site does (item 1208), since another fill, another
# ref or the frame's address opened as a page is refused the same way until the owner adds that host to the login.
_OTHER_FRAME: str = (
    "the field is in a frame of another site ({host}): Dot fills a login only on its own site, and the login names no "
    "site of that frame. Do not fill it another way or type the login yourself: tell the owner, in one line, that "
    "this site signs in in a frame of {host}, which the login does not name (they may add that address to the "
    "login's websites), and go on with what needs no sign-in"
)


def _frame_host(address: str | None) -> str:
    """The host of the frame at ``address`` as a refusal names it: the address itself where it has none
    (``about:srcdoc``), and "a site Dot could not read" where Playwright named no frame (a script of the frame can make
    its field name another document)."""
    if address is None:
        return "a site Dot could not read"
    host: str = urlsplit(address).hostname or ""
    return host or truncate_middle(address, _ERROR_CHARS)


def _takes(kind: VaultFieldKind, field: SecretKind | None) -> bool:
    """Whether a field marked ``field`` may take the part ``kind`` of a login."""
    if kind == "password":
        return field in _PASSWORD_KINDS
    if kind == "otp":
        return field is None or field == "one-time-code"
    return field not in _PASSWORD_KINDS


# Every word a page calls a field by, and whether they name a card's number, its code, or its code by a word no
# password is called by (the matcher of Safari's hidden fields, :data:`CARD_FIELD_PATTERNS`).
_FIELD_WORDS_SCRIPT: str = (
    "(element) => {\n"
    + CARD_FIELD_PATTERNS
    + """
  const byId = (element.getAttribute('aria-labelledby') || '').split(/\\s+/)
    .map((id) => { const one = id && element.getRootNode().getElementById(id); return one ? one.textContent : ''; });
  const words = [...byId, element.getAttribute('aria-label'),
    ...Array.from(element.labels || []).map((one) => one.textContent), element.getAttribute('placeholder'),
    element.getAttribute('title'), element.getAttribute('name'), element.id]
    .map((one) => String(one || '').slice(0, 200)).filter((one) => one);
  const said = words.map((one) => one.toLowerCase());
  return { words, number: said.some(namesCardNumber), code: said.some((one) => CARD_CODE.test(one)),
    cvv: said.some((one) => /cvv|cvc(?!over)|csc|cv[-_ ]code|card code|cryptogramme/.test(one)) };
}"""
)

type FieldRefusal = Callable[[ElementHandle, str], Awaitable[str | None]]


async def any_field(element: ElementHandle, marking: str) -> str | None:
    """No field is refused beyond what a login's part takes (:func:`_takes`)."""
    return None


async def payment_field(element: ElementHandle, marking: str) -> str | None:
    """Why the field takes nothing typed on a run's card (item 4378), ``None`` when it does: the page marks it as a
    payment card's (``cc-`` in its autocomplete), or its name, id or label says a card's number, expiry or code. A
    password's box is held to the words that no password is called by (:func:`names_card_secret`)."""
    said: object = await element.evaluate(_FIELD_WORDS_SCRIPT)
    if not isinstance(said, dict):
        raise BrowserError("the field's names could not be read before the login was filled", {})
    words: list[str] = [str(one) for one in said["words"]]
    marked: bool = any(token.startswith("cc-") for token in marking.lower().split())
    named: bool = (
        said["cvv"] is True or names_card_secret(words)
        if secret_kind(marking) in _PASSWORD_KINDS
        else said["code"] is True or names_card_field(words)
    )
    if marked or said["number"] is True or named:
        return "it is a payment card's field, which takes nothing typed on a card of Dot's"
    return None


async def _require_takes(
    element: ElementHandle, marking: str, kind: VaultFieldKind, refuses: FieldRefusal, ref: str, url: str
) -> None:
    """Raise unless the field ``ref`` takes the part ``kind`` of this login: ``refuses`` gives no reason against it, and
    it is a field such a part goes into (:func:`_takes`)."""
    field: SecretKind | None = secret_kind(marking)
    try:
        why: str | None = await refuses(element, marking)
    except PlaywrightError as error:
        raise BrowserError(
            "the field could not be read before the login was filled", {"ref": ref, "url": url}
        ) from error
    if why is None and _takes(kind, field):
        return
    said: str = "a password goes only into a password field, so that it shows in no text" if why is None else why
    raise BrowserError(
        f"the field {ref} does not take the login's {kind}: {said}",
        {"ref": ref, "url": url, "part": kind, "field": field},
    )


async def _write_into(field: ElementHandle, value: str, timeout_ms: int) -> bool:
    """Mark ``field`` as one Dot fills and write ``value`` into it once it is there to be written into
    (:data:`_WRITE_SCRIPT`); whether it went in. Playwright's log of a call that failed is not told, as it may name what
    was typed."""
    try:
        async with asyncio.timeout(timeout_ms / 1000):
            await field.evaluate(_PREPARE_SCRIPT)
            await field.wait_for_element_state("visible", timeout=timeout_ms)
            await field.wait_for_element_state("editable", timeout=timeout_ms)
            written: object = await field.evaluate(_WRITE_SCRIPT, value)
    except (PlaywrightError, TimeoutError):
        return False
    return written is True


async def fill_login_field(
    page: Page,
    ref: str,
    kind: VaultFieldKind,
    value: str,
    fills_on: Callable[[str], bool],
    typing: Callable[[str], None],
    refuses: FieldRefusal,
    timeout_ms: int,
) -> None:
    """Fill the field ``ref`` with ``value``, the part ``kind`` of a login of the password manager (item 493), of
    Dot's vault (item 621) or of a run's card (item 4378), once ``refuses`` gives no reason against the field, it is one
    that part may go into and the document that holds it is one of the login's sites (``fills_on`` of the address of its
    frame): every part into a form field alone, a password into a password field, nothing into a frame of another site,
    nothing into a read-only field (:data:`_READ_ONLY`), which is refused at once rather than waited on.
    ``ref`` may name an element inside the label of the field;
    the field is the control of that label (:data:`_CONTROL_OF`), found once, and every check, the mark and the fill
    are of it. The frame and its address are the browser's: a script of the frame can make the element itself name
    another document. ``typing(document)`` runs once the field passed, just before the value goes into the element
    that passed, with the address of the document that holds it: the value is scoped to that document's origin.
    Neither the value nor Playwright's log of the call is in what it raises."""
    locator: Locator = await live_locator(page, ref, "fill")
    try:
        named: ElementHandle = await locator.element_handle(timeout=timeout_ms)
    except PlaywrightError as error:
        raise BrowserError(
            "the field could not be read before the login was filled", {"ref": ref, "url": page.url}
        ) from error
    control: JSHandle | None = None
    try:
        try:
            # The element a ref names is not always the field: a div, a span or a b in a label is given a ref of its
            # own, and Playwright's fill writes the label's control. The control is resolved once, and the frame, the
            # marking, the form, the mark and the fill are all of that one element (item 621: the form was read off
            # the element the ref named, a div that has none, while the fill wrote the input in its label).
            control = await named.evaluate_handle(_CONTROL_SCRIPT)
            element: ElementHandle | None = control.as_element()
            if element is None:
                raise BrowserError(_NOT_A_FORM_FIELD.format(ref=ref, kind=kind), {"ref": ref, "url": page.url})
            frame: Frame | None = await element.owner_frame()
            marking: object = await element.evaluate(_FIELD_MARKING_SCRIPT)
            read_only: object = await element.evaluate(_READ_ONLY_SCRIPT)
        except PlaywrightError as error:
            raise BrowserError(
                "the field could not be read before the login was filled", {"ref": ref, "url": page.url}
            ) from error
        if frame is None or not fills_on(frame.url):
            raise BrowserError(
                _OTHER_FRAME.format(host=_frame_host(None if frame is None else frame.url)),
                {
                    "ref": ref,
                    "url": page.url,
                    "frame": None if frame is None else truncate_middle(frame.url, _ERROR_CHARS),
                },
            )
        if not isinstance(marking, str):
            raise BrowserError(_NOT_A_FORM_FIELD.format(ref=ref, kind=kind), {"ref": ref, "url": page.url})
        await _require_takes(element, marking, kind, refuses, ref, page.url)
        if read_only is True:
            raise BrowserError(_READ_ONLY.format(ref=ref), {"ref": ref, "url": page.url, "part": kind})
        if kind != "username":
            # An address is written into the page's views, its history and logs, and shortened where it is long: the
            # form sends by POST before the value goes in, or nothing goes in.
            try:
                by_get: object = await element.evaluate(_POSTS_SCRIPT)
            except PlaywrightError as error:
                raise BrowserError(
                    f"the form of the field {ref} could not be made to send by POST: Dot fills a login's {kind} only "
                    "into a form that keeps it out of the address",
                    {"ref": ref, "url": page.url, "part": kind},
                ) from error
            if by_get is True:
                _log.info("vault_form_posts", url=truncate_middle(frame.url, _ERROR_CHARS), part=kind)
        typing(frame.url)
        if not await _write_into(element, value, timeout_ms):
            raise BrowserError("the field did not take the login", {"ref": ref, "url": page.url, "part": kind})
    finally:
        if control is not None:
            await control.dispose()
        await named.dispose()


async def _trial(locator: Locator, action: str, timeout_ms: int) -> None:
    """Playwright's own trial of the press ``action`` on ``locator``: every check the press makes before it sends
    (it is in view, still, enabled, and takes the pointer where it would land; the cookie banner's decliner runs as for
    the press), with nothing sent."""
    match action:
        case "click":
            await locator.click(trial=True, timeout=timeout_ms)
        case "double_click":
            await locator.dblclick(trial=True, timeout=timeout_ms)
        case "right_click":
            await locator.click(button="right", trial=True, timeout=timeout_ms)
        case "check":
            await locator.check(trial=True, timeout=timeout_ms)
        case "uncheck":
            await locator.uncheck(trial=True, timeout=timeout_ms)


def _cover_named(error: PlaywrightTimeoutError) -> str | None:
    """What Playwright's log of a press that timed out says took the pointer (:data:`_INTERCEPTOR`), or None."""
    found: re.Match[str] | None = _INTERCEPTOR.search(str(error))
    return None if found is None else found.group(2) or found.group(1)


async def _through_own_label(page: Page, locator: Locator, step: Step, ref: str, timeout_ms: int) -> bool:
    """Whether the press of ``step`` goes to the label in front of its element (``force``). Its trial (:func:`_trial`)
    looks :data:`_COVER_LOOKS` times for at most :data:`_COVER_LOOK_MS` each: the same thing in front of the element on
    every look raises at once, naming it, as a press that waited its whole time did (nothing was sent), unless that is
    the element's own label (:data:`_OWN_LABEL_SCRIPT`) and the press one a label takes (:data:`_LABEL_PRESSES`): a
    person's press lands on it and presses its field, so the press goes there. Any other end of a look (the element
    takes the press, or is not yet shown, or still moves, or the cover went or changed) leaves the press to wait its
    own time, as before."""
    if step.action not in _PRESSES:
        return False
    covers: list[str] = []
    last: PlaywrightTimeoutError | None = None
    try:
        for _ in range(_COVER_LOOKS):
            try:
                await _trial(locator, step.action, min(_COVER_LOOK_MS, timeout_ms))
                return False
            except PlaywrightTimeoutError as error:
                cover: str | None = _cover_named(error)
                if cover is None or (covers and covers[-1] != cover):
                    return False
                covers.append(cover)
                last = error
        if last is None:
            return False
        # Whether the cover is the element's own label is asked with the press's whole time, not a probe's
        # (item 4076): a page that answers late queued this question behind its work and the step died of the
        # question's timeout before the press had any of its time, though the page answered inside it. A page
        # that does not answer within that time fails naming the cover both looks saw, as before, and the log
        # says that it was not asked.
        try:
            own: object = step.action in _LABEL_PRESSES and await _asked(
                locator.evaluate(_OWN_LABEL_SCRIPT, timeout=timeout_ms), timeout_ms
            )
        except (TimeoutError, PlaywrightTimeoutError):
            _log.warning("browser_own_label_unasked", url=truncate_middle(page.url, _ERROR_CHARS), ref=ref)
            raise _failure(f"{step.action} failed", page, {"ref": ref}, last) from last
    except PlaywrightError as error:
        # The looks send nothing: what ended them (the page went on, the element left it) ended a press not sent.
        failed: BrowserError = _failure(f"{step.action} failed", page, {"ref": ref}, error)
        raise StepNotSent(failed.message, failed.context) from error
    if own is True:
        return True
    raise _failure(f"{step.action} failed", page, {"ref": ref}, last) from last


# A ref of an element inside a frame (``f1e2``); one of the page itself has none before its ``e``. A later tab's
# own frame is numbered too, so its elements carry the prefix as well (item 4292): the prefix alone does not say
# an element stands in a frame of the page.
_IN_FRAME: re.Pattern[str] = re.compile(r"f\d+e")
# The addresses a frame with no document of its own shows; it stands in its embedder's origin.
_INHERITED: frozenset[str] = frozenset({"", "about:blank", "about:srcdoc"})


async def _frame_of(page: Page, ref: str, timeout_ms: int) -> Frame | None:
    """The frame the element ``ref`` stands in now, ``None`` when it cannot be asked within ``timeout_ms`` (never
    handed on as no limit: 0 would mean that to Playwright)."""
    if _REF_FORMAT.fullmatch(ref) is None:
        return None
    try:
        async with asyncio.timeout(max(1, timeout_ms) / 1000):
            handles: list[ElementHandle] = await page.locator(f"aria-ref={ref}").element_handles()
            return await handles[0].owner_frame() if handles else None
    except (TimeoutError, PlaywrightError):
        return None


async def document_address(page: Page, ref: str, timeout_ms: int) -> str | None:
    """The address of the document the element ``ref`` stands in (item 4292), a frame with no document of its own
    (``srcdoc``, blank) counting as its embedder's; ``None`` when it cannot be read."""
    frame: Frame | None = await _frame_of(page, ref, timeout_ms)
    while frame is not None and frame.url in _INHERITED and frame.parent_frame is not None:
        frame = frame.parent_frame
    return None if frame is None else frame.url


async def _snapshot_beside(page: Page, timeout_ms: int) -> str:
    """An AI snapshot of ``page`` beside a frame that never rests: it waits a second. A page too heavy to be read in
    that is read again rather than refused, for up to twice the limit, as the first read runs on in the page and holds
    the second (:func:`_partial_snapshot`): what one read within ``timeout_ms`` reached is still reached."""
    try:
        return await page.aria_snapshot(mode="ai", boxes=True, timeout=_RESTLESS_CAP_MS)
    except PlaywrightError as error:
        _log.warning("browser_capped_snapshot_failed", url=page.url, error=truncate_middle(str(error), _ERROR_CHARS))
        return await page.aria_snapshot(mode="ai", boxes=True, timeout=2 * timeout_ms)


async def element_now(
    page: Page, ref: str, timeout_ms: int, frame_navs: Mapping[int, Sequence[float]]
) -> Element | None:
    """The element ``ref`` names as a new AI snapshot of ``page`` reads it (item 2647: :func:`element_in`), ``None``
    when it is gone or its name changed. Taking it replaces the ref table, as every snapshot does; an element whose
    role and name did not change keeps its ref, so the batch's other steps still reach theirs. A page that cannot be
    read in ``timeout_ms`` refuses the step before anything is sent (:class:`StepNotSent`). An element of the page
    itself does not wait for a drawn frame that never rests (item 4273, :func:`_snapshot_beside`); one inside a frame
    is read at the whole limit, as that frame may be the one the snapshot waits for."""
    beside: bool = bool(
        frame_navs
        and timeout_ms > _RESTLESS_CAP_MS
        and await _restless_drawn(page, frame_navs)
        and (not _IN_FRAME.match(ref) or await _frame_of(page, ref, _RESTLESS_CAP_MS) is page.main_frame)
    )
    try:
        raw: str = (
            await _snapshot_beside(page, timeout_ms)
            if beside
            else await page.aria_snapshot(mode="ai", boxes=True, timeout=timeout_ms)
        )
    except PlaywrightError as error:
        raise StepNotSent(
            "the element the approval named could not be read again before the step, so the step was not sent",
            {"ref": ref, "url": page.url, "error": truncate_middle(str(error), _ERROR_CHARS)},
        ) from error
    return element_in(raw, ref)


# The name of what a step on the control ``target`` presses, as the page stands now (item 4218), in one question to the
# page: the control itself, or, for Enter or a line break in an input, the button the browser presses for it (the first
# submit button of its form). Named as a snapshot names it: by what labels it, a button's own value, its text with the
# alt of its images, its title. A field's value and its text are never read: it may hold a password. What holds more
# than fifty elements is no button, and its text would take long to lay out. Beside the name, whether it is a control:
# a dialog's own box can have the focus, and its name is then all the text in it.
_PRESSED_NAME_SCRIPT: str = r"""(target, enters) => {
  const nothing = ['', false];
  if (target === document.body || target === document.documentElement) return nothing;
  const buttons = ['button', 'submit', 'reset', 'image'];
  const text = (one) => one ? one.innerText || one.textContent || '' : '';
  const named = (control) => {
    const root = control.getRootNode();
    const ids = (control.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean);
    const field = control.matches('input, textarea, select') || control.isContentEditable;
    const bare = field || control.querySelectorAll('*').length > 50;
    const images = bare ? [] : Array.from(control.querySelectorAll('img'));
    const names = [
      ids.map((id) => text(root.getElementById && root.getElementById(id))).join(' '),
      control.getAttribute('aria-label'),
      Array.from(control.labels || []).map(text).join(' '),
      control.tagName === 'INPUT' && buttons.includes(control.type) ? control.value || control.alt : '',
      bare ? '' : [text(control), ...images.map((image) => image.alt)].join(' '),
      control.title,
    ];
    return names.map((name) => String(name || '').replace(/\s+/g, ' ').trim()).find(Boolean) || '';
  };
  let pressed = target;
  const typed = target.tagName === 'INPUT' && ![...buttons, 'checkbox', 'radio'].includes(target.type);
  // A field presses nothing itself, whatever its label speaks of: Space is a letter there.
  if (typed || target.matches('textarea, select') || target.isContentEditable) pressed = null;
  if (enters && target.tagName === 'INPUT' && !buttons.includes(target.type)) {
    const controls = target.form ? Array.from(target.getRootNode().querySelectorAll('button, input')) : [];
    pressed = controls.find((one) => one.form === target.form && ['submit', 'image'].includes(one.type));
  }
  if (!pressed) return nothing;
  const roles = ['button', 'link', 'menuitem', 'option', 'tab', 'checkbox', 'radio', 'switch'];
  const native = pressed.matches('a[href], button, input, select, summary');
  const control = native || roles.includes(pressed.getAttribute('role'));
  return [named(pressed).slice(0, 200), control];
}"""
# How long that read may take before a press (item 4218): past it the press goes on, unread.
_PRESSED_NAME_MS: int = 500


async def pressed_now(page: Page, ref: str | None, enters: bool) -> Element | None:
    """What a step on ``ref`` presses, as it stands now (item 4218): ``ref``'s own element, what has the focus for a
    key that names no ref (item 4307), or, when the step ``enters`` (Enter or a line break) in an input, its form's
    button. A control is a ``button`` here whatever it is, and anything else a ``generic``. ``None`` when there is
    nothing, and when the read fails or takes over half a second: that is logged, and the press goes on, so an ordinary
    click is never lost to this read."""
    if ref is not None and _REF_FORMAT.fullmatch(ref) is None:
        return None
    try:
        async with asyncio.timeout(_PRESSED_NAME_MS / 1000):
            read: object = (
                await _ask_focused(page, _PRESSED_NAME_SCRIPT, enters)
                if ref is None
                else await page.locator(f"aria-ref={ref}").evaluate(
                    _PRESSED_NAME_SCRIPT, enters, timeout=_PRESSED_NAME_MS
                )
            )
    except (TimeoutError, PlaywrightError) as error:
        _log.warning(
            "browser_press_name_unread", ref=ref, url=page.url, error=truncate_middle(str(error), _ERROR_CHARS)
        )
        return None
    if not isinstance(read, list) or len(read) != 2 or not isinstance(read[0], str) or not read[0]:
        return None
    return Element(role="button" if read[1] is True else "generic", name=read[0])


_TEXT_STEPS: frozenset[str] = frozenset({"fill", "type", "insert", "select"})


def _drag_points(step: Step, url: str) -> tuple[float, float, float, float]:
    """The start and end coordinates of a ``drag_at`` step, refusing when any is missing."""
    if step.x is None or step.y is None or step.to_x is None or step.to_y is None:
        raise StepNotSent("drag_at needs x, y, to_x and to_y", {"url": url})
    return step.x, step.y, step.to_x, step.to_y


def _click_point(step: Step, url: str) -> tuple[float, float]:
    """The pixel coordinates of a ``click_at`` step, refusing when either is missing."""
    if step.x is None or step.y is None:
        raise StepNotSent("click_at needs x and y", {"url": url})
    return step.x, step.y


def _holds_replaced(reading: FieldReading, wanted: str) -> bool:
    """Whether ``reading`` already holds ``wanted`` as a fill checks it (:func:`judge_replaced`)."""
    return judge_replaced(reading.value, reading.value, wanted).status == "verified"


async def _drag_at(page: Page, step: Step) -> StepResult:
    x, y, to_x, to_y = _drag_points(step, page.url)
    try:
        await pointer.drag(page, (x, y), (to_x, to_y))
    except PlaywrightError as error:
        raise _failure("drag_at failed", page, {"from": f"{x},{y}", "to": f"{to_x},{to_y}"}, error) from error
    return _NO_CHECK


async def _click_at(page: Page, step: Step) -> StepResult:
    x, y = _click_point(step, page.url)
    try:
        await pointer.press_at(page, x, y)
    except PlaywrightError as error:
        raise _failure("click_at failed", page, {"x": str(x), "y": str(y)}, error) from error
    return _NO_CHECK


async def _press_page_key(page: Page, step: Step, secret_field: SecretFieldCheck) -> StepResult:
    key: str = _key_of(step)
    try:
        if key_enters_text(key):
            await _check_secret_field(page, await _focused_marking(page), None, secret_field)
        await page.keyboard.press(key)
    except PlaywrightError as error:
        raise _failure("press failed", page, {"key": step.key}, error) from error
    return _NO_CHECK


async def _click_ref(locator: Locator, timeout_ms: int, force: bool) -> StepResult:
    # Whether the click sends its form is only said of the step afterwards, so asking (:func:`_submits_form`, bounded
    # by its own probe time) is not taken out of the press's time (item 4076): on a page that answers late the
    # question timed out and the click then failed in what was left of its time, though it had the whole of it coming.
    submits: bool = await _submits_form(locator)
    await locator.click(timeout=timeout_ms, force=force)
    return StepResult(checks=(), note="", submits=submits)


# What the pointer of a watched tab goes to before the step: what a hand would point at (item 4418).
_POINTED_AT: frozenset[str] = _PRESSES | _TEXT_STEPS | {"hover", "drag"}
# How long the place of an element may take to be read for the pointer: it only shows, and no step waits for it longer.
_POINT_READ_S: float = 0.3


async def _aim_at(page: Page, element: Locator) -> bool:
    """Bring the shown pointer to the centre of ``element``; whether anybody sees it there."""
    box = await element.bounding_box()
    return box is not None and pointer.aim_at(page, box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


async def aim(page: Page, step: Step) -> None:
    """Show whoever watches ``page`` the pointer on its way to what ``step`` acts on, and give the eye the time to
    follow it (item 4418); what is out of view is scrolled to, as the step itself would scroll it. Called before a
    payment or an approval is looked at: nothing is asked of the page between what they judged and the press. A page
    nobody watches waits for nothing."""
    pointer.forget_aim(page)
    if not pointer.is_watched(page) or step.action not in _POINTED_AT:
        return
    if step.ref is None or _REF_FORMAT.fullmatch(step.ref) is None:
        return
    element: Locator = page.locator(f"aria-ref={step.ref}")
    try:
        async with asyncio.timeout(_POINT_READ_S):
            if not await _aim_at(page, element):
                await element.scroll_into_view_if_needed()
                if not await _aim_at(page, element):
                    return
    except (TimeoutError, PlaywrightError) as error:
        _log.info("browser_pointer_place_unread", ref=step.ref, error=truncate_middle(str(error), _ERROR_CHARS))
        return
    await asyncio.sleep(pointer.GLIDE_S)


async def _run_press_step(page: Page, locator: Locator, step: Step, ref: str, timeout_ms: int) -> StepResult:
    # The looks before the press (:func:`_through_own_label`, each bounded by ``_COVER_LOOK_MS``) are not taken out of
    # the press's time either (item 4076): they and the form question together took up to three seconds of it on a
    # slow page, and the press itself, which needs the page to answer, failed in the rest. The press keeps its whole
    # ``timeout_ms``; a page that never answers still fails the step, after the bounded looks and that time.
    force: bool = await _through_own_label(page, locator, step, ref, timeout_ms)
    pointer.press_aimed(page)
    match step.action:
        case "click":
            return await _click_ref(locator, timeout_ms, force)
        case "double_click":
            await locator.dblclick(timeout=timeout_ms, force=force)
        case "right_click":
            await locator.click(button="right", timeout=timeout_ms, force=force)
        case "check":
            return await _tick(locator, True, timeout_ms, force)
        case "uncheck":
            return await _tick(locator, False, timeout_ms, force)
    return _NO_CHECK


async def _fill_ref(
    page: Page, locator: Locator, ref: str, step: Step, timeout_ms: int, secret_field: SecretFieldCheck
) -> StepResult:
    marking, held = await _marked_reading(locator, timeout_ms)
    text: str = _text_of(step)
    await _check_secret_field(page, marking, ref, secret_field, text)
    edited: StepResult | None = await _into_editor(
        page, locator, ref, timeout_ms, secret_field, text, lambda: locator.fill(text, timeout=timeout_ms)
    )
    if edited is not None:
        return edited
    await locator.fill(text, timeout=timeout_ms)
    filled: FieldReading = await _read_after(locator, held, timeout_ms, lambda reading: _holds_replaced(reading, text))
    return _written(held, filled, text, judge_replaced)


def _editor_writer(page: Page, action: str, text: str) -> Callable[[], Awaitable[None]]:
    if action == "insert":
        return lambda: page.keyboard.insert_text(text)
    return lambda: page.keyboard.type(text)


async def _write_at_caret(
    page: Page, locator: Locator, ref: str, step: Step, timeout_ms: int, secret_field: SecretFieldCheck
) -> StepResult:
    text: str = _text_of(step)
    inserting: bool = step.action == "insert"
    edited: StepResult | None = await _into_editor(
        page, locator, ref, timeout_ms, secret_field, text, _editor_writer(page, step.action, text)
    )
    if edited is not None:
        return edited
    await locator.focus(timeout=timeout_ms)
    await _check_secret_field(page, await _focused_marking(page), ref, secret_field, text)
    if inserting and not await locator.evaluate(_TAKES_TEXT_SCRIPT, timeout=timeout_ms):
        raise StepNotSent(
            "insert needs a text field or an editor that takes the focus; this element takes no text",
            {"ref": ref, "url": page.url},
        )
    held: FieldReading = await _read_field(locator)
    if inserting:
        await page.keyboard.insert_text(text)
    else:
        await locator.press_sequentially(text, timeout=timeout_ms)
    return await _keyed(locator, held, text, timeout_ms)


async def _select_ref(
    page: Page, locator: Locator, ref: str, step: Step, timeout_ms: int, secret_field: SecretFieldCheck
) -> StepResult:
    marking, held = await _marked_reading(locator, timeout_ms)
    wanted: str = _text_of(step)
    await _check_secret_field(page, marking, ref, secret_field, wanted)
    await _select_option(page, locator, ref, wanted, timeout_ms)
    chosen: FieldReading = await _read_after(locator, held, timeout_ms, lambda reading: _shows_option(reading, wanted))
    return _chosen(held, chosen, wanted)


async def _run_text_step(
    page: Page, locator: Locator, ref: str, step: Step, timeout_ms: int, secret_field: SecretFieldCheck
) -> StepResult:
    if step.action == "fill":
        return await _fill_ref(page, locator, ref, step, timeout_ms, secret_field)
    if step.action == "select":
        return await _select_ref(page, locator, ref, step, timeout_ms, secret_field)
    return await _write_at_caret(page, locator, ref, step, timeout_ms, secret_field)


async def _drag_ref(
    page: Page, locator: Locator, step: Step, timeout_ms: int, secret_field: SecretFieldCheck
) -> StepResult:
    target: Locator = await _step_locator(page, _to_ref_of(step), "drag")
    await _check_secret_field(
        page, await target.evaluate(_FIELD_MARKING_SCRIPT, timeout=timeout_ms), step.to_ref, secret_field
    )
    try:
        await locator.drag_to(target, steps=_DRAG_MOVES, timeout=timeout_ms)
    except BaseException:
        await page.mouse.up()  # a drag that fails or is cancelled after the press leaves the button down
        raise
    return _NO_CHECK


async def _press_ref_key(
    page: Page, locator: Locator, ref: str, step: Step, timeout_ms: int, secret_field: SecretFieldCheck
) -> StepResult:
    key: str = _key_of(step)
    if key_enters_text(key):
        await locator.focus(timeout=timeout_ms)
        await _check_secret_field(page, await _focused_marking(page), ref, secret_field)
    await locator.press(key, timeout=timeout_ms)
    return _NO_CHECK


async def _run_ref_step(
    page: Page, locator: Locator, ref: str, step: Step, timeout_ms: int, secret_field: SecretFieldCheck
) -> StepResult:
    if step.action in _PRESSES:
        return await _run_press_step(page, locator, step, ref, timeout_ms)
    if step.action in _TEXT_STEPS:
        return await _run_text_step(page, locator, ref, step, timeout_ms, secret_field)
    match step.action:
        case "hover":
            await locator.hover(timeout=timeout_ms)
        case "drag":
            return await _drag_ref(page, locator, step, timeout_ms, secret_field)
        case "press":
            return await _press_ref_key(page, locator, ref, step, timeout_ms, secret_field)
        case "scroll_into_view":
            await locator.scroll_into_view_if_needed(timeout=timeout_ms)
        case "click_at":
            raise BrowserError("click_at is handled before refs are resolved", {"url": page.url})
    return _NO_CHECK


async def run_step(page: Page, step: Step, timeout_ms: int, secret_field: SecretFieldCheck) -> StepResult:
    """Perform one step against the latest snapshot, and return what it checked of itself (item 1145): what the field
    a ``fill``, ``type`` or ``insert`` wrote into holds after it, the option a ``select`` left chosen, whether the box
    of a ``check`` or ``uncheck`` is as asked; nothing for a step with no state of its own to read. A field that takes
    a secret goes to ``secret_field`` first, which raises to refuse the step: the field ``fill`` writes into, the one
    ``drag`` drops onto, and the one that has the keyboard focus when ``type``, ``insert``, or ``press`` with a key
    that puts text in, is about to send its text. A step refused before anything went to the page raises
    :class:`StepNotSent`."""
    if step.action == "drag_at":
        return await _drag_at(page, step)
    if step.action == "click_at":
        return await _click_at(page, step)
    if step.action == "press" and step.ref is None:
        return await _press_page_key(page, step, secret_field)
    ref: str = _ref_of(step)
    locator: Locator = await _step_locator(page, ref, step.action)
    try:
        return await _run_ref_step(page, locator, ref, step, timeout_ms, secret_field)
    except PlaywrightError as error:
        raise _failure(f"{step.action} failed", page, {"ref": ref}, error) from error


async def _keyed(locator: Locator, before: FieldReading, text: str, timeout_ms: int) -> StepResult:
    """The check of a step that put ``text`` into a field with keys or at its caret. A text with a line break is not
    checked: the break may have sent the form and emptied the field, which is no refusal of the text."""
    if "\n" in text or "\r" in text:
        return _NO_CHECK
    return _written(before, await _read_after(locator, before, timeout_ms, _never), text, judge_added)


async def _scroll_state(page: Page, locator: Locator | None, centre: list[float], timeout_s: float) -> str | None:
    """Where the page stands under the wheel (:data:`_SCROLL_STATE`), or None when it cannot be read within
    ``timeout_s``: a page whose script holds its main thread never answers (item 471), the element ``locator`` names
    was drawn again, or the page went on to another document."""
    try:
        async with asyncio.timeout(timeout_s):
            if locator is None:
                return str(await page.evaluate(_SCROLL_AT_POINT, centre))
            return str(await locator.evaluate(_SCROLL_STATE, timeout=round(timeout_s * 1000)))
    except (TimeoutError, PlaywrightTimeoutError):
        return None
    except PlaywrightError as error:
        if _document_replaced(error):
            return None
        raise


async def scroll_page(
    page: Page,
    direction: Literal["down", "up", "top", "bottom"],
    pixels: int,
    ref: str | None,
    viewport_width: int,
    viewport_height: int,
    timeout_ms: int,
) -> None:
    """Scroll with the mouse wheel over the page centre, or over the element ``ref`` when it is a scroll container, and
    return once the wheel has moved the page and it stands still, or once :data:`_WHEEL_LANDS_S` has passed (a page at
    its end does not move) or where it stands cannot be read (:func:`_scroll_state`): the wheel was sent, and the
    session's settle reads what it set off (item 1029)."""
    centre: list[float] = [viewport_width / 2, viewport_height / 2]
    locator: Locator | None = None
    try:
        if ref is None:
            await page.mouse.move(viewport_width / 2, viewport_height / 2)
        else:
            locator = await live_locator(page, ref, "scroll")
            await locator.hover(timeout=timeout_ms)
        before: str | None = await _scroll_state(page, locator, centre, _WHEEL_LANDS_S)
        match direction:
            case "down":
                await page.mouse.wheel(0, pixels)
            case "up":
                await page.mouse.wheel(0, -pixels)
            case "bottom":
                await page.mouse.wheel(0, _WHEEL_TO_END)
            case "top":
                await page.mouse.wheel(0, -_WHEEL_TO_END)
        # Landed: moved from where it stood, and still at two looks in a row (a smooth scroll goes on for frames).
        deadline: float = time.monotonic() + _WHEEL_LANDS_S
        last: str | None = before
        while before is not None and last is not None and time.monotonic() < deadline:
            await asyncio.sleep(_WHEEL_POLL_S)
            now: str | None = await _scroll_state(page, locator, centre, max(0.0, deadline - time.monotonic()))
            if now is None or (now != before and now == last):
                return
            last = now
    except PlaywrightError as error:
        raise _failure("scrolling failed", page, {"direction": direction, "ref": ref}, error) from error


async def screenshot_jpeg(
    page: Page, quality: int, timeout_ms: int, hide_secrets: bool, held: Collection[HeldValue] = ()
) -> bytes:
    """Viewport screenshot in CSS pixels (so a pixel in the picture is a pixel for ``click_at``, also on Retina). The
    fields a login of the password manager or of Dot's vault was filled into are covered in every mode (items 493 and
    621), a field of a later document that holds one of the values ``held`` among them (:func:`remark_held`), and
    with ``hide_secrets`` (every mode but yolo, item 467) the fields the page marks secret too, in every frame."""
    if held:
        await remark_held(page, held)
    covered: str = f"{secret_selector()}, {_FILLED_SELECTOR}" if hide_secrets else _FILLED_SELECTOR
    mask: list[Locator] = [frame.locator(covered) for frame in page.frames if not frame.is_detached()]
    try:
        return await page.screenshot(
            type="jpeg",
            quality=quality,
            animations="disabled",
            caret="initial",
            scale="css",
            timeout=timeout_ms,
            mask=mask,
            mask_color=_MASK_COLOUR,
        )
    except PlaywrightError as error:
        raise _failure("taking the screenshot failed", page, {}, error) from error


def _read_text(read: object) -> tuple[str, bool]:
    """What :data:`_BODY_TEXT_SCRIPT` or :data:`_ELEMENT_TEXT_SCRIPT` gave: the text, and whether it was cut."""
    match read:
        case [str(text), bool(cut)]:
            return text, cut
        case _:
            return "", False


async def visible_text(page: Page, ref: str | None, timeout_ms: int) -> tuple[str, bool]:
    """The rendered text of the whole page, or of the element ``ref``, as far as :data:`PAGE_TEXT_CHARS` and its
    margin, and whether it was cut there (:func:`cut_masked`). The whole page is read again on the document
    that replaced it while it was read (:func:`_again_after_navigation`, item 1135): a job ad or an application form
    that sends itself on as it loads failed the read; an element's ref belongs to the document it was read on, and its
    read is not repeated."""
    most: int = PAGE_TEXT_CHARS + CUT_MARGIN_CHARS
    if ref is None:
        text: object = await _again_after_navigation(
            page, "reading the page text failed", lambda: page.evaluate(_BODY_TEXT_SCRIPT, most)
        )
        return _read_text(text)
    try:
        locator: Locator = await live_locator(page, ref, "read")
        inner: object = await locator.evaluate(_ELEMENT_TEXT_SCRIPT, most, timeout=timeout_ms)
        return _read_text(inner)
    except PlaywrightError as error:
        raise _failure("reading the page text failed", page, {"ref": ref}, error) from error


# How Playwright begins the error of a script (in the page, or in a frame of it given refs), and the start of a
# line of its call stack.
_EVALUATE_PREFIXES: tuple[str, ...] = (
    "Page.evaluate_handle: ",
    "Frame.evaluate_handle: ",
    "JSHandle.evaluate_handle: ",
    "JSHandle.evaluate: ",
)
_STACK_LINE: str = "    at "
# What Playwright says when the page navigated while a script ran (only this: a script's own error may say "navigator").
_CONTEXT_DESTROYED: str = "Execution context was destroyed"


def _script_error(raw: str) -> str:
    """The message a script threw, without Playwright's prefix and the lines of the call stack (Playwright's own frames
    and the anonymous ones of the script)."""
    for prefix in _EVALUATE_PREFIXES:
        raw = raw.removeprefix(prefix)
    lines: list[str] = raw.splitlines()
    return "\n".join(line for line in lines if not line.startswith(_STACK_LINE)).strip()


def _frame_of_ref(ref: str) -> str:
    """The frame part of a ref of the right format (``f2`` of ``f2e7``; empty for the page's own frame)."""
    return ref.partition("e")[0]


async def _elements_of(page: Page, refs: Sequence[str]) -> tuple[Frame, list[ElementHandle]]:
    """The elements the refs ``refs`` of the latest snapshot stand for (:func:`live_locator`), and the frame they share:
    a script runs in one document, so the elements of two frames cannot be given to one script."""
    # A ref names its frame (`f2e7` is in the frame Playwright numbered 2, `e7` in the page's own): refs of two frames
    # are told by their names, before the page is asked anything (item 1021), which a busy page may be slow to answer.
    # A ref of the wrong format is left to live_locator, which says so.
    well_formed: bool = all(_REF_FORMAT.fullmatch(ref) is not None for ref in refs)
    if well_formed and len({_frame_of_ref(ref) for ref in refs}) > 1:
        raise BrowserError(
            "the refs are in different frames of the page: give one script the elements of one frame",
            {"action": "script", "refs": ", ".join(refs), "url": page.url},
        )
    handles: list[ElementHandle] = []
    frames: list[Frame] = []
    for ref in refs:
        # The count inside live_locator is what says the page is stuck: it answers nothing within two seconds.
        # Handing over the element is a further call, and so is asking which frame it belongs to. A busy Chrome
        # answers both, later than those two seconds; cancelling them on the count's clock reports that page as stuck.
        locator: Locator = await live_locator(page, ref, "script")
        try:
            # Each call has its own bound. One shared clock cancels the frame query when the element was slow to
            # arrive, which is the cancelled script a loaded runner reports for a page that is not stuck.
            async with asyncio.timeout(_ELEMENT_TIMEOUT_S):
                handle: ElementHandle | None = await locator.element_handle(timeout=int(_ELEMENT_TIMEOUT_S * 1000))
            async with asyncio.timeout(_ELEMENT_TIMEOUT_S):
                frame: Frame | None = None if handle is None else await handle.owner_frame()
        except (TimeoutError, PlaywrightTimeoutError) as error:
            raise BrowserError(
                "the page did not answer in time (a script may be holding it); wait, then take a new snapshot",
                {"action": "script", "ref": ref, "url": page.url, "waited_s": _ELEMENT_TIMEOUT_S},
            ) from error
        except PlaywrightError as error:
            raise _failure("finding the element for the script failed", page, {"ref": ref}, error) from error
        if handle is None or frame is None:
            raise BrowserError(
                "the ref is not in the page any more (it re-rendered); take a new snapshot",
                {"action": "script", "ref": ref, "url": page.url},
            )
        handles.append(handle)
        frames.append(frame)
    if any(frame != frames[0] for frame in frames):
        raise BrowserError(
            "the refs are in different frames of the page: give one script the elements of one frame",
            {"action": "script", "refs": ", ".join(refs), "url": page.url},
        )
    return frames[0], handles


# How long releasing a script's result handle may take on its own clock (item 4002): the script's deadline has
# passed exactly when the release matters most, after a timeout or a cancel, and a release given that deadline
# is cancelled before it runs.
_RELEASE_TIMEOUT_S: float = 0.5


async def _release_script_handle(held: JSHandle) -> None:
    """Release ``held`` within its own short bound, however the read ended."""
    async with asyncio.timeout(_RELEASE_TIMEOUT_S):
        await held.dispose()


async def _read_script_handle(held: JSHandle, deadline: float) -> tuple[bool, object]:
    """Read the bounded value within ``deadline`` and release the handle once. The release has its own short
    bound (item 4002), so a read that timed out or was cancelled still releases, and a value that was read is
    kept when only the release is late."""
    try:
        async with asyncio.timeout_at(deadline):
            cut, value = await held.evaluate(_BOUNDED_VALUE_SCRIPT, SCRIPT_VALUE_CHARS + CUT_MARGIN_CHARS)
    except BaseException:
        try:
            await _release_script_handle(held)
        except Exception as cleanup_error:  # noqa: BLE001 - the read error takes precedence over any cleanup error
            _log.debug("script_handle_cleanup_failed", error_type=type(cleanup_error).__name__)
        raise
    try:
        await _release_script_handle(held)
    except TimeoutError:
        _log.debug("script_handle_cleanup_failed", error_type="TimeoutError")
    return cut, value


async def _script_place(
    page: Page, element: ElementHandle | None, timeout_s: float
) -> tuple[JSHandle, SameOrigin | None]:
    """The document a script is about to run in, the one of ``element`` when it is given one, as a handle of this
    document and of no other, and its origin (item 4459): a page cannot change ``location``, and a blank document has
    the origin of the one that made it, which ``self.origin`` alone tells. ``None`` for one of no origin."""
    try:
        async with asyncio.timeout(timeout_s):
            here: JSHandle = element if element is not None else await page.evaluate_handle("undefined")
            said: object = await here.evaluate("() => location.origin === 'null' ? self.origin : location.origin")
    except (PlaywrightError, TimeoutError) as error:
        raise BrowserError(
            "the script was not run: the page did not answer, or went to another before the script began; look at the "
            "page and call again",
            {"url": page.url, "error": type(error).__name__},
        ) from error
    return here, SameOrigin.of(str(said))


async def run_script(
    page: Page,
    script: str,
    timeout_s: float,
    refs: Sequence[str],
    let_in: Callable[[SameOrigin | None], Awaitable[None]],
) -> tuple[ScriptEnd, str, bool]:
    """Run ``script`` in the page's own JavaScript world (item 263) and wait at most ``timeout_s`` for its value:
    Playwright calls a function and evaluates anything else, and waits for a promise either gives. With ``refs`` (item
    738), refs of the latest snapshot, the script is a function called with their elements, in that order, in the frame
    they are in: the element a click of a step did not move (a button that listens for other events) is reached
    as it is, not found again by a selector. Returns how it ended and the JSON of its value (``null`` for ``undefined``;
    a value JSON cannot hold, a DOM node, comes as Playwright writes it) or the message it threw, and whether
    the value was cut at :data:`SCRIPT_VALUE_CHARS` and its margin, or its JSON is longer than both. A script still
    running when the wait ends goes on in the page. The elements are found before the wait starts: a wait that ends
    while they are found would say a script runs that never began. ``let_in`` is asked once they are, with the origin
    the script runs in, and what it raises keeps the script out. The script runs in the document it was asked about or
    not at all: the one a tab goes to meanwhile is another (item 4459)."""
    elements: tuple[Frame, list[ElementHandle]] | None = await _elements_of(page, refs) if refs else None
    here, origin = await _script_place(page, None if elements is None else elements[1][0], timeout_s)
    await let_in(origin)
    deadline: float = asyncio.get_running_loop().time() + timeout_s
    try:
        async with asyncio.timeout_at(deadline):
            if elements is not None:
                frame, handles = elements
                # The function is assigned, then called: a statement its own ";" ends and a comment after it ends
                # nowhere else, alone or together (the review of every module: ";" then "// …" was a SyntaxError).
                called: str = (
                    f"(elements) => {{ let __dotScript;\n__dotScript =\n{script}\n;\n"
                    "return __dotScript(...elements); }"
                )
                held: JSHandle = await frame.evaluate_handle(called, handles)
            else:
                held = await here.evaluate_handle(script)
        cut, value = await _read_script_handle(held, deadline)
    except TimeoutError:
        return "timeout", "", False
    except PlaywrightError as error:
        if page.is_closed():
            raise _failure("the tab closed while the script ran", page, {}, error) from error
        if _CONTEXT_DESTROYED in str(error):
            return "navigated", "", False
        return "error", _script_error(str(error)), False
    written: str = json.dumps(value, ensure_ascii=False, default=str)
    return "value", written, bool(cut) or len(written) > SCRIPT_VALUE_CHARS + CUT_MARGIN_CHARS


async def put_in_every_frame(pages: Sequence[Page], script: str, timeout_s: float) -> None:
    """Evaluate ``script``, one that puts something into its document once (item 2976's guard), in every frame of
    ``pages``, all at once, within ``timeout_s``. A frame that is gone, or whose document was replaced meanwhile, is
    passed over: the next document gets it as an init script. Any other failure raises
    :class:`BrowserError`, as a frame without it cannot be told apart from one with it."""
    frames: list[tuple[Page, Frame]] = [
        (page, frame) for page in pages if not page.is_closed() for frame in page.frames if not frame.is_detached()
    ]

    async def put(page: Page, frame: Frame) -> None:
        try:
            await frame.evaluate(script)
        except PlaywrightError as error:
            if page.is_closed() or frame.is_detached() or _CONTEXT_DESTROYED in str(error):
                return
            raise _failure(
                "putting Dot's payment guard into the page failed", page, {"frame": frame.url}, error
            ) from error

    try:
        async with asyncio.timeout(timeout_s):
            await asyncio.gather(*(put(page, frame) for page, frame in frames))
    except TimeoutError as error:
        raise BrowserError(
            "putting Dot's payment guard into the page took too long: wait for the page to settle and try again",
            {"url": ", ".join(dict.fromkeys(page.url for page, _ in frames)), "timeout_s": timeout_s},
        ) from error


async def holds_secret_field(page: Page) -> bool:
    """Whether ``page`` holds, in any of its frames, a field that the page marks as taking a secret (item 533): a
    password, a one-time code, a card (:func:`secret_selector`). A page that does not say in time holds one, as a field
    that cannot be asked counts as secret."""
    selector: str = secret_selector()
    try:
        counts: list[int] = await asyncio.gather(
            *(_count(frame.locator(selector)) for frame in page.frames if not frame.is_detached())
        )
    except (TimeoutError, PlaywrightError):
        return True
    return any(counts)


async def shows_filled(page: Page, held: Collection[HeldValue]) -> bool:
    """Whether a field of ``page`` holds one of ``held``, typed into an earlier page of the tab (item 4459). None is
    marked. A page that does not say in time holds one."""
    return await _any_field_holds(page, held, mark=False)


def _applies_to(domain: str, host: str) -> bool:
    """Whether a cookie of ``domain`` (``.example.com`` or ``example.com``) is sent to ``host``, on any path: a script
    of a page can read the ones of a narrower path through a frame of that path."""
    kept: str = domain.lstrip(".").casefold()
    return host.casefold() == kept or host.casefold().endswith(f".{kept}")


async def cookie_secrets(page: Page, url: str) -> tuple[str, ...]:
    """The values of the cookies of ``url``'s site, on any of its paths, that a script may read and that are long enough
    to be a session (item 533): a script that reads ``document.cookie`` hands the model a session. A value shorter than
    :data:`_MIN_HIDDEN_VALUE_CHARS` (``en``, ``1``) is no session, and neither is a plain word (``dismissed``,
    ``accepted``: a cookie of consent), which would be hidden wherever it stands in the chat."""
    host: str = urlsplit(url).hostname or ""
    try:
        cookies: list[Cookie] = await page.context.cookies()
    except PlaywrightError as error:
        raise _failure(
            "reading the cookies, to hide them from what the script gave, failed", page, {}, error
        ) from error
    return session_values([cookie["value"] for cookie in cookies if _applies_to(cookie["domain"], host)])


def session_values(values: Iterable[str]) -> tuple[str, ...]:
    """The values of ``values``, a site's cookies, that are long enough to be a session and no plain word, each once."""
    return tuple(
        dict.fromkeys(
            value for value in values if len(value) >= _MIN_HIDDEN_VALUE_CHARS and _PLAIN_WORD.fullmatch(value) is None
        )
    )


async def measure_viewport(page: Page) -> Viewport:
    """The page area of ``page`` that is on screen. A browser Dot did not size itself (the open Chrome of the user)
    has the size of its window, which only the page can tell."""
    reported: object = await _again_after_navigation(
        page, "measuring the viewport failed", lambda: page.evaluate(_VIEWPORT_SCRIPT)
    )
    if (
        not isinstance(reported, list)
        or len(reported) != 2
        or not all(isinstance(side, int | float) and not isinstance(side, bool) and side > 0 for side in reported)
    ):
        raise BrowserError("the page reported no viewport size", {"url": page.url, "reported": repr(reported)[:200]})
    return Viewport(width=int(reported[0]), height=int(reported[1]))


async def keep_focused(page: Page) -> None:
    """Make ``page`` behave as if its window had focus, as Playwright does in a browser it started itself. Without it a
    tab of the Chrome of the user gets no focus events while another window is in front, and widgets that wait for them
    (autocomplete boxes, editors) stay dead."""
    try:
        session: CDPSession = await page.context.new_cdp_session(page)
        await session.send("Emulation.setFocusEmulationEnabled", {"enabled": True})
    except PlaywrightError as error:
        raise _failure("keeping the page focused failed", page, {}, error) from error


async def bring_to_front(page: Page) -> None:
    """Make ``page`` the visible tab of its window (used when the model switches tabs)."""
    try:
        await page.bring_to_front()
    except PlaywrightError as error:
        raise _failure("switching to the tab failed", page, {}, error) from error


# The dialogs of a page that end a wait for a text when one opens during it (item 698): a cookie banner is not one,
# since the consent handler declines it when it is in the way.
_MODALS: str = f":is([role='dialog'], [role='alertdialog'], dialog[open], [aria-modal='true']):not({_CONSENT_BANNERS})"
TextWaitEnd = Literal["text", "dialog", "timeout"]


async def no_dialog_open(page: Page) -> bool | None:
    """Whether no dialog stands in front of ``page`` (:data:`_MODALS`): one that opens then ends a wait for a text.
    ``None`` when the page did not say within ``_COUNT_TIMEOUT_S`` (item 1134): its script holds its main thread, as
    X's or Google Cloud's does while it builds a view, and the wait asks again within its own time."""
    try:
        return await _count(page.locator(_MODALS).filter(visible=True)) == 0
    except TimeoutError:
        return None
    except PlaywrightError as error:
        raise _failure("looking for a dialog failed", page, {}, error) from error


def _shown(scope: Page | Frame, text: str) -> Locator:
    """Where ``text`` shows in ``scope``, as the page view a run reads names it (item 1154): its visible words, or the
    name of a visible element the view gives by it, a field's placeholder (`textbox "Subject"`), an ``aria-label`` or a
    label's words (a button drawn as an icon, `button "Select image 6"`), an image's alt text (`img "Gallery image"`).
    A wait for a word the view showed only so waited out its whole time: 17 of 69 failed waits of two weeks on the
    owner's Dot, 415 s, had their words in the very view they returned."""
    return (
        scope.get_by_text(text)
        .or_(scope.get_by_label(text))
        .or_(scope.get_by_placeholder(text))
        .or_(scope.get_by_alt_text(text))
        .filter(visible=True)
    )


async def draws_within(page: Page, timeout_s: float) -> bool:
    """Whether ``page`` drew a frame within ``timeout_s``. A click needs frames: Playwright presses only what stood
    still from one to the next. A Chrome just started may draw none for a while (item 4091): when a new copy of it runs
    for the first time, macOS reads the whole app through before the part of it that draws may start, 7 to 12 s in which
    a click of 8 s failed (measured 2026-12-24, Chrome 159). One that ran before drew within 0.1 s."""
    try:
        async with asyncio.timeout(timeout_s):
            await page.evaluate("() => new Promise(drawn => requestAnimationFrame(() => drawn(true)))")
    except TimeoutError:
        return False
    except PlaywrightError as error:
        raise _failure("waiting for the browser to draw failed", page, {}, error) from error
    return True


async def wait_for_text_or_dialog(
    page: Page, text: str, timeout_ms: int, watch_dialogs: bool | None = None
) -> TextWaitEnd:
    """What ended a wait of at most ``timeout_ms`` for ``text`` to become visible, in any of its matches (an earlier
    hidden one, such as a template or a closed menu, does not hold the wait): the text, a dialog that opened in front
    of the page while none was open when the wait began (item 698; the text would not come until it is answered), or
    the time. A dialog that brings the text with it is the text. One wait in the page, for either, so nothing is left
    waiting behind it. ``watch_dialogs`` says whether no dialog was open when a wait made of several began (item 774);
    ``None`` looks now. A page that does not say within ``_COUNT_TIMEOUT_S`` which of them it shows ends this slice of
    the wait as its time does (item 1134): the wait looks again within its own time."""
    wanted: Locator = _shown(page, text)
    dialogs: Locator = page.locator(_MODALS).filter(visible=True)
    try:
        if watch_dialogs is None:
            watch_dialogs = await _count(dialogs) == 0
        target: Locator = wanted.or_(dialogs) if watch_dialogs else wanted
        await target.first.wait_for(state="visible", timeout=timeout_ms)
        if not watch_dialogs or await _count(wanted) > 0:
            return "text"
    except (PlaywrightTimeoutError, TimeoutError):
        return "timeout"
    except PlaywrightError as error:
        raise _failure("waiting for the text failed", page, {"text": text}, error) from error
    return "dialog"


async def text_in_frames(page: Page, text: str) -> bool:
    """Whether ``text`` is visible in one of the first :data:`_PULSE_FRAMES` frames of ``page`` below the main one
    (the review of every module): the snapshot reads an iframe, a sign-in form or a payment box, and a wait for its
    words looked only at the main document, so it waited out its whole time. A frame that does not answer within
    :data:`_PULSE_TIMEOUT_S` counts as not showing it."""
    main: Frame = page.main_frame
    frames: list[Frame] = [frame for frame in page.frames if frame is not main and not frame.is_detached()]

    async def shows(frame: Frame) -> bool:
        try:
            async with asyncio.timeout(_PULSE_TIMEOUT_S):
                return await _shown(frame, text).count() > 0
        except (TimeoutError, PlaywrightError):
            return False

    return any(await asyncio.gather(*(shows(frame) for frame in frames[:_PULSE_FRAMES])))


async def text_shown(page: Page, text: str) -> bool | None:
    """Whether ``text`` is visible on ``page`` now, in its main document or a frame below it (item 1145): what a step
    that expects to see it is asked before it goes. ``None`` when the page did not say within ``_COUNT_TIMEOUT_S``."""
    try:
        if await _count(_shown(page, text)) > 0:
            return True
    except TimeoutError:
        return None
    except PlaywrightError as error:
        raise _failure("looking for the text failed", page, {"text": text}, error) from error
    return await text_in_frames(page, text)


# The file field that a control named by label or by ``aria-controls`` hands its files to, which a custom "choose file"
# button, a label drawn as a button or a dropzone that wraps nothing are made of (item 745): the field of the label the
# element is in (its ``for``, or the field inside it) or the one an id in its ``aria-controls`` names.
# Item 754: or the file field a click at the element's middle reaches, a field made see-through and laid over the button
# it looks like (the one a person's click there opens); ids and points are looked up in the element's own root, a
# shadow root's for a control of a web component. Item 1144: the element is scrolled into view first, as the click
# would be, since no point outside what shows (below a long form, or in a dialog's list) reaches anything.
_CONTROLLED_FIELD_SCRIPT: str = """(element) => {
  const field = (node) => (node instanceof HTMLInputElement && node.type === 'file' ? node : null);
  const root = element.getRootNode();
  const label = element.closest('label');
  const labelled = label && label.control ? field(label.control) : null;
  if (labelled) return labelled;
  for (const id of (element.getAttribute('aria-controls') || '').split(/\\s+/)) {
    const controlled = id && root.getElementById ? field(root.getElementById(id)) : null;
    if (controlled) return controlled;
  }
  element.scrollIntoView({block: 'nearest', inline: 'nearest'});
  const box = element.getBoundingClientRect();
  if (box.width > 0 && box.height > 0 && root.elementFromPoint) {
    const over = field(root.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
    if (over) return over;
  }
  return null;
}"""


async def _file_field_of(trigger: Locator) -> Locator | ElementHandle | None:
    """The file field the files go into for the element ``ref`` names (item 704): the element itself when it is one,
    else the one file field inside it (a label or a box that wraps a hidden field), else the field its label or its
    ``aria-controls`` names (item 745). ``None`` otherwise, and when it holds several: then the element is clicked, and
    the file chooser it opens takes the files. A field next to the element is not taken: it may belong to another
    control than the one the run named."""
    try:
        async with asyncio.timeout(_COUNT_TIMEOUT_S):
            if await trigger.evaluate("e => e instanceof HTMLInputElement && e.type === 'file'"):
                return trigger
        inside: Locator = trigger.locator("input[type=file]")
        if await _count(inside) == 1:
            return inside
        async with asyncio.timeout(_COUNT_TIMEOUT_S):
            controlled: JSHandle = await trigger.evaluate_handle(_CONTROLLED_FIELD_SCRIPT)
        element: ElementHandle | None = controlled.as_element()
        if element is None:
            await controlled.dispose()
        return element
    except TimeoutError:
        return None


async def _only_file_field(page: Page, document: object) -> Locator | None:
    """The file field of the page when it has exactly one: then no other control can be the one the files are for. Only
    while the page is still the document ``document`` marked (:data:`_DOCUMENT_MARK_SCRIPT`): a click that sent a form
    or followed a link has put another page there, perhaps of another site, which the upload was not allowed for."""
    try:
        async with asyncio.timeout(_COUNT_TIMEOUT_S):
            if document is None or await page.evaluate(_DOCUMENT_MARK_SCRIPT) != document:
                return None
        every: Locator = page.locator("input[type=file]")
        return every if await _count(every) == 1 else None
    except TimeoutError:
        return None


# A mark of the document a page holds: the same while it holds that document, another once it holds a new one.
_DOCUMENT_MARK_SCRIPT: str = "() => (window.__dotDocument = window.__dotDocument || crypto.randomUUID())"


async def _document_mark(page: Page) -> object:
    """The mark of the document ``page`` holds (:data:`_DOCUMENT_MARK_SCRIPT`), ``None`` when it cannot be read."""
    try:
        async with asyncio.timeout(_COUNT_TIMEOUT_S):
            return await page.evaluate(_DOCUMENT_MARK_SCRIPT)
    except (TimeoutError, PlaywrightError):
        return None


async def _says(trigger: Locator, script: str) -> bool:
    """Whether ``trigger`` answers ``script`` with true, and in time."""
    try:
        async with asyncio.timeout(_COUNT_TIMEOUT_S):
            return await trigger.evaluate(script) is True
    except TimeoutError:
        return False


async def _click_once(trigger: Locator, timeout_ms: int, force: bool) -> None:
    """Click ``trigger``. A click that went out counts as made although its answer comes late: the page is at work on
    it, perhaps on the file chooser."""
    try:
        await trigger.click(timeout=timeout_ms, force=force)
    except PlaywrightTimeoutError as error:
        if not press_may_have_landed(str(error)):
            raise


async def _chooser_files(
    page: Page, trigger: Locator, paths: list[str], timeout_ms: int, patience_ms: int, latest_ms: int
) -> bool:
    """Click ``trigger`` and hand the files to the file chooser it opens. A click that waits for the element to hold
    still and does not get it within ``patience_ms`` is made once more without that wait, which a custom button that a
    script keeps redrawing never passes (item 745), but only when the element itself is what lies at its middle
    (:data:`_ON_TOP_SCRIPT`): a forced click lands on whatever is there, and a layer over the button (a bar that sends a
    form, a cookie banner) is never clicked in its place. That click and its chooser have ``latest_ms``. Returns whether
    the page did not answer in time once the chooser was given the files: it may be at work on them."""
    try:
        async with page.expect_file_chooser(timeout=timeout_ms) as chooser_info:
            await _click_once(trigger, patience_ms, False)
    except PlaywrightTimeoutError as error:
        if "filechooser" in str(error):
            raise  # the click went through and opened no chooser: a second click would not
        if not await _says(trigger, _ON_TOP_SCRIPT) or await _says(trigger, "(el) => el.matches(':disabled')"):
            if patience_ms == timeout_ms:
                raise  # a forced click would land on what lies over it, and Chrome gives a disabled control none
            return await _chooser_files(page, trigger, paths, timeout_ms, timeout_ms, latest_ms)  # that may change
        async with page.expect_file_chooser(timeout=latest_ms) as chooser_info:
            await _click_once(trigger, _FORCED_CLICK_TIMEOUT_MS, True)
    chooser = await chooser_info.value
    try:
        await chooser.set_files(paths)
    except PlaywrightTimeoutError as error:
        _log.info("browser_upload_answered_late", url=page.url, error=truncate_middle(str(error), 300))
        return True
    return False


_FORCED_CLICK_TIMEOUT_MS: int = 2000
# How long a forced click and its file chooser may take: Chrome lets a page open one for five seconds after a click.
_CHOOSER_LATEST_MS: int = 5500
# Whether the element never holds still and is yet what a click at its middle reaches (item 4442): for a quarter of a
# second it stood nowhere for three frames, on top all the while at the middle it had in the first. (Two alike are no
# rest: the page's clock may stand at the next frame already as the look begins, and a script's timer misses a frame.)
# Never while a wait may still help: on a page opened less than eight seconds ago, whose script may not hear a click
# yet, for a disabled element, and while an animation runs that ends.
_RESTLESS_SCRIPT: str = """(el) => new Promise((resolve) => {
  const began = performance.now();
  if (began < 8000 || el.closest(':disabled, [aria-disabled=true]')) return resolve(false);
  const ends = (one) => one.playState === 'running' && one.effect?.target?.contains(el)
    && Number.isFinite(one.effect.getComputedTiming().endTime);
  let last = el.getBoundingClientRect(), alike = 0;
  const x = last.x + last.width / 2, y = last.y + last.height / 2;
  const look = () => {
    const box = el.getBoundingClientRect(), hit = el.getRootNode().elementFromPoint(x, y);
    alike = ['x', 'y', 'width', 'height'].every((side) => box[side] === last[side]) ? alike + 1 : 0;
    last = box;
    if (alike === 2 || !(hit === el || el.contains(hit))) return resolve(false);
    if (performance.now() - began < 250) return requestAnimationFrame(look);
    resolve(!document.getAnimations().some(ends));
  };
  requestAnimationFrame(look);
  setTimeout(() => resolve(false), 500);  // a page that draws no frames
})"""
# Whether the element is what a click at its middle reaches: itself or an element inside it is the topmost there.
_ON_TOP_SCRIPT: str = """(el) => {
  const box = el.getBoundingClientRect();
  const hit = el.getRootNode().elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
  return !!hit && (hit === el || el.contains(hit));
}"""


async def upload_files(page: Page, ref: str, paths: list[str], timeout_ms: int) -> bool:
    """Hand the files to the file field of the element ``ref`` (:func:`_file_field_of`): straight into it, without a
    click, since sites hide the field off the screen or under an icon and a click on it waits for nothing; else click
    the element and hand them to the file chooser it opens (:func:`_chooser_files`); when that opens none, the only
    file field of the page takes them (item 745). On a page with one, an element that never holds still is clicked
    without waiting for it to (item 4442). Returns whether the page did not answer in time once a chooser had them."""
    trigger: Locator = await live_locator(page, ref, "upload")
    try:
        field: Locator | ElementHandle | None = await _file_field_of(trigger)
        if isinstance(field, ElementHandle):
            try:
                await field.set_input_files(paths, timeout=timeout_ms)
            finally:
                await field.dispose()
            return False
        if field is not None:
            await field.set_input_files(paths, timeout=timeout_ms)
            return False
        document: object = await _document_mark(page)
        patience_ms, latest_ms = timeout_ms, _FORCED_CLICK_TIMEOUT_MS * 2
        if await _only_file_field(page, document) is not None:
            latest_ms = _CHOOSER_LATEST_MS
            if await _says(trigger, _RESTLESS_SCRIPT):
                patience_ms = 1  # Playwright takes 0 for no limit
        try:
            return await _chooser_files(page, trigger, paths, timeout_ms, patience_ms, latest_ms)
        except PlaywrightTimeoutError as chooser_error:  # no chooser: files that one refuses go to no other field
            only: Locator | None = await _only_file_field(page, document)
            if only is None:
                raise
            _log.info("browser_upload_by_only_field", url=page.url, error=truncate_middle(str(chooser_error), 300))
            await only.set_input_files(paths, timeout=timeout_ms)
            return False
    except PlaywrightError as error:
        raise _failure("uploading the files failed", page, {"ref": ref}, error) from error


async def _banner_uncounted(banner: Locator) -> str | None:
    """``None`` when the banner left the page; else why it is taken as still there: it is there, or it could not be
    counted, or not in time."""
    try:
        return None if await _count(banner) == 0 else ""
    except TimeoutError:
        return "the page did not answer the count in time"
    except PlaywrightError as error:
        return truncate_middle(str(error), _ERROR_CHARS)


async def install_consent_handler(page: Page) -> None:
    """Decline cookie banners whenever one blocks an action; banners without a decline button are left alone. A click
    that fails because the banner went away under it (it closed, or the page did) is the outcome the handler is after;
    any other failure of the click is logged with the page's address. Neither reaches Playwright, which would print
    the error to stderr and count the use all the same."""
    banner: Locator = page.locator(_CONSENT_BANNERS).filter(has=page.get_by_role("button", name=_DECLINE_BUTTON)).first

    async def decline() -> None:
        try:
            await banner.get_by_role("button", name=_DECLINE_BUTTON).first.click(timeout=_CONSENT_CLICK_TIMEOUT_MS)
        except PlaywrightError as error:
            if page.is_closed():
                return
            uncounted: str | None = await _banner_uncounted(banner)
            if uncounted is None:
                return
            _log.warning(
                "consent_decline_failed",
                url=truncate_middle(page.url, _ERROR_CHARS),
                error=truncate_middle(str(error), _ERROR_CHARS),
                count_error=uncounted or None,
            )

    await page.add_locator_handler(banner, decline, no_wait_after=True, times=_CONSENT_HANDLER_TIMES)
