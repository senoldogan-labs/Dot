"""The human check in front of a page, found and, where a press can pass it, passed (item 1288).

A captcha used to cost a screenshot to find it, a guess at a pixel to press it and a sleep to see what happened, and a
"Press & Hold" check (Fiverr's, and others') cost all of that and failed anyway: no click holds a button down. This
module finds the check itself, in the page or in any frame of it (hCaptcha, reCAPTCHA, Cloudflare Turnstile, or a
site's own "Verify you are human" button), presses it and reads its state again a few times a second until it clears.
What is left is the part that needs eyes - an image grid or a drag puzzle - and that comes back as the widget's own
picture at twice its size, with the box to act in.

Cloudflare's own frame draws its checkbox inside a closed shadow root, which no script sees, so it is known by the
``<iframe>`` alone and nothing of Dot's runs inside it (item 4071).

The boxes are in CSS pixels of the main frame's viewport, the coordinates ``page.mouse`` and ``browser_act click_at``
take.
"""

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Frame, Page

from dotagent.browser import pointer
from dotagent.browser.challenge import challenge_frame
from dotagent.browser.types import CheckBox, HumanCheckOutcome
from dotagent.core.images import crop_scaled
from dotagent.core.logs import get_logger
from dotagent.core.text import truncate_middle

_log = get_logger("dotagent.browser.human_check")

# How long one probe of one frame may take before the frame is counted as unreadable (a frame that is going away
# while it is read).
_PROBE_TIMEOUT_S: float = 2.0
# How often the state is read again while a check is pressed or held: fast enough to catch a widget that says it is
# done in under a second, slow enough to leave the page's own script the thread it runs on.
_POLL_S: float = 0.12
# The longest a Press & Hold button is held before it is let go whatever it says (Fiverr's asks for about 2 s).
_HOLD_MOST_S: float = 6.0
# A widget that is gone for this long has passed: the frame of a reCAPTCHA that is still checking comes and goes.
_GONE_SETTLED_S: float = 0.45
# How much larger than its CSS size a challenge is drawn for the model to read its tiles.
_CROP_SCALE: float = 2.0
# The largest edge of the crop: a 4K page's challenge does not need more.
_CROP_MOST_PX: int = 1024
# A click on a widget iframe whose inside cannot be read goes where its checkbox sits: the left of the anchor.
_CHECKBOX_INSET_X: float = 30.0
# A Cloudflare frame smaller than this is no widget one can press (Turnstile's is 300 by 65, or 150 by 140).
_WIDGET_LEAST_PX: float = 40.0
# How far a check may sit from where it was read and still be the same check in a hold that is under way.
_MOVED_PX: float = 12.0
# How far apart two reads of a check may be for it to count as standing still, and how many more reads a check that was
# found moving gets to stop before it is given up (a widget with an entrance animation stops within a few).
_STILL_PX: float = 2.0
_SETTLE_READS: int = 6
# How far the box of the element under a pixel may differ from the check's box and still be the check's own element.
_BOX_SLACK_PX: float = 6.0
# What a note names of the element that covers a check: enough to know it, not a page's whole text.
_NAME_CHARS: int = 60
# A frame whose address says it is a widget of someone else's: one that cannot be read makes the page unreadable.
_WIDGET_URL: re.Pattern[str] = re.compile(
    r"hcaptcha\.com|recaptcha|challenges\.cloudflare\.com|turnstile", re.IGNORECASE
)

# What is under a pixel of a frame: the element the check is drawn by (the first of the stack whose box is the check's)
# with nothing above it that is not part of it (a label around a checkbox is). Reads the DOM only.
_UNDER: str = r"""
([x, y, left, top, width, height, slack]) => {
  const name = (el) => (el.tagName || '').toLowerCase() + (el.id ? '#' + el.id : '') + ' ' +
    ((el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 30));
  const stack = document.elementsFromPoint(x, y);
  const near = (r) => Math.abs(r.left - left) <= slack && Math.abs(r.top - top) <= slack &&
    Math.abs(r.width - width) <= slack && Math.abs(r.height - height) <= slack;
  for (let i = 0; i < stack.length; i++) {
    const el = stack[i];
    if (!near(el.getBoundingClientRect())) continue;
    for (let j = 0; j < i; j++) {
      const above = stack[j];
      if (!el.contains(above) && !(above.tagName === 'LABEL' && above.contains(el))) return name(above);
    }
    return '';
  }
  return stack.length ? name(stack[0]) : 'nothing';
}
"""

# What is on top at a pixel of the document an <iframe> sits in: the <iframe> itself, or what covers it. An <iframe>
# in a shadow root is asked from inside each root in turn, the document last: a closed one answers only from inside.
_FRAME_ON_TOP: str = r"""
(frame, [x, y]) => {
  let node = frame;
  for (;;) {
    const root = node.getRootNode();
    const top = root.elementsFromPoint(x, y)[0];
    if (top !== node) return top ? (top.tagName || '').toLowerCase() + (top.id ? '#' + top.id : '') : 'nothing';
    if (!root.host) return '';
    node = root.host;
  }
}
"""

