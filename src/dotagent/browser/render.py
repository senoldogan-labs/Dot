"""Render browser results for the model: trusted header line first, then one fenced block holding all page data.

Titles, URLs, element names, dialog messages and file names come from the page, so they only ever appear inside the
``<web_content>`` fence; the header carries counts and indices produced by Dot itself.
"""

import re
from collections import Counter
from collections.abc import Sequence

from dotagent.browser.snapshot import fed_lines, fence_untrusted, fit_to_budget
from dotagent.browser.types import (
    ActOutcome,
    FindResult,
    PageView,
    ScriptRun,
    Step,
    StepReport,
    TabSummary,
    TextView,
    TextWait,
)
from dotagent.core.outcomes import StepTally, render_outcomes, render_step, tally_of
from dotagent.core.text import short_address, text_window, truncate_middle

_TITLE_CHARS: int = 120
# The longest address at the head of a result and in the list of tabs, its long values left out before (item 4455).
_HEAD_URL_CHARS: int = 1000
_TAB_URL_CHARS: int = 300
_NOTE_CHARS: int = 300
_DETAIL_CHARS: int = 300
_KEY_CHARS: int = 40
_OPTION_CHARS: int = 60
_MAX_NOTES: int = 12
_OVERLAY_CHARS: int = 2000
_PROSE_PREVIEW_CHARS: int = 120
_PROSE: re.Pattern[str] = re.compile(r"( *- paragraph \[ref=(?:f\d+)?e\d+\]: )(.+)")
_FIELD_LABEL: re.Pattern[str] = re.compile(
    r'(?P<indent> *)- (?:textbox|searchbox|spinbutton|combobox|checkbox|radio) "(?P<label>[^"\\]+)" \[ref='
)
_TEXT_LABEL: re.Pattern[str] = re.compile(r"(?P<indent> *)- text: (?P<label>.+)")


def _label_echo(line: str, following: str) -> bool:
    """Playwright often repeats an HTML label as a ref-less text node immediately before its named control."""
    label: re.Match[str] | None = _TEXT_LABEL.fullmatch(line)
    field: re.Match[str] | None = _FIELD_LABEL.match(following)
    return (
        label is not None
        and field is not None
        and label["indent"] == field["indent"]
        and label["label"] in (field["label"], f'"{field["label"]}"')
    )


def _without_label_echoes(lines: Sequence[str]) -> list[str]:
    """Only full views carry adjacency information. Consecutive delta lines can come from anywhere."""
    return [
        line for index, line in enumerate(lines) if index + 1 == len(lines) or not _label_echo(line, lines[index + 1])
    ]


def _preview_prose(lines: Sequence[str]) -> tuple[str, bool]:
    """Shorten prose in a full view. Deltas keep the changed text, including edits beyond the preview."""
    compact: list[str] = []
    shortened: bool = False
    for line in lines:
        prose: re.Match[str] | None = _PROSE.fullmatch(line)
        if prose is not None and len(prose[2]) > _PROSE_PREVIEW_CHARS:
            preview, _ = text_window(prose[2], 0, _PROSE_PREVIEW_CHARS)
            compact.append(f"{prose[1]}{preview.rstrip()}…")
            shortened = True
        else:
            compact.append(line)
    return "\n".join(compact), shortened


def _clip(text: str, limit: int) -> str:
    """One line of at most ``limit`` characters; newlines in page text cannot fake structure lines."""
    flat: str = " ".join(text.split())
    return flat if len(flat) <= limit else f"{flat[: limit - 1]}…"


def _coordinate(value: float | None) -> str:
    return "?" if value is None else f"{value:g}"


def describe_step(step: Step) -> str:
    """A one-line description of a step. Text typed into a field is reduced to its length: it may be a secret."""
    match step.action:
        case "click_at":
            return f"click_at ({_coordinate(step.x)}, {_coordinate(step.y)})"
        case "drag_at":
            return (
                f"drag_at ({_coordinate(step.x)}, {_coordinate(step.y)}) to "
                f"({_coordinate(step.to_x)}, {_coordinate(step.to_y)})"
            )
        case "press":
            target: str = f" on {step.ref}" if step.ref is not None else ""
            return f"press {_clip(step.key or '', _KEY_CHARS)}{target}"
        case "fill" | "type" | "insert":
            return f"{step.action} {step.ref} ({len(step.text or '')} chars)"
        case "drag":
            return f"drag {step.ref} onto {step.to_ref}"
        case "select":
            return f"select {step.ref} {_clip(step.text or '', _OPTION_CHARS)!r}"
        case _:
            return f"{step.action} {step.ref}"


def _step_line(report: StepReport) -> str:
    return render_step(report, _clip(report.detail, _DETAIL_CHARS))


