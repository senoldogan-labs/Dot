"""The run's own script in a page of the owner's Safari (``safari_eval``, item 4377), and the payment guard around it.

Two calls of ``do JavaScript``. The first is the page script's ``guard`` command
(:mod:`dotagent.safari.page_script`): it puts :data:`PAGE_GUARD` into the document, and none of the model's text is
in that call. The second (:func:`start_source`) holds the text: its first statement ends the program unless the
document is the one the first call ran in, so no statement of the text runs before the guard.

The guard is Dot's payment guard (:mod:`dotagent.browser.payment_guard`, item 2976), against a careless script that
presses a control that pays; a script that sets out to pay can do it in ways no guard in a page sees, in either browser.
It goes into the page and every frame of its site: those there now, one whose load the page hears of, and one a script
reads through ``contentWindow`` or ``contentDocument``. A window the script or the page opens is watched as Chrome's
guard watches one. Since a listener the page put on its window before the guard would hear a script's press first,
``click()``, ``dispatchEvent()`` and ``requestSubmit()`` are judged before they send anything. Each stopped press is
counted, as Safari has no channel back to Dot. A press of ``safari_act`` is a script's event too, but the policy judged
its element before: the guard lets that one through, and still stops what the page presses from its handlers.

Safari's ``do JavaScript`` waits for no promise: a script that gives one is started and asked after
(:mod:`dotagent.safari.desk`) until it settles.

The page is untrusted and the script runs in its world, so what comes back is the page's own word: it is parsed into a
model and fenced. No ``eval``, no markup and no ``script`` element is used, so a page's Content-Security-Policy and
Trusted Types do not stand in the way.
"""

import json
import secrets
from typing import Final

from dotagent.browser.driver import CUT_MARGIN_CHARS, SCRIPT_VALUE_CHARS
from dotagent.browser.payment_guard import PAYMENT_GUARD_BINDING, PRESS_EVENTS, SAFARI_GUARD_INSTALLER

# The name the guard and the runs are kept under in a document: new for each Dot process, as the guard's own names are.
SLOT: Final[str] = f"__s{secrets.token_hex(6)}"