# What an element stands in, when that is a human check: the words of the smallest block around it that ask whether
# somebody is human, or that is named a captcha's; ``""`` for any other element. Asked of a button to hold and of the
# <iframe> one is drawn in, since "Hold to confirm" is as often a bank's own button (item 4080).
_CHECK_AROUND: str = r"""
(el) => {
  const most = 600;
  const asks = new RegExp([
    "\\b(?:you\\s+are|you['\u2019]re|i\\s+am|i['\u2019]m|are\\s+you)\\s+(?:a\\s+)?(?:human|robot|bot)\\b",
    '\\bnot\\s+a\\s+(?:ro)?bot\\b',
    '\\bhuman\\s+(?:verification|check|challenge|test|touch)\\b',
    '\\b(?:human\\s+or\\s+(?:a\\s+)?(?:ro)?bot|(?:ro)?bot\\s+or\\s+(?:a\\s+)?human)\\b',
    'insan\\s+oldu\u011fun',
    'robot\\s+(?:olmad\u0131\u011f|de\u011fil)',
  ].join('|'), 'i');
  for (let at = el; at && at.nodeType === 1 && at !== document.documentElement; at = at.parentElement) {
    if ((at.textContent || '').length > 20000) return '';
    const said = ((at.innerText || '') + '').replace(/\s+/g, ' ').trim();
    if (said.length > most) return '';
    const named = [at.title, at.getAttribute('aria-label')].join(' ').trim();
    const captcha = at !== document.body && /captcha/i.test([at.id, at.getAttribute('class'), named].join(' '));
    if (captcha || asks.test(said) || asks.test(named)) return said || named || 'captcha';
  }
  return '';
}
"""