def _tab_line(tab: TabSummary) -> str:
    marker: str = "*" if tab.active else " "
    return f"  [{tab.index}]{marker} {_clip(tab.title, _TITLE_CHARS)} — {short_address(tab.url, _TAB_URL_CHARS)}"


def _view_header(view: PageView) -> str:
    parts: list[str] = [f"Tab {view.tab_index} of {len(view.tabs)}"]
    if view.status is not None:
        parts.append(f"HTTP {view.status}")
    parts.append("changes only" if view.mode == "delta" else "full view")
    if view.challenge:
        parts.append("a challenge page: browser_captcha presses its check, browser_handoff leaves it to the owner")
    if view.overlays > 0:
        boxes: str = "a dialog is" if view.overlays == 1 else f"{view.overlays} dialogs are"
        parts.append(f"{boxes} open in front of the page; answer or close it before acting on the page behind")
    if view.offscreen_refs > 0:
        parts.append(f"{view.offscreen_refs} more elements outside the viewport")
    return " · ".join(parts)


def fence_page(url: str, body: str, nonce: str) -> str:
    """What a result tells of the page at ``url``, fenced (:func:`fence_untrusted`), its address shortened: a signed
    sign-in leaves thousands of characters in one, and it heads every result."""
    return fence_untrusted(short_address(url, _HEAD_URL_CHARS), body, nonce)


def _note_lines(notes: Sequence[str]) -> list[str]:
    return ["notes:", *(f"- {_clip(note, _NOTE_CHARS)}" for note in notes[:_MAX_NOTES])] if notes else []


def _view_block(view: PageView, body_budget: int) -> list[str]:
    lines: list[str] = [f"title: {_clip(view.title, _TITLE_CHARS)}"]
    if len(view.tabs) > 1:
        lines.append("tabs:")
        lines.extend(_tab_line(tab) for tab in view.tabs)
    if view.overlay:
        lines.append("in front of the page:")
        lines.append(_clip(view.overlay, _OVERLAY_CHARS))
        lines.append("the page:")
    compact, shortened = (
        _preview_prose(_without_label_echoes(fed_lines(view.body))) if view.mode == "full" else (view.body, False)
    )
    body, dropped = fit_to_budget(compact, body_budget)
    lines.append(body if body else "(empty page)")
    if shortened:
        lines.append("Read a full paragraph with browser_read_text and its ref.")
    if dropped > 0:
        lines.append(f"… {dropped} more lines not shown; scroll, or use browser_find to locate an element")
    lines.extend(_note_lines(view.notes))
    return lines


def render_page_view(view: PageView, nonce: str, body_budget: int) -> str:
    return "\n".join((_view_header(view), fence_page(view.url, "\n".join(_view_block(view, body_budget)), nonce)))


# Said of a batch whose every step was seen to do something (item 4092): of the pictures taken right after an act, three
# in four were of a page whose changes its own answer had shown, and each cost two turns of the model. It says where to
# look, not that the work is done: a page that reacted may still have refused what the step was for.
_LOOK_BELOW: str = "what changed is below: a picture or a snapshot only for what it leaves out"


def _all_held(outcome: ActOutcome) -> bool:
    """Whether every step of the batch went through and every check of each held."""
    tally: StepTally = tally_of(outcome.steps)
    return tally.verified == len(outcome.steps) and tally.verified > 0


def render_act_outcome(outcome: ActOutcome, nonce: str, body_budget: int) -> str:
    counts: Counter[str] = Counter(report.outcome for report in outcome.steps)
    # Done says that a step went through; what was checked of it stands beside it (item 1145).
    summary: str = (
        f"Steps: {counts['done']} done, {counts['failed']} failed, {counts['skipped']} skipped · "
        f"{render_outcomes(outcome.steps)}{f' · {_LOOK_BELOW}' if _all_held(outcome) else ''}"
    )
    inner: list[str] = ["steps:", *(_step_line(report) for report in outcome.steps)]
    if outcome.stopped is not None:
        inner.append(f"stopped: {_clip(outcome.stopped, _DETAIL_CHARS)}")
    inner.extend(_view_block(outcome.view, body_budget))
    header: str = f"{summary} · {_view_header(outcome.view)}"
    return "\n".join((header, fence_page(outcome.view.url, "\n".join(inner), nonce)))