_AROUND: Final[str] = r"""
(function (names, install) {
  const held = window[names.slot];
  if (held) { held.guard(window); return held; }
  // Taken at the first install: a script may have patched any of these by the time a frame or a window is guarded.
  const apply = Reflect.apply;
  const define = Object.defineProperty;
  const describe = Object.getOwnPropertyDescriptor;
  const own = Object.prototype.hasOwnProperty;
  const Trap = Proxy;
  const stringify = JSON.stringify;
  const getter = (proto, name) => describe(proto, name).get;
  const inDocument = Document.prototype.querySelectorAll;
  const inShadow = DocumentFragment.prototype.querySelectorAll;
  const shadowOf = getter(Element.prototype, "shadowRoot");
  const tagOf = getter(Element.prototype, "tagName");
  const listen = EventTarget.prototype.addEventListener;
  const covered = new WeakSet();
  const isCovered = WeakSet.prototype.has;
  const keep = WeakSet.prototype.add;
  const presses = new Set(names.presses);
  const isPress = Set.prototype.has;
  const windowIn = {
    IFRAME: getter(HTMLIFrameElement.prototype, "contentWindow"),
    FRAME: getter(HTMLFrameElement.prototype, "contentWindow"),
    OBJECT: getter(HTMLObjectElement.prototype, "contentWindow"),
  };
  // The presses the guard stopped, and those of them in a window the script opened.
  let stopped = 0;
  let outside = 0;
  const here = () => { stopped += 1; };
  const there = () => { stopped += 1; outside += 1; };
  here.count = there.count = () => stopped;
  // A press of a step the policy judged (`safari_act`), in whichever frame its element is.
  here.press = there.press = (element, act) => install(element.ownerDocument.defaultView).pressJudged(element, act);
  // The window of what a getter or `window.open` gave, where it is of this site.
  const viewOf = (found) => {
    try {
      const view = found && (found.window === found ? found : found.defaultView);
      return view && view.document ? view : null;
    } catch (error) {
      if (error.name === "SecurityError") return null;
      throw error;
    }
  };
  const framesIn = (root, all, into) => {
    const found = apply(all, root, ["*"]);
    for (let index = 0; found[index]; index += 1) {
      const read = windowIn[apply(tagOf, found[index], [])];
      if (read) into[into.length] = apply(read, found[index], []);
      const shadow = apply(shadowOf, found[index], []);
      if (shadow) framesIn(shadow, inShadow, into);
    }
    return into;
  };
  // The windows a window numbers, an `embed`'s among them.
  const numbered = (win, into) => {
    for (let index = 0; win[index] !== undefined; index += 1) into[into.length] = win[index];
    return into;
  };
  // The windows of the frames in `win` of this site, those in its shadow roots too, each once.
  const childrenOf = (win) => {
    const found = numbered(win, framesIn(win.document, inDocument, []));
    const views = [];
    next: for (let index = 0; index < found.length; index += 1) {
      const view = viewOf(found[index]);
      if (!view) continue;
      for (let other = 0; other < views.length; other += 1) if (views[other] === view) continue next;
      views[views.length] = view;
    }
    return views;
  };
  // The guard in the one window `win`.
  const one = (win) => {
    if (!apply(own, win, [names.tally])) define(win, names.tally, { value: win.top === window ? here : there });
    const revive = install(win);
    if (!apply(isCovered, covered, [win.document])) {
      cover(win, revive);
      apply(keep, covered, [win.document]);
    }
  };
  // The guard in `win` and in every frame there now.
  const guard = (win) => {
    one(win);
    const children = childrenOf(win);
    for (let index = 0; index < children.length; index += 1) guard(children[index]);
  };
  // A window the script or the page opens is watched as Chrome's guard watches one, for the same time, and covered
  // here at each page it loads.
  const follow = (made, revive) => {
    const view = viewOf(made);
    if (view && view.top !== window) revive.watch(view, () => guard(view));
    return made;
  };
  const cover = (win, revive) => {
    const wrap = (proto, name, apply_) => { proto[name] = new Trap(proto[name], { apply: apply_ }); };
    // A frame a script reads is guarded before it has it; where that fails it has nothing, never a bare window.
    const kinds = ["HTMLIFrameElement", "HTMLFrameElement", "HTMLObjectElement"];
    const reads = ["contentDocument", "contentWindow"];
    for (let kind = 0; kind < kinds.length; kind += 1) {
      for (let index = 0; index < reads.length; index += 1) {
        const proto = win[kinds[kind]].prototype;
        const found = describe(proto, reads[index]);
        if (!found) continue;
        const get = new Trap(found.get, { apply: (read, self, args) => {
          const value = apply(read, self, args);
          try {
            const view = viewOf(value);
            if (view) one(view);
          } catch (error) { return null; }
          return value;
        } });
        define(proto, reads[index], { get: get, set: found.set, enumerable: found.enumerable, configurable: true });
      }
    }
    const loaded = (event) => {
      const frames = numbered(win, []);
      const read = windowIn[event.target.tagName];
      if (read) frames[frames.length] = apply(read, event.target, []);
      for (let index = 0; index < frames.length; index += 1) {
        const view = viewOf(frames[index]);
        if (view) one(view);
      }
    };
    const hearLoads = (doc) => apply(listen, doc, ["load", loaded, true]);
    hearLoads(win.document);
    // document.open() and document.write() erase a document's listeners: this one goes back as they return.
    const writes = ["open", "write", "writeln"];
    for (let index = 0; index < writes.length; index += 1) {
      wrap(win.Document.prototype, writes[index], (call, self, args) => {
        const result = apply(call, self, args);
        // With three arguments document.open is window.open by another name.
        if (index === 0 && args.length >= 3) return follow(result, revive);
        hearLoads(self);
        return result;
      });
    }
    if (typeof win.open === "function") {
      wrap(win, "open", (call, self, args) => follow(apply(call, self, args), revive));
    }
    // A listener the page put on its window before the guard would hear a script's press first: it is judged before
    // it is sent.
    wrap(win.HTMLElement.prototype, "click", (call, self, args) =>
      (revive.stopsPress(self, "click") ? undefined : apply(call, self, args)));
    wrap(win.EventTarget.prototype, "dispatchEvent", (call, self, args) => {
      const event = args[0];
      const type = event && event.type;
      if (type === "submit" && self instanceof win.HTMLFormElement) {
        if (revive.stopsSend(self, event.submitter)) return false;
      } else if (apply(isPress, presses, [type]) && revive.stopsPress(self, type)) return false;
      return apply(call, self, args);
    });
    wrap(win.HTMLFormElement.prototype, "requestSubmit", (call, self, args) =>
      (revive.stopsSend(self, args[0]) ? undefined : apply(call, self, args)));
  };
  // The cookies a script of this site can read, here and in its frames.
  const cookiesIn = (win) => {
    let cookies = [];
    try { cookies = [String(win.document.cookie)]; } catch (error) { if (error.name !== "SecurityError") throw error; }
    const children = childrenOf(win);
    for (let index = 0; index < children.length; index += 1) cookies = cookies.concat(cookiesIn(children[index]));
    return cookies;
  };
  const words = (error) => String((error && error.message) || error);
  const finish = (run, state, value) => {
    let text = "";
    if (state === "value") {
      try {
        text = stringify(value);
        if (text === undefined) text = "null";
      } catch (error) {
        state = "error";
        text = "the value could not be written as JSON, return plain data: " + words(error);
      }
    } else text = words(value);
    Object.assign(run, { state: state, cut: text.length > names.most, text: String(text).slice(0, names.most) });
  };
  const report = (run) => ({
    state: run.state, text: run.text, cut: run.cut, stopped: stopped - run.before,
    opened: outside - run.outsideBefore, cookies: cookiesIn(window),
  });
  let ready = null;
  let latest = null;
  const expect = (call) => { if (ready !== call) throw new Error("this is not the document the guard was put in"); };
  const slot = {
    guard: guard,
    cookies: () => cookiesIn(window),
    ready: (call) => { ready = call; },
    expect: expect,
    run: (call, script) => {
      expect(call);
      ready = null;
      const run = { call: call, state: "running", text: "", cut: false, before: stopped, outsideBefore: outside };
      latest = run;
      try {
        const value = script();
        if (value && typeof value.then === "function") {
          value.then((got) => finish(run, "value", got), (error) => finish(run, "error", error));
        } else finish(run, "value", value);
      } catch (error) { finish(run, "error", error); }
      return stringify(report(run));
    },
    poll: (call) => (latest && latest.call === call ? report(latest) : null),
  };
  define(window, names.slot, { value: slot });
  guard(window);
  return slot;
})
"""

# What the page script's ``guard`` command calls: the guard of this document, put in where it is not yet.
PAGE_GUARD: Final[str] = (
    _AROUND.strip()
    + "("
    + json.dumps(
        {
            "slot": SLOT,
            "tally": PAYMENT_GUARD_BINDING,
            "presses": [event for event in PRESS_EVENTS if event != "submit"],
            "most": SCRIPT_VALUE_CHARS + CUT_MARGIN_CHARS,
        }
    )
    + f", {SAFARI_GUARD_INSTALLER})"
)


def start_source(call: str, script: str) -> str:
    """The source that runs ``script``, an expression or a function, as the run ``call`` of the guard already in the
    document. Its value is the report of the run so far, as JSON."""
    # The script is assigned on lines of its own, then called: a trailing ``;`` or ``// comment`` would break a call
    # it was wrapped in.
    return (
        f'window["{SLOT}"].expect("{call}");\n'
        f'window["{SLOT}"].run("{call}", function () {{\nlet __dotScript;\n__dotScript =\n{script}\n;\n'
        'return typeof __dotScript === "function" ? __dotScript() : __dotScript;\n});'
    )