# The probe that finds the checks of one frame. It reads the DOM only: what is visible, where it is, what it says and
# whether it already passed. Nothing is pressed here.
_PROBE: str = (
    r"""
() => {
  const checkAround = """
    + _CHECK_AROUND.strip()
    + r""";
  const out = [];
  const seen = new Set();
  // The most a page's text may hold to be read as one body, and the most nodes of a page looked at for a check of its
  // own: a page past either is not scanned whole (its first and its last nodes are, where a modal sits).
  const BODY_CAP = 20000;
  const NODE_CAP = 3000;
  const vw = window.innerWidth || 1280;
  const vh = window.innerHeight || 800;
  const rectOf = (el) => {
    const r = el.getBoundingClientRect();
    return [r.left, r.top, r.width, r.height];
  };
  // The words of an element, read from textContent first: a node whose text is longer than ``cap`` is no label of a
  // check, and innerText (which makes the browser lay the page out) is never asked of it (item 1295).
  const words = (el, cap = 600) => {
    if (!el) return '';
    if ((el.textContent || '').length > cap) return '';
    return ((el.innerText || el.textContent || '') + '').replace(/\s+/g, ' ').trim();
  };
  const shown = (el) => {
    if (!el || el.nodeType !== 1) return false;
    try {
      const s = getComputedStyle(el);
      if (s.display === 'none' || s.visibility === 'hidden' || Number(s.opacity) < 0.05) return false;
      const r = el.getBoundingClientRect();
      return r.width >= 4 && r.height >= 4 && r.right > 0 && r.bottom > 0 && r.left < vw + 60 && r.top < vh + 240;
    } catch (e) {
      return false;
    }
  };
  const push = (kind, role, el, text, state, cols, rows, around) => {
    if (!shown(el)) return;
    const box = rectOf(el);
    const key = kind + '|' + role + '|' + Math.round(box[0]) + ',' + Math.round(box[1]) + ',' +
      Math.round(box[2]) + ',' + Math.round(box[3]);
    if (seen.has(key)) return;
    seen.add(key);
    out.push({kind, role, box, text: (text || '').slice(0, 200), state: state || '',
              cols: cols || 0, rows: rows || 0, around: around || ''});
  };
  const kindOf = (url) => {
    if (!url) return '';
    if (/hcaptcha\.com/i.test(url)) return 'hcaptcha';
    if (/recaptcha/i.test(url) || /google\.com\/recaptcha/i.test(url)) return 'recaptcha';
    if (/challenges\.cloudflare\.com|turnstile/i.test(url)) return 'turnstile';
    return '';
  };
  const here = kindOf(location.href);
  const regex = (patterns) => new RegExp(patterns.join('|'), 'i');
  // A hold's own words, and the word a widget says while it is being held ("Holding..."). A bare "hold" is not one:
  // a "Holds" tab or "Hold Shift to select several" is no button to press.
  const HOLD = regex([
    'press\\s*(?:&|and|\\u0026)\\s*hold',
    'hold\\s*(?:to|and)\\s*(?:confirm|verify|continue)',
    '\\bholding\\b',
    'bas[ıi]l[ıi]\\s*tut',
  ]);
  const CHECKBOX = regex([
    "i(?:'|’)?m not a robot",
    'i am not a robot',
    'i am (?:a )?human',
    'verify (?:that )?you are (?:a )?human',
    'confirm you are (?:a )?human',
    'are you a human',
    'human verification',
  ]);
  const WAIT = regex([
    'checking (?:your browser|the site connection|if the site connection is secure)',
    'just a moment',
    'verifying you are human',
    'needs to review the security',
    'bir dakika lütfen',
  ]);
  const PROMPT = regex([
    'select all (?:the )?(?:images|squares)',
    'click (?:each|on) (?:the )?(?:images|squares|tiles)',
    'please click',
    'click the images',
    'drag (?:the|this) (?:shape|piece|object)',
    'use the arrows',
    'verify there are no',
  ]);
  const VERIFY = regex(['^verify$', '^next$', '^submit$', '^skip$', '^done$', '^continue$', '^confirm$',
                        '^i am human$', "^i'm human$", '^doğrula$']);
  const DONE = regex(['\\bsuccess\\b', '\\bverified\\b', '\\bpassed\\b', '\\bdoğrulandı\\b', '\\bbaşarılı\\b']);
  // "unsuccessful", "not verified" and "doğrulama başarısız" say the opposite of DONE with a word DONE matches.
  const NOT_DONE = regex(['unsuccessful', 'not verified', 'unverified', 'not passed', 'failed', 'başarısız',
                          'doğrulanmadı']);
  const clickable = (el) => el.closest('button, [role=button], a, label, input[type=checkbox]');
  const WIDGET_PROMPT = ['.rc-imageselect-desc-no-canonical', '.rc-imageselect-desc', '.challenge-example',
    '[id*=challenge-example]', '[class*=challenge-example]', '[class*=prompt-text]',
    '[class*=challenge-prompt]'].join(',');
  const PRESSABLE = ['button', '[role=button]', 'input[type=checkbox]'].join(',');
  const CANDIDATES = ['button', '[role=button]', 'label', 'input[type=checkbox]', 'span', 'div', 'p', 'h1',
                      'h2', 'h3', 'strong', 'b'].join(',');

  // A widget iframe: the check lives inside it, in another document.
  for (const el of document.querySelectorAll('iframe')) {
    const src = el.src || el.getAttribute('src') || '';
    const title = el.title || el.getAttribute('aria-label') || '';
    let kind = kindOf(src) || kindOf(title);
    if (!kind && /captcha|human check|verify you are human|are you a robot/i.test(title)) kind = 'human_check';
    if (!kind) continue;
    push(kind, 'widget', el, title || src.slice(0, 120), '', 0, 0);
  }

  // A page that sets the token the site sends is past its check, whatever the widget still shows.
  const tokens = ['textarea[name="g-recaptcha-response"]', 'textarea[name="h-captcha-response"]',
                  'input[name="cf-turnstile-response"]', 'input[name="h-captcha-response"]'];
  for (const selector of tokens) {
    const field = document.querySelector(selector);
    if (field && typeof field.value === 'string' && field.value.length >= 20) {
      out.push({kind: 'token', role: 'token', box: [0, 0, 1, 1], text: selector, state: 'set', cols: 0, rows: 0});
      break;
    }
  }

  // Inside a widget's own document: its checkbox, its challenge, the button that sends one, and its answer. A small
  // embedded document that holds a checkbox of its own or talks of a robot is a widget too, whatever its address.
  const embedded = window.top !== window;
  const bodyShort = !!document.body && (document.body.textContent || '').length <= BODY_CAP;
  const said = bodyShort ? words(document.body, BODY_CAP) : '';
  const anchor = document.querySelector('#recaptcha-anchor, #checkbox, [role=checkbox]');
  const promptEl = document.querySelector(WIDGET_PROMPT);
  const widget = here || (embedded && (!!anchor || (bodyShort && said.length < 600 &&
    (CHECKBOX.test(said) || !!promptEl))));
  const kind = here || 'human_check';
  if (widget) {
    const box = anchor || document.querySelector('input[type=checkbox]');
    if (box) {
      const checked = box.getAttribute('aria-checked') === 'true' || box.checked === true ||
        box.classList.contains('checked') || !!document.querySelector('.recaptcha-checkbox-checked');
      push(kind, 'checkbox', box, words(box).slice(0, 80), checked ? 'checked' : '', 0, 0);
    }
    if (said && said.length < 400 && DONE.test(said) && !NOT_DONE.test(said)) {
      out.push({kind, role: 'widget', box: [0, 0, vw, vh], text: said.slice(0, 120), state: 'set',
                cols: 0, rows: 0});
    }
    const grid = document.querySelector(['table[class*=rc-imageselect-table]', '.rc-imageselect-table',
      '[class*=image-wrapper]', '[class*=challenge-container]', '[class*=challenge-grid]', '[class*=task-grid]',
      '[class*=grid-container]'].join(','));
    const prompt = promptEl ? words(promptEl).slice(0, 200) : '';
    if (grid || (prompt && PROMPT.test(prompt))) {
      let cols = 0, rows = 0;
      const name = grid ? (grid.className || '') + '' : '';
      const size = name.match(/(?:^|\D)(\d)(\d)(?:\D|$)/);
      if (size) { cols = Number(size[1]); rows = Number(size[2]); }
      push(kind, 'challenge', grid || promptEl, prompt || words(grid).slice(0, 120), '', cols, rows);
    }
    for (const el of document.querySelectorAll(['button', '[role=button]', '.button', '.btn',
                                                'input[type=submit]'].join(','))) {
      if (VERIFY.test(words(el))) push(kind, 'verify', el, words(el), '', 0, 0);
    }
  }

  // A check drawn by the site itself: a word on something that can be pressed. A paragraph about a captcha beside a
  // link is no check, so only a pressable target counts.
  if (!widget) {
    const all = Array.from(document.querySelectorAll(CANDIDATES));
    const head = Math.floor(NODE_CAP / 3);
    const nodes = all.length > NODE_CAP ? all.slice(0, head).concat(all.slice(all.length - (NODE_CAP - head))) : all;
    for (const el of nodes) {
      const text = words(el);
      if (!text || text.length > 120) continue;
      let role = '';
      if (HOLD.test(text)) role = 'hold';
      else if (CHECKBOX.test(text)) role = 'checkbox';
      else if (WAIT.test(text) && bodyShort && said.length < 600) role = 'wait';
      if (!role) continue;
      // The control pressed is the one the words are in or the one they are drawn on. A hold is often a bar beside its
      // own words, so a pressable drawn beside them is taken only when it says nothing of its own or says the same
      // words: a "Pay 49 \u20ac" button beside the line is never pressed (item 1252).
      const beside = role === 'hold' && el.parentElement ? el.parentElement.querySelector(PRESSABLE) : null;
      const quiet = beside !== null && (!words(beside) || HOLD.test(words(beside)) || CHECKBOX.test(words(beside)));
      const target = role === 'wait' ? el : clickable(el) || (quiet ? beside : null);
      if (!target) continue;
      push('human_check', role, target, text, '', 0, 0, role === 'hold' ? checkAround(target) : '');
    }
  }
  return {vw, vh, findings: out};
}
"""
)