def render_text_wait(wait: TextWait, nonce: str, body_budget: int) -> str:
    """Whether the text a wait was for appeared, then the page after the wait."""
    outcome: str = (
        f"The text appeared after {wait.waited_s:.1f} s"
        if wait.appeared
        else f"The text has not appeared; the wait ended after {wait.waited_s:.1f} s because {wait.ended_by}: answer "
        "it first; the page now"
        if wait.ended_by is not None
        else f"The text has not appeared; the wait ended after {wait.waited_s:.1f} s because the page has not changed "
        f"for {wait.still_s:g} s and waits on nothing: as it stands the text is not coming; the page now"
        if wait.still_s is not None
        else f"The text did not appear within {wait.waited_s:.1f} s; the page now"
    )
    return f"{outcome} · {render_page_view(wait.view, nonce, body_budget)}"


def render_script_run(run: ScriptRun, waited_s: float, nonce: str, body_budget: int, press_with: str) -> str:
    """How a script run in a page ended (item 263), then what it gave back and what else happened, all of it fenced:
    the value and the error are the page's, and so is where it went. ``press_with`` names the tool that presses a
    control that pays, where the owner is asked."""
    shown: str = truncate_middle(run.text, body_budget)
    cut: str = f", cut to {len(shown)}: return less" if len(shown) < len(run.text) else ""
    match run.end:
        case "value":
            header: str = f"The script returned after {run.seconds:.1f} s: {len(run.text)} characters of JSON{cut}"
            if run.cut:
                header = f"{header}\nThe value was longer than Dot reads of one and was cut: return less."
        case "error":
            header = f"The script threw an error after {run.seconds:.1f} s"
        case "timeout":
            header = f"The script gave no value within {waited_s:g} s; it may still be running in the page"
        case "navigated":
            header = f"The page navigated while the script ran, which ended it, after {run.seconds:.1f} s"
    body: str = shown if run.text else "(no value)"
    if run.surprise is not None:
        body = f"{body}\n[then: {_clip(run.surprise, _NOTE_CHARS)}]"
    if run.sent:
        body = f"{body}\n[the page sent, while it ran: {'; '.join(run.sent)}]"
    if run.stopped_presses:
        # Dot's own words, outside the page's fence: what the guard of item 2976 did.
        where: str = f" ({run.opened_presses} of them in a window the script opened)" if run.opened_presses else ""
        header = (
            f"{header}\nDot stopped {run.stopped_presses} press(es){where} on a control that pays while the script "
            "ran (by this script, or by a timer or listener an earlier one left in the page), so nothing was paid by "
            f"them; what else the script did stands. Press that button with {press_with}, where the payment is asked "
            "of the owner."
        )
    return "\n".join((header, fence_page(run.url, body, nonce)))


def render_text_view(view: TextView, notes: Sequence[str], nonce: str) -> str:
    end: int = view.offset + len(view.text)
    tail: str = f"next offset {end}" if end < view.total_chars else "end of text"
    header: str = f"Page text: characters {view.offset}–{end} of {view.total_chars} · {tail}"
    body: str = "\n".join((view.text if view.text else "(no text)", *_note_lines(notes)))
    return "\n".join((header, fence_page(view.url, body, nonce)))


def render_cut_view(view: TextView, budget: int, instead: str, nonce: str) -> str:
    """A text that no offset continues (records, a call's answer): all of it, or its first ``budget`` characters with
    what to do for the rest."""
    if len(view.text) <= budget:
        return render_text_view(view, (), nonce)
    header: str = (
        f"Page text: characters 0–{budget} of {view.total_chars} · the rest is cut and has no offset: {instead}"
    )
    return "\n".join((header, fence_page(view.url, view.text[:budget], nonce)))


def counted(found: FindResult, what: str) -> str:
    """The count of a listing's heading: "20 of 137 links" when not all are listed, "at least" when the tab let older
    entries go."""
    shown: int = len(found.hits)
    total: str = f"at least {found.total}" if found.older_dropped else str(found.total)
    older: str = " (older ones not kept)" if found.older_dropped else ""
    return f"{total if shown == found.total else f'{shown} of {total}'} {what}{older}"


def render_links(found: FindResult, nonce: str) -> str:
    """The links of a page, headed by its whole address: the one result that has it, for a run that wants to quote it or
    to open it in another tab."""
    if not found.hits:
        return "No link on the current page matches."
    return "\n".join(
        (
            f"{counted(found, 'links')} (ref  text -> target; refs usable right away)",
            fence_untrusted(found.url, "\n".join(found.hits), nonce),
        )
    )


def render_find(found: FindResult, nonce: str) -> str:
    if not found.hits:
        return (
            "No element in the current page matches. The text may be in an image, behind a scroll container, "
            "not rendered yet (try browser_wait_text), or in another tab."
        )
    heading: str = f"{counted(found, 'matching elements')} (refs usable right away)"
    return "\n".join((heading, fence_page(found.url, "\n".join(found.hits), nonce)))
