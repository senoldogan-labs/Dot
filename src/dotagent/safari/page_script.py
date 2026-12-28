"""The script Dot runs in a page of the owner's Safari (item 1959), through Safari's ``do JavaScript``.

It is one function of one command, a JSON object, and returns a JSON string: Safari hands a script's last value back to
AppleScript as text, and does not wait for a promise, so every command does its work at once and a wait is Dot's own
poll of ``read`` from outside. The page is untrusted: the script only reads the document and acts on the element a ref
names; what it returns is parsed into a model before Dot uses it (:mod:`dotagent.safari.types`).

Refs (``s1``, ``s2``, …) live in the page's window, in a map kept under one property, so that a ref given at a read
names the same element at the next step and an element that stays on the page keeps its ref from one read to the
next. A navigation drops them with the page, as a new snapshot in Chrome does.
"""

import json

from dotagent.core.types import JsonObject
from dotagent.safari.card_fields import CARD_FIELD_PATTERNS
from dotagent.safari.eval_script import PAGE_GUARD

# The page script. ``cmd`` is the command Dot sends, written into the script as a JSON literal by :func:`page_command`;
# ``guarding`` gives the document's payment guard, for the commands of ``safari_eval`` alone.
_SCRIPT: str = r"""
(function (cmd, guarding) {
  "use strict";
  const KEY = "__dotSafariRefs";
  // The page's own scripts ran before Dot's: the name holds the tab's mark, which none of them knows.
  const HERE = KEY + (cmd.tab || "");
  const state = window[HERE] || (window[HERE] = { n: 0, byRef: new Map(), refOf: new WeakMap(), tab: "" });
  // What is known as secret in this document stays so for a chat that comes to it later.
  const held = window[KEY + "Held"];
  const known = held && held.passwords instanceof Set && held.secrets instanceof Set ? held
    : (window[KEY + "Held"] = { passwords: new Set(), secrets: new Set() });
  const INTERACTIVE_ROLES = new Set([
    "button", "link", "checkbox", "radio", "tab", "menuitem", "menuitemcheckbox", "menuitemradio", "option",
    "switch", "combobox", "textbox", "searchbox", "spinbutton", "slider", "listbox", "treeitem"
  ]);
  const INPUT_ROLES = {
    checkbox: "checkbox", radio: "radio", button: "button", submit: "button", reset: "button", image: "button",
    file: "button", range: "slider", number: "spinbutton", search: "searchbox", color: "button"
  };
__CARD_FIELD_PATTERNS__
  const PASSWORD_WORDS = new RegExp(
    "passw|passcode|parola|[s\\u015f]ifre|salasana|kennwort|l[o\\u00f6]senord|mot de passe|contrase", "u");
  // At most `max` units of a text and no half of a character: an emoji is two units, and Dot refuses an answer that
  // holds one alone, the whole page with it.
  const cut = (text, max) => String(text || "").slice(0, max).replace(/[\ud800-\udbff]$/, "").toWellFormed();
  // A sign that draws nothing inside a word (a soft hyphen, a joiner, a mark of direction) is no part of it: a page
  // hyphenates "Jetzt be-zahlen" with one, and a person reads one word.
  const UNSEEN = new RegExp(
    "[\\u00ad\\u034f\\u061c\\u115f\\u1160\\u17b4\\u17b5\\u180b-\\u180e\\u200b-\\u200f\\u202a-\\u202e\\u2060-\\u206f" +
    "\\u3164\\ufe00-\\ufe0f\\ufeff\\uffa0]", "g");
  // A letter of an icon font (a sign of no alphabet) is a picture and no word.
  const clean = (text, max) =>
    cut(String(text || "").replace(UNSEEN, "").replace(/\p{Co}/gu, "")
      .replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029]/g, " ")
      .replace(/\s+/g, " ").trim(), max);
  // The words and the nodes of one control that are read at most; one that holds more says so.
  const WORDS = 4000;
  const NODES = 1000;
  // A name keeps both its ends: the words that pay may stand last on a card that is one link.
  const named = (whole) =>
    whole.length <= 160 ? whole : clean(whole.slice(0, 100), 100) + " \u2026 " + clean(whole.slice(-56), 56);

  function documents() {
    const found = [];
    const visit = (doc, depth) => {
      found.push(doc);
      if (depth >= 3) return;
      for (const frame of doc.querySelectorAll("iframe, frame")) {
        let inner = null;
        try { inner = frame.contentDocument; } catch (error) { inner = null; }
        if (inner && inner.documentElement) visit(inner, depth + 1);
      }
    };
    visit(document, 0);
    return found;
  }

  function elementsOf(root, into) {
    for (const element of root.querySelectorAll("*")) {
      into.push(element);
      if (element.shadowRoot) elementsOf(element.shadowRoot, into);
    }
    return into;
  }

  // The windows a window numbers: its frames, an `embed`'s and an `object`'s among them, at any site.
  function numbered(view) {
    const found = [];
    for (let index = 0; view[index] !== undefined; index += 1) found.push(view[index]);
    return found;
  }

  function everyDocument() {
    // Every document of this site a script could read from here: every frame at any depth, those in shadow roots too.
    const found = new Set();
    const next = [window];
    while (next.length) {
      let doc = null;
      const view = next.pop();
      try { doc = view.document; } catch (error) { doc = null; }
      next.push(...numbered(view));
      if (!doc || found.has(doc)) continue;
      found.add(doc);
      for (const element of elementsOf(doc, [])) {
        if (/^(iframe|frame|object)$/i.test(element.tagName) && element.contentWindow) next.push(element.contentWindow);
      }
    }
    return Array.from(found);
  }

  // A field a script would read whole, Safari's AutoFill among what fills it, keeps the script off the page and its
  // value back.
  const holdsSecret = () => everyDocument().flatMap((doc) => elementsOf(doc, []))
    .some((element) => /password|one-time-code|cc-/.test(markOf(element)));

  function roleOf(element) {
    const own = (element.getAttribute("role") || "").trim().split(/\s+/)[0];
    if (own) return clean(own, 40).toLowerCase();
    const tag = element.tagName.toLowerCase();
    if (tag === "a" && element.hasAttribute("href")) return "link";
    if (tag === "button" || tag === "summary") return "button";
    if (tag === "select") return element.multiple || element.size > 1 ? "listbox" : "combobox";
    if (tag === "textarea") return "textbox";
    if (tag === "input") return INPUT_ROLES[(element.type || "text").toLowerCase()] || "textbox";
    if (/^h[1-6]$/.test(tag)) return "heading";
    if (element.isContentEditable && !(element.parentElement && element.parentElement.isContentEditable)) {
      return "textbox";
    }
    return "generic";
  }

  function under(node) {
    // What a person sees under an element: its shadow root where it has one, and in a slot what the page put there.
    const put = node.tagName === "SLOT" ? node.assignedNodes({ flatten: true }) : [];
    return put.length ? put : Array.from((node.shadowRoot || node).childNodes);
  }

  function above(node) {
    return node.assignedSlot || node.parentElement || (node.getRootNode && node.getRootNode().host) || null;
  }

  function wordsOf(node, left) {
    // The words a person reads on an element, wherever the page keeps them: its text, what stands in a slot or in a
    // shadow root, the name of a picture and the text drawn in it, and what a style writes before and after it. The
    // node past the last of `left` is not read, and `left.short` says so.
    if (left.nodes <= 0) {
      left.short = true;
      return "";
    }
    left.nodes -= 1;
    if (node.nodeType === 3) return node.data;
    if (node.nodeType !== 1 || /^(script|style|noscript|template)$/i.test(node.tagName)) return "";
    const view = node.ownerDocument.defaultView;
    const style = view.getComputedStyle(node);
    if (style.display === "none" || style.visibility === "hidden") return "";
    const tag = node.tagName.toLowerCase();
    const drawing = node.namespaceURI === "http://www.w3.org/2000/svg";
    if (drawing && /^(title|desc|metadata)$/.test(tag)) return "";
    if (tag === "br") return " ";
    if (tag === "img" || (tag === "input" && node.type === "image")) return " " + (node.alt || node.title || "") + " ";
    if (tag === "use") return " " + usedWords(node, left) + " ";
    if (["input", "textarea", "select"].includes(tag)) return "";
    const drawn = (which) => {
      const said = String(view.getComputedStyle(node, which).content || "").replace(/url\([^)]*\)/g, "");
      return Array.from(said.matchAll(/"((?:[^"\\]|\\.)*)"/g)).map((one) => one[1]).join("");
    };
    const words = drawn("::before") + under(node).map((one) => wordsOf(one, left)).join("") + drawn("::after");
    if (tag === "svg") return " " + svgLabel(node) + " " + words + " ";
    return /^(inline|contents)/.test(style.display) ? words : " " + words + " ";
  }

  function svgLabel(node) {
    const title = Array.from(node.children).find((one) => one.tagName.toLowerCase() === "title");
    return node.getAttribute("aria-label") || (title && title.textContent) || "";
  }

  function usedWords(node, left) {
    // A drawing may stand elsewhere in the page and be used here by its id.
    const at = String(node.getAttribute("href") || node.getAttribute("xlink:href") || "");
    const used = at.startsWith("#") ? node.ownerDocument.getElementById(at.slice(1)) : null;
    return used && !used.contains(node) ? under(used).map((one) => wordsOf(one, left)).join("") : "";
  }

  function textOfIds(element, ids, left) {
    // The ids are those of the element's own tree: a shadow root's are not the document's.
    const root = element.getRootNode();
    return ids.split(/\s+/).map((id) => (root.getElementById ? root.getElementById(id) : null)).filter(Boolean)
      .map((labelled) => wordsOf(labelled, left)).join(" ");
  }

  function labelsOf(element, left) {
    // Everything the page calls a field by, whichever of them its name is taken from.
    const labels = element.labels ? Array.from(element.labels).map((one) => wordsOf(one, left)) : [];
    const by = element.getAttribute("aria-labelledby");
    return [by ? textOfIds(element, by, left) : "", element.getAttribute("aria-label"), ...labels,
      element.getAttribute("placeholder"), element.getAttribute("title"), element.getAttribute("name"), element.id];
  }

  function saidOf(element, role, left) {
    // Every word a control is called by, whole.
    const told = (text) => {
      const out = hide(text);
      if (out !== String(text || "")) left.hid = true;
      return clean(out, WORDS + 1);
    };
    const first = (all) => {
      for (const one of all) {
        const words = told(one);
        if (words) return words;
      }
      return "";
    };
    const tag = element.tagName.toLowerCase();
    const type = String(element.type || "").toLowerCase();
    const said = labelsOf(element, left).slice(0, -2);
    if (tag === "input" && type === "image") return first([...said.slice(0, 2), element.alt, said.at(-1)]);
    if (tag === "input" && ["button", "submit", "reset"].includes(type)) {
      // A field that was a password's a moment ago, turned into a button, would be called by the password.
      // One with no words of the page's own is drawn with the browser's.
      const drawn = { submit: "Submit", reset: "Reset" }[type];
      return first([...said.slice(0, 2), isPassword(element) ? "" : element.value, said.at(-1), drawn]);
    }
    if (["input", "textarea", "select"].includes(tag)) return first(said);
    const label = first(said.slice(0, 2));
    // What stands in a field that a person writes in is its value; on any other element it is what the element says.
    if (role === "textbox" && element.isContentEditable) {
      return label || first([element.getAttribute("title"), element.getAttribute("placeholder")]);
    }
    const shown = told(tag === "img" ? element.alt : wordsOf(element, left));
    // A label that says something else than what stands on the control is no word of what it does: both are said, and
    // each is judged.
    if (label && shown && !label.toLowerCase().includes(shown.toLowerCase())) {
      left.parts = [cut(label, WORDS), cut(shown, WORDS)];
      return label + " \u00b7 " + shown;
    }
    return label || shown || first([element.getAttribute("title")]);
  }

  function nameOf(element, role) {
    // What the element is called (`name`), the whole of it where that is longer (`said`), its label and what stands on
    // it where the two differ (`parts`), and what its page's makers call a control that shows no word (`hint`).
    // `veiled`: a secret Dot knows stands among the words and is not told; `partly`: there are more than Dot reads.
    const left = { nodes: NODES, short: false, hid: false };
    const whole = saidOf(element, role, left);
    const called = { name: named(whole.slice(0, WORDS)) };
    if (whole.length > 160) called.said = cut(whole, WORDS);
    if (left.parts) called.parts = left.parts;
    if (left.hid) called.veiled = true;
    if (left.short || whole.length > WORDS) called.partly = true;
    const hint = whole ? "" : hintOf(element);
    if (hint) called.hint = hint;
    return called;
  }

  function hintOf(element) {
    // What a page's makers call a control that shows no word, an icon alone: "btn-payNow" is judged as "btn pay Now".
    // A class that only says how it looks ("dark:p-2", "right-4") is left out.
    const icon = element.querySelector && element.querySelector("use, i, svg, [class]");
    const classes = (one) => String((one && one.getAttribute("class")) || "").split(/\s+/)
      .filter((word) => !/[:\d\[]/.test(word)).join(" ");
    const said = [element.id, element.getAttribute("data-testid"), classes(element),
      icon && (icon.getAttribute("href") || classes(icon))].map((one) => clean(hide(one), 60)).join(" ")
      .replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[^\p{L}\d]+/gu, " ").trim();
    return clean(said, 160);
  }

  function visible(element) {
    const box = element.getBoundingClientRect();
    if (box.width <= 0 || box.height <= 0) {
      // A checkbox or a radio button drawn by its label is often an input of no size: its label is what shows.
      const tag = element.tagName.toLowerCase();
      const type = (element.type || "").toLowerCase();
      if (!(tag === "input" && (type === "checkbox" || type === "radio") && element.labels && element.labels.length)) {
        return false;
      }
    }
    if (typeof element.checkVisibility === "function") {
      return element.checkVisibility({ checkVisibilityCSS: true });
    }
    const style = element.ownerDocument.defaultView.getComputedStyle(element);
    return style.visibility !== "hidden" && style.display !== "none";
  }

  function interactive(element, role) {
    if (INTERACTIVE_ROLES.has(role)) return true;
    const tag = element.tagName.toLowerCase();
    if (tag === "input") return (element.type || "").toLowerCase() !== "hidden";
    if (element.hasAttribute("onclick")) return true;
    const tabindex = element.getAttribute("tabindex");
    if (tabindex !== null && tabindex !== "-1" && role !== "generic") return true;
    return false;
  }

  function pointerOnly(element) {
    // A control a page drew from a div or a span: it shows a pointer that its parent does not.
    const tag = element.tagName.toLowerCase();
    if (!["div", "span", "li", "img", "label", "td", "p", "svg"].includes(tag)) return false;
    const view = element.ownerDocument.defaultView;
    if (view.getComputedStyle(element).cursor !== "pointer") return false;
    const parent = element.parentElement;
    return !parent || view.getComputedStyle(parent).cursor !== "pointer";
  }

  function refOf(element) {
    let ref = state.refOf.get(element);
    if (!ref || state.byRef.get(ref) !== element) {
      state.n += 1;
      ref = "s" + state.n;
      state.refOf.set(element, ref);
      state.byRef.set(ref, element);
    }
    return ref;
  }

  function isPassword(element) {
    // A password the page shows as text ("show password") is still one (item 4093): the field a read found hidden,
    // one that the page names as a password's, or another one with the same words in it.
    if (element.type === "password") known.passwords.add(element);
    const words = String(element.value || "").trim();
    const tag = element.tagName.toLowerCase();
    const typed = !["button", "submit", "reset", "checkbox", "radio", "hidden", "image"].includes(element.type);
    const secret = known.passwords.has(element) || (words.length > 3 && known.secrets.has(words)) ||
      (tag === "input" && typed && [...labelsOf(element, { nodes: 400 }), element.getAttribute("autocomplete")]
        .some((one) => PASSWORD_WORDS.test(String(one || "").toLowerCase())));
    if (secret && words.length > 3) known.secrets.add(words);
    return secret;
  }

  function keepSecret(element) {
    // What no word of the page may show again: a password, a card's number and a code sent to the owner.
    if (isPassword(element)) return;
    const value = String(element.value || "").trim();
    if (paysByNumber(value)) known.secrets.add(value.replace(/[ \-]/g, ""));
    else if (/one-time-code/.test(element.getAttribute("autocomplete") || "") && value.length > 5) {
      known.secrets.add(value);
    }
  }

  function spellings(secret) {
    // The ways a page writes a secret: as it is, with its blanks drawn as one, in an address, and in the letters a
    // style gives it; a card's number in groups.
    const all = [secret, secret.replace(/\s+/g, " "), encodeURIComponent(secret.toWellFormed()),
      encodeURIComponent(secret.toWellFormed()).replace(/%20/g, "+")];
    if (secret.length > 7) all.push(secret.toLowerCase(), secret.toUpperCase());
    return Array.from(new Set(all)).sort((one, other) => other.length - one.length);
  }

  function hide(text) {
    // No word the page shows may hold a secret it knows: a "show" control writes it beside its field, or into it.
    let said = String(text || "");
    for (const secret of known.secrets) {
      for (const one of spellings(secret)) if (said.includes(one)) said = said.split(one).join("\u2022\u2022\u2022");
      if (/^\d{13,19}$/.test(secret)) {
        said = said.replace(new RegExp(Array.from(secret).join("[\\s-]*"), "g"), "\u2022\u2022\u2022");
      }
    }
    return said;
  }

  function paysByNumber(text) {
    // A card's number by its digits: 13 to 19 of them, the last of which proves the others.
    const digits = String(text || "").replace(/[ \-]/g, "");
    if (!/^\d{13,19}$/.test(digits)) return false;
    let sum = 0;
    Array.from(digits).reverse().forEach((digit, at) => {
      const twice = Number(digit) * (at % 2 ? 2 : 1);
      sum += twice > 9 ? twice - 9 : twice;
    });
    return sum % 10 === 0;
  }

  function markOf(element) {
    return clean(fieldMark(element), 200);
  }

  function fieldMark(element) {
    const tag = element.tagName.toLowerCase();
    if (!["input", "textarea", "select"].includes(tag) && !element.isContentEditable) return "";
    // A field that hides its words says so beside what they are: a card's code is often typed into one.
    const kind = cardMark(element) || String(element.getAttribute("autocomplete") || "");
    return (isPassword(element) ? "password " + kind : kind).trim();
  }

  function cardMark(element) {
    // A card field the page forgot to mark is still a card field (item 4093): one that holds a card's number, or that
    // the page calls so by any of its labels. Checked before autocomplete, since a checkout's autocomplete="off" says
    // nothing about what the field takes.
    return paysByNumber(element.value) ? "cc-number" : cardWords(element);
  }

  function cardWords(element) {
    const said = labelsOf(element, { nodes: 400 }).map((one) => clean(one, 200).toLowerCase());
    if (said.some(namesCardNumber)) return "cc-number";
    // What the page says of its field comes before a guess by words: a code sent to the owner is no card's.
    const tokens = String(element.getAttribute("autocomplete") || "").toLowerCase().split(/\s+/);
    if (tokens.includes("one-time-code")) return "";
    return said.some((one) => CARD_CODE.test(one)) ? "cc-csc" : "";
  }

  const seen = new Map();
  function pressable(root) {
    // The buttons under `root`, and what a page may have drawn as one: an element that takes a click and is no field,
    // no tab and no link that leads to a page.
    if (seen.has(root)) return seen.get(root);
    const buttons = [];
    const others = [];
    for (const one of elementsOf(root, [])) {
      const role = roleOf(one);
      if (role === "button" || role === "menuitem") {
        if (visible(one)) buttons.push(one);
      } else if (drawnAsButton(one, role) && visible(one)) others.push(one);
    }
    const found = { buttons: buttons, others: others };
    seen.set(root, found);
    return found;
  }

  function drawnAsButton(element, role) {
    if (role === "link") return /^\s*(#|javascript:|$)/i.test(element.getAttribute("href") || "");
    return role === "generic" && (interactive(element, role) || pointerOnly(element));
  }

  function nearButtons(element) {
    // The buttons Enter in a field may press, as the page names them now: its form's, wherever they stand, else those
    // of the elements around it, up to three that hold more than the one before, while they are small or none was
    // found.
    // `beyond` are those around a form that has buttons of its own, and what is no button but takes a click: Enter may
    // press one all the same, and Dot counts it where it pays.
    const found = [];
    const others = [];
    const add = (into, all) => {
      for (const one of all) if (one !== element && !found.includes(one) && !into.includes(one)) into.push(one);
    };
    const form = element.form || (element.closest && element.closest("form"));
    if (form) {
      add(found, pressable(form).buttons);
      add(found, Array.from(form.elements).filter((one) => roleOf(one) === "button" && visible(one)));
      add(others, pressable(form).others);
    }
    const own = found.length;
    let around = above(element);
    for (let level = 0; around && level < 3; around = above(around)) {
      const root = around.shadowRoot || around;
      const size = elementsOf(root, []).length;
      if (size > 80 && (found.length || size > 400)) break;
      if (around.childElementCount > 1 || around.shadowRoot) level += 1;
      add(found, pressable(root).buttons);
      add(others, pressable(root).others);
    }
    const near = (one, beyond) => Object.assign({ role: roleOf(one), beyond: beyond }, nameOf(one, roleOf(one)));
    return [...found.slice(0, 200).map((one, at) => near(one, own > 0 && at >= own)),
      ...others.filter((one) => !found.includes(one)).slice(0, 100).map((one) => near(one, true))];
  }

  function describe(element) {
    const role = roleOf(element);
    const tag = element.tagName.toLowerCase();
    const item = Object.assign(
      { ref: refOf(element), role: role, tag: clean(tag, 40), mark: markOf(element) }, nameOf(element, role));
    if (tag === "input" || tag === "textarea") {
      const type = (element.type || "").toLowerCase();
      if (type === "checkbox" || type === "radio") item.checked = Boolean(element.checked);
      else if (!["button", "submit", "reset", "image", "file"].includes(type)) {
        // Of a secret field Dot is told how long its value is, and in any other field a password it knows is hidden.
        const value = String(element.value || "");
        const secret = /password|one-time-code|cc-/.test(item.mark);
        item.value = secret ? "\u2022".repeat(Math.min(value.length, 64)) : cut(hide(value), 2000);
      }
    } else if (tag === "select") {
      const chosen = element.selectedOptions && element.selectedOptions[0];
      item.value = chosen ? clean(hide(chosen.text), 160) : "";
      item.options = Array.from(element.options).slice(0, 30).map((option) => clean(hide(option.text), 60));
    } else if (role === "textbox" && element.isContentEditable) {
      item.value = clean(hide(element.innerText), 400);
    } else if (element.getAttribute("aria-checked") !== null) {
      item.checked = element.getAttribute("aria-checked") === "true";
    }
    if (["textbox", "searchbox", "combobox", "spinbutton", "checkbox", "radio"].includes(role)) {
      item.near = nearButtons(element);
    }
    if (element.disabled || element.getAttribute("aria-disabled") === "true") item.disabled = true;
    if (element.ownerDocument.activeElement === element) item.focused = true;
    if (role === "heading") {
      const level = tag.match(/^h([1-6])$/);
      item.level = Number(level ? level[1] : element.getAttribute("aria-level") || 0);
    }
    return item;
  }

  function read(limit, textChars) {
    const items = [];
    let more = 0;
    const found = documents().flatMap((doc) => elementsOf(doc, []));
    // First every secret field of the page, a hidden one and one past the limit included, then what is shown.
    for (const element of found) if (element.tagName.toLowerCase() === "input") keepSecret(element);
    for (const element of found) {
      const role = roleOf(element);
      const wanted = role === "heading" || interactive(element, role) || pointerOnly(element);
      if (!wanted || !visible(element)) continue;
      if (items.length >= limit) { more += 1; continue; }
      items.push(describe(element));
    }
    const body = document.body ? document.body.innerText || "" : "";
    return {
      url: String(location.href), title: clean(hide(document.title), 300), ready: document.readyState,
      elements: items, more: more, text: cut(hide(body), textChars), text_chars: body.length
    };
  }

  function byRef(ref) {
    const element = state.byRef.get(ref);
    if (!element || !element.isConnected) return null;
    return element;
  }

  function focusAsAClick(element) {
    // The focus goes where a person's click puts it: to the element or the nearest around it that takes it, and away
    // from where it was when nothing does. A key sent next is judged as going where the click went (item 4093).
    const root = element.getRootNode();
    for (let one = element; one; one = one.parentElement) {
      if (typeof one.focus === "function") one.focus({ preventScroll: true });
      if (root.activeElement === one) return;
    }
    const held = root.activeElement || element.ownerDocument.activeElement;
    if (held && held !== element.ownerDocument.body) held.blur();
  }

  function pointer(element) {
    element.scrollIntoView({ block: "center", inline: "center" });
    const view = element.ownerDocument.defaultView;
    const init = { bubbles: true, cancelable: true, composed: true, view: view };
    asJudged(element, () => {
      for (const type of ["pointerover", "pointerdown", "mousedown", "pointerup", "mouseup"]) {
        const Kind = type.startsWith("pointer") && view.PointerEvent ? view.PointerEvent : view.MouseEvent;
        element.dispatchEvent(new Kind(type, init));
      }
      focusAsAClick(element);
      element.click();
    });
  }

  function asJudged(element, act) {
    // The policy judged this element's press before the step came here, so the guard an earlier script left in the
    // document does not judge it a second time, more loosely (item 4377).
    const tally = window[cmd.tally];
    return tally ? tally.press(element, act) : act();
  }

  function setValue(element, text) {
    const view = element.ownerDocument.defaultView;
    element.scrollIntoView({ block: "center", inline: "center" });
    element.focus({ preventScroll: true });
    if (element.isContentEditable && !("value" in element)) {
      const range = element.ownerDocument.createRange();
      range.selectNodeContents(element);
      const selection = view.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      element.ownerDocument.execCommand("insertText", false, text);
      return clean(element.innerText, 100000) === clean(text, 100000);
    }
    const proto = element.tagName.toLowerCase() === "textarea" ? view.HTMLTextAreaElement.prototype
      : view.HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value").set;
    setter.call(element, text);
    const typed = { bubbles: true, composed: true, inputType: "insertText", data: text };
    element.dispatchEvent(new view.InputEvent("input", typed));
    element.dispatchEvent(new view.Event("change", { bubbles: true }));
    return element.value === text;
  }

  function choose(element, text) {
    const view = element.ownerDocument.defaultView;
    const wanted = clean(text, 200).toLowerCase();
    const options = Array.from(element.options || []);
    const option = options.find((one) => clean(one.text, 200).toLowerCase() === wanted) ||
      options.find((one) => String(one.value).toLowerCase() === wanted);
    if (!option) return { done: false, detail: "no option is named " + clean(text, 60) };
    focusAsAClick(element);
    element.value = option.value;
    element.dispatchEvent(new view.Event("input", { bubbles: true }));
    element.dispatchEvent(new view.Event("change", { bubbles: true }));
    return { done: true, verified: element.value === option.value, detail: "chose " + clean(hide(option.text), 60) };
  }

  function checked(element) {
    if ("checked" in element && (element.type === "checkbox" || element.type === "radio")) return element.checked;
    return element.getAttribute("aria-checked") === "true";
  }

  function press(element, key) {
    const target = element || document.activeElement || document.body;
    const view = target.ownerDocument.defaultView;
    const name = String(key);
    const init = { key: name, code: name, bubbles: true, cancelable: true, composed: true };
    const kept = asJudged(target, () => {
      const down = target.dispatchEvent(new view.KeyboardEvent("keydown", init));
      target.dispatchEvent(new view.KeyboardEvent("keyup", init));
      return down;
    });
    if (!kept) return "the page handled " + name;
    // Enter sends the key and nothing else (item 4093): it never clicks the focused control and never submits
    // its form, because what it would press was not judged as a click is. The button is clicked by its ref.
    return "sent " + name;
  }

  function sameWords(now, read) {
    // Whether an element, or a button beside one, says what it said when it was read.
    return ["role", "beyond", "name", "said", "hint", "veiled", "partly"]
      .every((one) => (now[one] || "") === (read[one] || ""));
  }

  function step(command) {
    if (typeof command.url === "string" && String(location.href).split("#")[0] !== command.url.split("#")[0]) {
      return { done: false, detail: "the tab shows another page than the one you last read: read it again" };
    }
    const element = command.ref ? byRef(command.ref) : null;
    if (command.ref && !element) {
      return { done: false, detail: "no element " + command.ref + " on the page now: read the page again" };
    }
    if (element && typeof command.role === "string" && roleOf(element) !== command.role) {
      return { done: false, detail: "element " + command.ref + " no longer shows what was read: read the page again" };
    }
    if (element && typeof command.mark === "string" && markOf(element) !== command.mark) {
      return { done: false, detail: "element " + command.ref + " no longer shows what was read: read the page again" };
    }
    if (element && command.called && !sameWords(nameOf(element, roleOf(element)), command.called)) {
      return { done: false, detail: "element " + command.ref + " no longer shows what was read: read the page again" };
    }
    if (element && !visible(element)) {
      return { done: false, detail: "element " + command.ref + " is not shown any more: read the page again" };
    }
    if (element && (element.disabled || element.getAttribute("aria-disabled") === "true")) {
      return { done: false, detail: "element " + command.ref + " is disabled now: the page does not take it" };
    }
    switch (command.action) {
      case "click":
        pointer(element);
        return { done: true, detail: "clicked" };
      case "fill":
        if (element.tagName.toLowerCase() === "select") return choose(element, command.text);
        return { done: true, verified: setValue(element, command.text), detail: "filled" };
      case "select":
        return choose(element, command.text);
      case "check":
      case "uncheck": {
        const wanted = command.action === "check";
        if (checked(element) !== wanted) pointer(element);
        else focusAsAClick(element);
        return { done: true, verified: checked(element) === wanted, detail: wanted ? "checked" : "unchecked" };
      }
      case "press": {
        // Enter goes to the element it was judged at and to no other, beside the buttons it was judged by (item 4093):
        // between two steps a page can give the focus to a button that pays, or name the one beside a field anew.
        if (command.key === "Enter" && !element) return { done: false, detail: "Enter needs the ref it goes to" };
        if (element) focusAsAClick(element);
        const near = command.near ? nearButtons(element) : null;
        const same = near && near.length === command.near.length &&
          near.every((one, at) => sameWords(one, command.near[at]));
        if (near && !same) {
          return { done: false, near: near, detail: "the buttons beside " + command.ref + " changed" };
        }
        return { done: true, detail: press(element, command.key) };
      }
      case "scroll_into_view":
        element.scrollIntoView({ block: "center", inline: "center" });
        return { done: true, detail: "scrolled into view" };
      default:
        return { done: false, detail: "unknown action" };
    }
  }

  function counted(command) {
    // A guard an earlier script left in the document stops the press a page's handler makes of a control that pays, and
    // nothing says so but its count (item 4377).
    const tally = window[cmd.tally];
    const before = tally ? tally.count() : 0;
    const done = step(command);
    if (!tally || tally.count() === before) return done;
    return { done: false, detail: "Dot's payment guard stopped what it led to, a press on a control that pays: the " +
      "owner presses that themselves" };
  }

  const kept = (mark) => {
    // What a site keeps for one tab alone, where it may keep anything.
    try {
      if (mark) sessionStorage.setItem(KEY, mark);
      return sessionStorage.getItem(KEY) || "";
    } catch (error) { return ""; }
  };

  function answer() {
    if (cmd.tab) {
      // A step acts in the very document that was read. A look may find the tab in another document of the same site.
      if (state.tab !== cmd.tab && !cmd.follow && (cmd.op === "step" || kept() !== cmd.tab)) {
        return { ok: false, other: true };
      }
      state.tab = cmd.tab;
      kept(cmd.tab);
    }
    if (cmd.at && String(location.href).split("#")[0] !== String(cmd.at).split("#")[0]) {
      return { ok: false, other: true };
    }
    if (cmd.op === "read") return { ok: true, page: read(cmd.limit, cmd.text_chars) };
    if (cmd.op === "step") return { ok: true, step: counted(cmd.step), url: String(location.href) };
    if (cmd.op === "guard") {
      // A tab another page opened (window.open) can reach that page, which has no guard: a script presses Pay there,
      // or sends it to another address of this site first and presses there.
      if (window.opener && !window.opener.closed) return { ok: true, reached: true, url: String(location.href) };
      if (cmd.hide_secrets && holdsSecret()) return { ok: true, secret: true, url: String(location.href) };
      const slot = guarding();
      slot.ready(cmd.call);
      return { ok: true, url: String(location.href), cookies: slot.cookies() };
    }
    if (cmd.op === "poll") {
      const slot = window[cmd.slot];
      const secret = Boolean(cmd.hide_secrets) && holdsSecret();
      return { ok: true, run: slot ? slot.poll(cmd.call) : null, secret: secret };
    }
    if (cmd.op === "where") {
      const body = hide(document.body ? document.body.innerText || "" : "");
      // Words that are waited for are looked for in the whole of the page's text, however long it is.
      const plain = (text) => clean(text, text.length).toLowerCase();
      const shows = Boolean(cmd.wanted) && plain(body).includes(plain(cmd.wanted));
      const text = cut(body, cmd.text_chars);
      return { ok: true, url: String(location.href), ready: document.readyState, text: text, shows: shows };
    }
    return { ok: false, error: "unknown op" };
  }

  try {
    return JSON.stringify(answer());
  } catch (error) {
    return JSON.stringify({ ok: false, error: clean(String(error && error.message || error), 300) });
  }
})
""".replace("__CARD_FIELD_PATTERNS__\n", CARD_FIELD_PATTERNS.lstrip("\n"))


def page_command(command: JsonObject) -> str:
    """The page script called with ``command``, as the source ``do JavaScript`` runs. The command is a JSON literal in
    ASCII, so no character of it (a quote, U+2028) can end the literal or break the script. The ``guard`` command
    carries the payment guard with it, to be put in once the page is known to be the chat's."""
    given: str = json.dumps(command, ensure_ascii=True)
    if command.get("op") != "guard":
        return f"{_SCRIPT.strip()}({given})"
    return f"{_SCRIPT.strip()}({given}, function () {{ return {PAGE_GUARD}; }})"