# Put to before any press: the pixel it would land on is judged by it (item 1252), and what the check says: its own
# words, and for a button to hold those around it.
PressGuard = Callable[[float, float, str, str], Awaitable[None]]

_HOLD_WORDS: re.Pattern[str] = re.compile(r"press\s*(?:&|and)\s*hold|hold", re.IGNORECASE)


@dataclass(frozen=True)
class Check:
    """One part of a human check as the page draws it now."""

    kind: str
    role: str
    box: CheckBox
    text: str = ""
    state: str = ""
    cols: int = 0
    rows: int = 0
    # Of a button to hold: the words around it that make it a human check; empty for one that is none.
    around: str = ""
    # The frame whose probe found it and where that frame's viewport sits in the main frame's: what a press is checked
    # against (item 1295). Not part of what a check is, so they do not take part in comparing two.
    frame: Frame | None = field(default=None, compare=False, repr=False)
    offset: tuple[float, float] = field(default=(0.0, 0.0), compare=False, repr=False)
    # A widget known by its frame alone, ``frame``, whose inside is closed to scripts (item 4071).
    sealed: bool = field(default=False, compare=False)

    @property
    def passed(self) -> bool:
        return self.state in ("checked", "set")


def _as_float(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return 0.0
    return float(value)


def _box_of(value: object) -> CheckBox | None:
    if not isinstance(value, list | tuple) or len(value) < 4:
        return None
    left, top, width, height = (_as_float(part) for part in value[:4])
    if width < 1 or height < 1:
        return None
    return CheckBox(x=left, y=top, width=width, height=height)


def _finding(item: object, offset_x: float, offset_y: float, frame: Frame | None = None) -> Check | None:
    if not isinstance(item, dict):
        return None
    box = _box_of(item.get("box"))
    role = item.get("role")
    if box is None or not isinstance(role, str):
        return None
    text = item.get("text")
    state = item.get("state")
    kind = item.get("kind")
    around = item.get("around")
    return Check(
        kind=kind if isinstance(kind, str) else "",
        role=role,
        box=CheckBox(x=box.x + offset_x, y=box.y + offset_y, width=box.width, height=box.height),
        text=text if isinstance(text, str) else "",
        state=state if isinstance(state, str) else "",
        cols=int(_as_float(item.get("cols"))),
        rows=int(_as_float(item.get("rows"))),
        around=around if isinstance(around, str) else "",
        frame=frame,
        offset=(offset_x, offset_y),
    )


async def _offset_of(frame: Frame) -> tuple[float, float] | None:
    """Where a frame's own viewport sits in the main frame's, from the box of its ``<iframe>`` element; ``None`` for a
    frame that is not drawn. A frame that is going away raises, and the caller counts that as unreadable."""
    if frame.parent_frame is None:
        return (0.0, 0.0)
    element = await frame.frame_element()
    box = await element.bounding_box()
    if box is None:
        return None
    return (box["x"], box["y"])


@dataclass(frozen=True)
class Reading:
    """One read of the page: its viewport, the checks in it, and whether a frame that matters could not be read.

    ``unreadable`` is set when the main frame, a frame that held a check a moment ago or a frame whose address is a
    captcha widget's did not answer in time or went away while it was read. What such a read lacks is not a check that
    passed: an empty ``checks`` with ``unreadable`` set says nothing (item 1295). ``plain_holds`` are the buttons to
    hold with nothing of a human check around them: a bank's "Hold to confirm" is one, and is never pressed here."""

    viewport: dict[str, float]
    checks: tuple[Check, ...]
    unreadable: bool = False
    plain_holds: tuple[Check, ...] = ()


async def _sealed_check(frame: Frame) -> Check | None:
    """The check of a Cloudflare frame, known by its ``<iframe>`` alone; ``None`` for one that is not drawn. A frame
    that is going away raises, and the caller counts that as unreadable."""
    element = await frame.frame_element()
    if not await element.is_visible():
        return None
    box = await element.bounding_box()
    if box is None or min(box["width"], box["height"]) < _WIDGET_LEAST_PX:
        return None
    return Check(
        kind="turnstile",
        role="checkbox",
        box=CheckBox(x=box["x"], y=box["y"], width=box["width"], height=box["height"]),
        frame=frame,
        offset=(box["x"], box["y"]),
        sealed=True,
    )


async def _with_sealed(frame: Frame, readings: list[Check], held: set[Frame]) -> list[Check]:
    """``readings`` with the check of the Cloudflare ``frame`` in place of what the page's own read holds of that
    frame as a widget, and the frame added to ``held``; unchanged for a frame that is not drawn, or on a page that
    already holds the token and so is past the widget, whatever it still draws."""
    sealed: Check | None = await asyncio.wait_for(_sealed_check(frame), _PROBE_TIMEOUT_S)
    if sealed is None or _passed(tuple(readings)):
        return readings
    held.add(frame)
    return [*(one for one in readings if not (one.role == "widget" and _near(one.box, sealed.box))), sealed]


async def _of_a_check(hold: Check) -> Check:
    """``hold`` with the words around the ``<iframe>`` it is drawn in, or one around that, where its own document says
    nothing of a human check: a widget's button stands in a frame, and the site's question beside the frame."""
    frame: Frame | None = hold.frame
    while hold.around == "" and frame is not None and frame.parent_frame is not None:
        element = await frame.frame_element()
        around: object = await asyncio.wait_for(element.evaluate(_CHECK_AROUND), _PROBE_TIMEOUT_S)
        hold = replace(hold, around=around if isinstance(around, str) else "")
        frame = frame.parent_frame
    return hold


def _matters(frame: Frame, page: Page, watched: set[Frame]) -> bool:
    return frame is page.main_frame or frame in watched or _WIDGET_URL.search(frame.url) is not None


async def _found(raw: object, offset: tuple[float, float], frame: Frame) -> list[Check]:
    """What the probe of ``frame`` found, placed in the page; a button to hold with what stands around it."""
    findings: object = raw.get("findings") if isinstance(raw, dict) else None
    checks: list[Check] = []
    for item in findings if isinstance(findings, list) else []:
        check: Check | None = _finding(item, *offset, frame=frame)
        if check is not None:
            checks.append(await _of_a_check(check) if check.role == "hold" else check)
    return checks


async def find_checks(page: Page, watched: set[Frame] | None = None) -> Reading:
    """The checks in front of the page now, and the page's viewport in CSS pixels.

    ``watched`` holds the frames that showed a check earlier in the same call: it is added to here, and a frame in it
    that cannot be read makes the reading ``unreadable`` as the main frame does."""
    held: set[Frame] = watched if watched is not None else set()
    readings: list[Check] = []
    plain_holds: list[Check] = []
    viewport: dict[str, float] = {"width": 1280.0, "height": 800.0}
    unreadable: bool = False
    for frame in page.frames:
        try:
            if frame.parent_frame is not None and challenge_frame(frame.url):
                readings = await _with_sealed(frame, readings, held)
                continue
            raw: object = await asyncio.wait_for(frame.evaluate(_PROBE), _PROBE_TIMEOUT_S)
            offset: tuple[float, float] | None = await _offset_of(frame)
            found: list[Check] = [] if offset is None else await _found(raw, offset, frame)
        except (PlaywrightError, TimeoutError) as error:
            if _matters(frame, page, held):
                unreadable = True
                _log.info(
                    "human_check_frame_unreadable",
                    frame=truncate_middle(frame.url, _NAME_CHARS * 2),
                    error=truncate_middle(str(error), _NAME_CHARS * 2),
                )
            continue
        if not isinstance(raw, dict):
            unreadable = unreadable or _matters(frame, page, held)
            continue
        if offset is None:
            continue
        if frame is page.main_frame:
            viewport = {"width": _as_float(raw.get("vw")) or 1280.0, "height": _as_float(raw.get("vh")) or 800.0}
        for check in found:
            if check.role == "hold" and check.around == "":
                plain_holds.append(check)
            else:
                readings.append(check)
                held.add(frame)
    return Reading(viewport, tuple(readings), unreadable, tuple(plain_holds))


def _settled(reading: Reading) -> bool:
    """Whether the read shows nothing of a check left, and was whole: an unreadable page is not a cleared one."""
    return _cleared(reading.checks) and not reading.unreadable


# The checks a widget of someone else draws: on a page that has one, the page's own words wait their turn.
_WIDGET_KINDS: tuple[str, ...] = ("hcaptcha", "recaptcha", "turnstile")


def _front(checks: tuple[Check, ...]) -> Check | None:
    """What stands in front of the page: a challenge that opened, a button to hold, a checkbox to press, a page that
    is still checking, or a check that already passed. A widget someone else draws comes before a page's own words: a
    "Press & Hold" somewhere on a page is no reason to hold it while the real check waits."""
    for kinded in (True, False):
        for role in ("challenge", "hold", "checkbox", "wait"):
            for check in checks:
                if check.role != role or (role == "checkbox" and check.passed):
                    continue
                if (check.kind in _WIDGET_KINDS) is kinded:
                    return check
    for check in checks:
        if check.passed:
            return check
    for check in checks:
        if check.role == "widget":
            return check
    return None


def _passed(checks: tuple[Check, ...]) -> bool:
    return any(check.passed for check in checks)


def _cleared(checks: tuple[Check, ...]) -> bool:
    """Whether nothing of the check is left on the page."""
    return not any(
        check.role in ("challenge", "hold", "wait", "widget") or (check.role == "checkbox" and not check.passed)
        for check in checks
    )


def _pressable(check: Check | None) -> bool:
    return check is not None and check.role in ("challenge", "hold", "checkbox") and not check.passed


async def _poll(page: Page, until: float, watched: set[Frame], *, to_press: bool = False) -> Reading:
    """Read the page again every ``_POLL_S`` until it says the check passed or ended, or ``until`` comes. A read that
    could not see a frame that matters is read again, never taken for an end. With ``to_press`` it also ends as soon as
    there is something to press: a page that was checking itself then asks for a click."""
    reading: Reading = await find_checks(page, watched)
    while True:
        if _passed(reading.checks) or (to_press and _pressable(_front(reading.checks))):
            return reading
        if _settled(reading):
            # A widget that is gone for a blink is a frame being rebuilt, not a check that passed.
            await asyncio.sleep(min(_GONE_SETTLED_S, max(0.0, until - time.monotonic())))
            reading = await find_checks(page, watched)
            if _passed(reading.checks) or _settled(reading):
                return reading
            continue
        left: float = until - time.monotonic()
        if left <= 0:
            return reading
        await asyncio.sleep(min(_POLL_S, left))
        reading = await find_checks(page, watched)


async def _crop(page: Page, box: CheckBox, viewport: dict[str, float]) -> tuple[bytes, CheckBox] | None:
    """The check's own picture, twice its size, and the box it came from."""
    width: float = viewport.get("width") or 1280.0
    height: float = viewport.get("height") or 800.0
    inside: CheckBox | None = box.clipped(width, height)
    if inside is None:
        return None
    try:
        data: bytes = await page.screenshot(type="jpeg", quality=80)
    except PlaywrightError:
        return None
    scale: float = min(_CROP_SCALE, _CROP_MOST_PX / max(inside.width, inside.height, 1.0))
    return (
        crop_scaled(data, int(width), int(height), (inside.x, inside.y, inside.width, inside.height), scale, 80),
        inside,
    )


def _still(one: CheckBox, other: CheckBox) -> bool:
    return abs(one.x - other.x) <= _STILL_PX and abs(one.y - other.y) <= _STILL_PX


def _near(one: CheckBox, other: CheckBox) -> bool:
    return abs(one.x - other.x) < _MOVED_PX and abs(one.y - other.y) < _MOVED_PX


@dataclass(frozen=True)
class _Press:
    """A check as it stands just before it is pressed, and the pixel it is pressed at."""

    check: Check
    point: tuple[float, float]


def _press_point(check: Check) -> tuple[float, float]:
    """Where a check is pressed: the middle of a checkbox or a button, the checkbox's place at the left of a widget
    whose inside could not be read."""
    if check.role == "widget" or check.sealed:
        return (check.box.x + min(_CHECKBOX_INSET_X, check.box.width / 2), check.box.y + check.box.height / 2)
    return check.box.center


def _counterpart(checks: tuple[Check, ...], front: Check) -> Check | None:
    """The check now that is the one read before: of its kind and role, the nearest to where it was."""
    same = [one for one in checks if one.kind == front.kind and one.role == front.role]
    if not same:
        return None
    cx, cy = front.box.center
    return min(same, key=lambda one: (one.box.center[0] - cx) ** 2 + (one.box.center[1] - cy) ** 2)


async def _covered_by(check: Check, point: tuple[float, float]) -> str:
    """What stands over ``point`` instead of the check, named; ``""`` when the pixel is the check's own.

    The frame the check lives in is asked what is on top there (``document.elementsFromPoint``), and so is every
    document its ``<iframe>`` sits in up to the page's, where the ``<iframe>`` itself must be on top: a page that draws
    something over a widget it cannot read inside is seen from outside. What cannot be read is not the check's."""
    frame: Frame | None = check.frame
    if frame is None:
        return "an unknown element"
    x, y = point
    try:
        # A sealed widget is asked of only from outside: nothing of Dot's runs in its frame.
        if not check.sealed:
            left, top = check.box.x - check.offset[0], check.box.y - check.offset[1]
            local: list[float] = [x - check.offset[0], y - check.offset[1]]
            covering: object = await asyncio.wait_for(
                frame.evaluate(_UNDER, [*local, left, top, check.box.width, check.box.height, _BOX_SLACK_PX]),
                _PROBE_TIMEOUT_S,
            )
            if covering != "":
                return str(covering)[:_NAME_CHARS] or "an unknown element"
        while frame.parent_frame is not None:
            parent: Frame = frame.parent_frame
            parent_offset: tuple[float, float] | None = await _offset_of(parent)
            if parent_offset is None:
                return "a frame that is not drawn"
            element = await frame.frame_element()
            over: object = await asyncio.wait_for(
                element.evaluate(_FRAME_ON_TOP, [x - parent_offset[0], y - parent_offset[1]]), _PROBE_TIMEOUT_S
            )
            if over != "":
                return str(over)[:_NAME_CHARS] or "an unknown element"
            frame = parent
    except (PlaywrightError, TimeoutError) as error:
        _log.info("human_check_pixel_unreadable", error=truncate_middle(str(error), _NAME_CHARS * 2))
        return "something that could not be read"
    return ""


async def _confirm_press(page: Page, front: Check, watched: set[Frame]) -> tuple[_Press | None, Reading, str]:
    """Read the page again just before a press (item 1295): the check must be where it was read, or settled in a new
    place, and be the element under the pixel. Returns what to press, or ``None`` with the reading and why not.

    A widget that is still sliding in is read again until it stands still (``_SETTLE_READS`` reads at most) and is
    pressed where it stops, not where it was first read; a page whose check stands still costs this one read."""
    reading: Reading = await find_checks(page, watched)
    if _passed(reading.checks):
        return (None, reading, "it passed before it was pressed")
    now: Check | None = _counterpart(reading.checks, front)
    reads: int = 0
    while now is not None and not _still(now.box, front.box):
        # It is not where it was read: wait for it to stop, and press it where it stops.
        reads += 1
        if reads > _SETTLE_READS:
            return (None, reading, "it kept moving, so nothing was pressed")
        await asyncio.sleep(_POLL_S)
        reading = await find_checks(page, watched)
        if _passed(reading.checks):
            return (None, reading, "it passed before it was pressed")
        before: Check = now
        now = _counterpart(reading.checks, front)
        if now is not None and _still(now.box, before.box):
            break
    if now is None:
        return (None, reading, "it was gone before it was pressed")
    point: tuple[float, float] = _press_point(now)
    covering: str = await _covered_by(now, point)
    if covering:
        return (None, reading, f"{covering!r} is over it, so nothing was pressed")
    return (_Press(now, point), reading, "")


def _holds(reading: Reading) -> tuple[Check, ...]:
    """Every button to hold: one whose question the page took away while it is held is still the one that is held."""
    return (*(one for one in reading.checks if one.role == "hold"), *reading.plain_holds)


async def _hold(page: Page, press: _Press, timeout_s: float, watched: set[Frame]) -> tuple[float, str, Reading]:
    """Press the button the pointer was brought to, hold it until the page says it took it, and let go. Returns how
    long it was held, what told the hold to end, and the reading after it."""
    check: Check = press.check
    x, y = press.point
    limit: float = min(timeout_s, _HOLD_MOST_S)
    started: float = time.monotonic()
    note: str = "it was held as long as it may be"
    jiggled: bool = False
    await page.mouse.down()
    try:
        while time.monotonic() - started < limit:
            await asyncio.sleep(_POLL_S)
            if not jiggled and time.monotonic() - started > 0.35:
                # A widget that watches the pointer for a move while it is down sees one (a still mouse is no mouse).
                await pointer.move(page, x + 1, y + 1)
                jiggled = True
            reading: Reading = await find_checks(page, watched)
            now = next((one for one in _holds(reading) if _near(one.box, check.box)), None)
            if now is None:
                if reading.unreadable:
                    # The page did not answer: the button is not known to be gone, so the hold goes on.
                    continue
                note = "the button went away"
                break
            if now.passed or not _HOLD_WORDS.search(now.text):
                note = "the button stopped asking to be held"
                break
    finally:
        held: float = time.monotonic() - started
        await page.mouse.up()
    return (held, note, await _poll(page, time.monotonic() + timeout_s, watched))


def _with_crop(outcome: HumanCheckOutcome, crop: tuple[bytes, CheckBox] | None) -> HumanCheckOutcome:
    return outcome if crop is None else outcome.model_copy(update={"crop": crop[0], "crop_box": crop[1]})


def _verify_box(checks: tuple[Check, ...]) -> CheckBox | None:
    return next((one.box for one in checks if one.role == "verify"), None)


def _challenge(front: Check, checks: tuple[Check, ...], started: float, did: tuple[str, ...] = ()) -> HumanCheckOutcome:
    return HumanCheckOutcome(
        result="challenge",
        kind=front.kind,
        role="challenge",
        box=front.box,
        text=front.text,
        seconds=time.monotonic() - started,
        did=did,
        cols=front.cols,
        rows=front.rows,
        verify=_verify_box(checks),
    )


_UNREADABLE_NOTE: str = "could not read the page, look at it"


def _unreadable(front: Check | None, started: float, did: tuple[str, ...], note: str = "") -> HumanCheckOutcome:
    """A page that did not answer is not a page that passed: the run is told to look at it (item 1295)."""
    return HumanCheckOutcome(
        result="unfinished",
        kind=front.kind if front is not None else "",
        role=front.role if front is not None else "",
        box=front.box if front is not None else None,
        text=front.text if front is not None else "",
        seconds=time.monotonic() - started,
        did=did,
        note=f"{note}; then the page could not be read, look at it" if note else _UNREADABLE_NOTE,
        unreadable=True,
    )


async def _read_after(
    page: Page,
    check: Check,
    reading: Reading,
    started: float,
    did: tuple[str, ...],
    passed_note: str,
    unfinished_note: str,
) -> HumanCheckOutcome:
    """What a read after a press (or after a press that was not made because the page had changed) comes to: a
    challenge that opened, a check that passed or cleared on a read that saw the whole page, a page that could not be
    read, or a check that is still there."""
    after: Check | None = _front(reading.checks)
    if after is not None and after.role == "challenge":
        return _with_crop(
            _challenge(after, reading.checks, started, did=did), await _crop(page, after.box, reading.viewport)
        )
    if (after is not None and after.passed) or _settled(reading):
        return HumanCheckOutcome(
            result="passed",
            kind=check.kind,
            role=check.role,
            box=check.box,
            text=check.text,
            seconds=time.monotonic() - started,
            did=did,
            note=passed_note,
        )
    if reading.unreadable:
        return _unreadable(after or check, started, did, "" if did else unfinished_note)
    shown: Check = after or check
    outcome = HumanCheckOutcome(
        result="unfinished",
        kind=shown.kind,
        role=shown.role,
        box=shown.box,
        text=shown.text,
        seconds=time.monotonic() - started,
        did=did,
        note=unfinished_note,
    )
    return _with_crop(outcome, await _crop(page, shown.box, reading.viewport))


def _no_check_outcome(reading: Reading, started: float) -> HumanCheckOutcome:
    """Outcome when the first reading shows no check: unreadable if a frame failed, otherwise none."""
    if reading.unreadable:
        return _unreadable(None, started, ())
    return HumanCheckOutcome(result="none", kind="", role="", box=None, text="", seconds=time.monotonic() - started)


def _already_passed(front: Check, started: float) -> HumanCheckOutcome:
    """Outcome when the check in front of the page already reports that it passed."""
    return HumanCheckOutcome(
        result="passed",
        kind=front.kind,
        role=front.role,
        box=front.box,
        text=front.text,
        seconds=time.monotonic() - started,
        note="the page already says it passed",
    )


def _wait_outcome(front: Check, waited: bool, started: float) -> HumanCheckOutcome:
    """Outcome after waiting for a page's own checking screen to clear."""
    return HumanCheckOutcome(
        result="passed" if waited else "unfinished",
        kind=front.kind,
        role="wait",
        box=front.box,
        text=front.text,
        seconds=time.monotonic() - started,
        did=("waited for the page's own check to clear",),
        note="the page went on" if waited else "the page is still checking",
    )


def _hold_outcome(check: Check, held: float, note: str, reading: Reading, started: float) -> HumanCheckOutcome:
    """Outcome after a Press & Hold button was held and the page was polled."""
    did: tuple[str, ...] = (f"held it {held:.1f} s at {check.box.words()}",)
    stands: bool = any(_near(one.box, check.box) for one in _holds(reading))
    if _passed(reading.checks) or (_settled(reading) and not stands):
        return HumanCheckOutcome(
            result="passed",
            kind=check.kind,
            role="hold",
            box=check.box,
            text=check.text,
            seconds=time.monotonic() - started,
            did=did,
            note=note,
        )
    if reading.unreadable:
        return _unreadable(check, started, did, note)
    return HumanCheckOutcome(
        result="unfinished",
        kind=check.kind,
        role="hold",
        box=check.box,
        text=check.text,
        seconds=time.monotonic() - started,
        did=did,
        note=f"{note} and the check is still there",
    )


async def _click_check(
    page: Page, press: _Press, timeout_s: float, watched: set[Frame], started: float
) -> HumanCheckOutcome:
    """Click a checkbox or widget check the pointer was brought to, and poll it."""
    point: tuple[float, float] = press.point
    await pointer.click(page, point[0], point[1])
    pressed: str = f"pressed the check at {point[0]:.0f},{point[1]:.0f}"
    return await _read_after(
        page,
        press.check,
        await _poll(page, time.monotonic() + timeout_s, watched),
        started,
        (pressed,),
        "it cleared",
        "it did not clear",
    )


async def _press_check(
    page: Page,
    front: Check,
    timeout_s: float,
    guard: PressGuard | None,
    watched: set[Frame],
    started: float,
) -> HumanCheckOutcome:
    """Confirm a pressable check's position, weigh the press, bring the pointer there, see that the pixel is still the
    check's own, then hold or click it and read the result."""
    press, latest, why = await _confirm_press(page, front, watched)
    if press is not None:
        if guard is not None:
            await guard(*press.point, press.check.text, press.check.around)
        await pointer.approach(page, *press.point)
        # What the pointer passed on its way may have opened over the check: a menu that opens on hover.
        covering: str = await _covered_by(press.check, press.point)
        if covering:
            press, latest = None, await find_checks(page, watched)
            why = f"{covering!r} came over it, so nothing was pressed"
    if press is None:
        return await _read_after(page, front, latest, started, (), why, why)
    if front.role == "hold":
        held, note, held_after = await _hold(page, press, timeout_s, watched)
        return _hold_outcome(press.check, held, note, held_after, started)
    return await _click_check(page, press, timeout_s, watched, started)


# Whether a page is a Cloudflare challenge still, asked of the session that loaded it (item 4071).
Challenged = Callable[[], Awaitable[bool]]


def _nothing_shown(started: float) -> HumanCheckOutcome:
    return HumanCheckOutcome(
        result="unfinished",
        kind="turnstile",
        role="wait",
        box=None,
        text="",
        seconds=time.monotonic() - started,
        note="the page is a Cloudflare challenge and shows nothing to press",
    )


def went_on(seconds: float) -> HumanCheckOutcome:
    """Outcome of a challenge page that went on by itself, with nothing to press."""
    return HumanCheckOutcome(
        result="passed",
        kind="turnstile",
        role="wait",
        box=None,
        text="",
        seconds=seconds,
        did=("waited for the page's own check to clear",),
        note="the page went on",
    )


async def _await_widget(
    page: Page, timeout_s: float, watched: set[Frame], started: float, challenged: Challenged
) -> Reading | None:
    """Read a challenge page that shows no check yet until one shows or ``timeout_s`` passes: Cloudflare draws its
    widget some seconds after the page. ``None`` once the page is no challenge any more."""
    reading: Reading = await find_checks(page, watched)
    while _front(reading.checks) is None and time.monotonic() - started < timeout_s:
        if not await challenged():
            return None
        await asyncio.sleep(_POLL_S)
        reading = await find_checks(page, watched)
    return reading


async def pass_human_check(
    page: Page, timeout_s: float, guard: PressGuard | None = None, challenged: Challenged | None = None
) -> HumanCheckOutcome:
    """Find the human check in front of the page and pass the part of it a press can pass.

    Every press is put to ``guard`` first, with the pixel it would land on: the tool that calls this weighs that
    pixel by the elements a snapshot shows under it, as ``click_at`` is weighed (item 1252). Just before it, the page is
    read again and the pixel is checked to be the check's own element (item 1295).

    A page that could not be read is never a page that passed: after a press it is ``unfinished`` and the run is told
    to look at it. On a page ``challenged`` says is a Cloudflare challenge, a read with no check is waited past and is
    never "no check" (item 4071)."""
    started: float = time.monotonic()
    watched: set[Frame] = set()
    reading: Reading = await find_checks(page, watched)
    front: Check | None = _front(reading.checks)
    if front is None and challenged is not None and await challenged():
        later: Reading | None = await _await_widget(page, timeout_s, watched, started, challenged)
        if later is None:
            return went_on(time.monotonic() - started)
        reading, front = later, _front(later.checks)
        if front is None and not reading.unreadable:
            return _nothing_shown(started)
    if front is None:
        return _no_check_outcome(reading, started)
    if front.passed:
        return _already_passed(front, started)
    if front.role == "challenge":
        return _with_crop(_challenge(front, reading.checks, started), await _crop(page, front.box, reading.viewport))
    if front.role == "wait":
        # The page checks itself: waited for until it goes on, or asks for a press after all.
        reading = await _poll(page, time.monotonic() + timeout_s, watched, to_press=True)
        asked: Check | None = _front(reading.checks)
        if asked is None or not _pressable(asked):
            return _wait_outcome(front, _passed(reading.checks) or _settled(reading), started)
        front = asked
        if front.role == "challenge":
            return _with_crop(
                _challenge(front, reading.checks, started), await _crop(page, front.box, reading.viewport)
            )
    # A button to hold, a checkbox, or a widget whose inside could not be read: the page is read once more, and the
    # press goes to where the check stands now if it is the element under that pixel.
    return await _press_check(page, front, timeout_s, guard, watched, started)
