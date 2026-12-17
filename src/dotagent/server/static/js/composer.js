// What the three composers share (the new chat's, the run's dock and the agent's page): one rounded box (the reference app's, item
// 1330) with the words on top and, under them, one bar: the "+" at the left, at the right the model's pill (its mark, its
// name and its reasoning as bars), the microphone and the round send; the attached files and the picks stand under the
// words, and the run's other choices (its mode, its approvals) are quiet pills of the same bar; Enter sends and Shift+Enter breaks
// a line, or ⌘Enter sends and Enter breaks it, as Settings › General chooses (item 230; on a touch screen Return always
// breaks the line, item 440); `/`, `@` and `#` at the start of a word open the pickers the phone has (slash.js says what
// they offer and what a pick and the send do; this file draws the panel and listens to the keys, after the APG combobox
// pattern: the arrows move, Enter and Tab pick, Escape closes, letters filter); the picks of a message (picks.js, item
// 318) stand under the box as chips; a draft keeps the text, the ready files and the picks in this browser until they
// are sent. The markdown in the box shows as it reads, its marks quiet (mirror.js, item 207). The "+" adds to the
// message on every pointer: files, and teaching Dot a task, and "Teach a task" is /teach among the commands too, so that
// no way in needs a long press. The choices are always in sight (item 1330): the box has no resting state that puts
// them away.

import { SEND_KEY, settingValue } from "./appearance/settings.js";
import { createAttachments } from "./attachments.js";
import { composerActionGlyph, composerActionWords } from "./composerbuttons.js";
import { actorFace, rememberLook, teamDuo } from "./actors.js";
import { composerShape } from "./composershape.js";
import { api, sharedGet } from "./api.js";
import { dayMonth, el, hourMinute, setText } from "./dom.js";
import { t } from "./i18n.js";
import { icon } from "./icons.js";
import { PHONE, touchFirst, trackHeight } from "./layout.js";
import { openMenu, openOnHold } from "./menu.js";
import { createMicrophone } from "./microphone.js";
import { markdownMirror } from "./mirror.js";
import { loadPalette } from "./palette.js";
import { field } from "./panels.js";
import { arePicks, createPicks } from "./picks.js";
import { readPref, removePref, writePref } from "./prefs.js";
import { QUOTE_EVENT, quoteChipText, quoteForSend, quoteOf, quotedWords, splitQuote } from "./quotebutton.js";
import { takesSnapshots } from "./snapshots.js";
import {
  completing,
  dotCommands,
  PICKER_CHATS,
  PICKER_LIMIT,
  pickerCatalog,
  pickerSections,
  pickerTrigger,
  readBox,
  rowName,
  withoutWord,
} from "./slash.js";
import { openTeachPanel } from "./teach.js";
import { formDialog } from "./ui.js";

const DRAFT_PREFIX = "dot.draft.";
// The draft key of a new chat's composer.
export const NEW_CHAT_DRAFT = "home";
// The tallest box of a chat's composer, on its page (views/run.js) and on the curtain while Dot opens (waiting.js).
export const CHAT_BOX_PX = 160;
// How long a list the pickers read stays fresh before a panel that shows it reads it again.
const FRESH_MS = 30_000;
// The line icon of each kind of row, as the phone's SF Symbols are: a terminal, sparkles, a person, people, a speech
// bubble, an envelope, a plug for a connected app (the web's own), a document.
const PICKER_ICONS = {
  command: "squareTerminal",
  skill: "sparkles",
  prompt: "squarePen",
  agent: "user",
  team: "users",
  chat: "message",
  account: "mail",
  app: "plug",
  file: "file",
};

/** What a row of the pickers wears before its name: a chat the face of whose it is (item 2755), the group's or the
 * bot's, any other row its kind's icon. */
function pickerMark(item) {
  if (item.owner === undefined) {
    return icon(PICKER_ICONS[item.kind]);
  }
  return item.owner.kind === "team" ? teamDuo(item.owner, "idle") : actorFace(item.owner.id, "idle", null);
}

/** The draft kept under `key` (`{ text, files, picks }`, `picks` missing from a draft of before item 318), or null when
 * there is none or it is not one. */
export function readDraft(key) {
  const stored = readPref(`${DRAFT_PREFIX}${key}`);
  if (stored === null) {
    return null;
  }
  try {
    const parsed = JSON.parse(stored);
    if (typeof parsed.text === "string" && Array.isArray(parsed.files) && (parsed.picks === undefined || arePicks(parsed.picks))) {
      return parsed;
    }
  } catch (error) {
    console.warn("a draft could not be read and is dropped", { key, error });
  }
  removePref(`${DRAFT_PREFIX}${key}`);
  return null;
}

/** Keep `draft` (`{ text, files }`, and `picks` when it has some) as the draft of the composer of `draftKey`, which
 * takes it up when it is next made: a message a rewind gave back (item 282). */
export function keepDraft(draftKey, draft) {
  writePref(`${DRAFT_PREFIX}${draftKey}`, JSON.stringify(draft));
}

/** Move the draft of the composer of `fromKey` to the composer of `toKey`: what was typed for a run goes with its chat
 * to the next run (item 451). Nothing when there is none. */
export function moveDraft(fromKey, toKey) {
  const draft = readDraft(fromKey);
  if (draft === null) {
    return;
  }
  keepDraft(toKey, draft);
  removePref(`${DRAFT_PREFIX}${fromKey}`);
}

/** When a chat last spoke, as the phone's chat list says it: the clock today, the day and the month before. */
function chatTime(ts) {
  const date = new Date(ts * 1000);
  return date.toDateString() === new Date().toDateString() ? hourMinute(ts) : dayMonth(ts);
}

// The lists the pickers read, by path, shared by every composer of the page: `{ at, value, reading }`, `value` null until
// the first answer, `reading` the read on its way or null.
const pickerReads = new Map();

/** Read `path` for the pickers unless a read of it is on its way or its last answer is younger than `FRESH_MS`; `heard`
 * runs with the answer, or with the error of a read that failed (which is read again at the next ask). */
function readForPickers(path, read, heard) {
  const kept = pickerReads.get(path);
  if (kept !== undefined && (kept.reading !== null || Date.now() - kept.at < FRESH_MS)) {
    kept.reading?.then(
      (value) => heard(value, null),
      (error) => heard(null, error),
    );
    return;
  }
  const reading = read();
  pickerReads.set(path, { at: Date.now(), value: kept?.value ?? null, reading });
  reading.then(
    (value) => {
      pickerReads.set(path, { at: Date.now(), value, reading: null });
      heard(value, null);
    },
    (error) => {
      pickerReads.delete(path);
      heard(null, error);
    },
  );
}

/**
 * What the pickers read from the daemon (slash.js `pickerCatalog`), as the phone holds them with the chat: the palette,
 * the agents, the teams and the chats (`GET /api/palette`, `/api/agents`, `/api/teams`, `/api/threads/mentions`), and the files
 * `filesRun`'s chat changed (`GET /api/runs/{id}/changes`, none without a run), read when the box is made, so that a
 * panel opens with its rows and a token typed or pasted is a pick at the send, and again when a panel that shows a list
 * opens once its answer is older than `FRESH_MS`. The page's composers share the reads (`pickerReads`), so that a chat
 * opened after another reads nothing again. `changed()` runs as each arrives or fails. Returns `read(trigger)`,
 * `catalog()` and `problem()`, what the last failed read said, or null.
 */
function pickerSources(threadId, filesRun, changed) {
  /** @type {import("./slash.js").PickerSources} */
  const sources = { palette: null, agents: null, teams: null, chats: null, changes: null };
  const problems = new Map();
  const lists = {
    palette: { path: "/palette", read: () => loadPalette() },
    agents: { path: "/agents", read: () => sharedGet("/agents") },
    teams: { path: "/teams", read: () => sharedGet("/teams") },
    chats: { path: `/threads/mentions?limit=${PICKER_CHATS}`, read: () => api.get(`/threads/mentions?limit=${PICKER_CHATS}`) },
    changes: { path: `/runs/${filesRun}/changes`, read: () => api.get(`/runs/${encodeURIComponent(filesRun)}/changes`) },
  };
  const needs = { "/": ["palette"], "@": ["palette", "agents", "teams", "chats"], "#": filesRun === null ? [] : ["changes"] };
  function read(trigger) {
    for (const key of needs[trigger]) {
      const { path, read: ask } = lists[key];
      sources[key] = pickerReads.get(path)?.value ?? sources[key];
      readForPickers(path, ask, (value, error) => {
        if (error === null) {
          sources[key] = value;
          problems.delete(key);
          if (key === "agents") {
            // The faces of the chats' rows (item 2755) wear each bot's own look, as the sidebar's do.
            for (const { record } of value) {
              rememberLook(record.id, record.look ?? null);
            }
          }
        } else {
          // A list that could not be read is read again at the next opening, and the panel says why meanwhile.
          problems.set(key, error.message);
          console.warn("a list of the composer's pickers could not be read", { list: key, error });
        }
        changed();
      });
    }
  }
  return {
    read,
    catalog: () => pickerCatalog(sources, threadId, chatTime),
    problem: () => problems.values().next().value ?? null,
  };
}

/** Wire `textarea`: `send()` on the key that sends (Enter, or ⌘Enter: `SEND_KEY`; never plain Return on a touch
 * screen), autosize up to `maxPx`, the pickers as the phone has them (slash.js): `/` the commands (`commands`, Dot's
 * own and the page's, `PickerItem`s) and the skills, `@` the agents, the teams, the chats, the accounts and the
 * connected apps, `#` the files of the chat (`threadId`'s, from `filesRun`'s changes), and the markdown it holds shown
 * under it; `edited()` runs after a pick changed the text, as the input event does after typing. The keys follow the
 * APG combobox pattern: the arrows move, Enter and Tab pick, Escape closes, letters filter; a pointer's press picks.
 * Returns the menu element and the box's field (the box with its markdown under it) to place in the composer's frame,
 * `autosize()`, to call after any change of the text, `catalog()` (what the pickers know now, for the send),
 * `setInterim([from, to])`, which draws those characters of the text quieter (the words a dictation may still change,
 * item 574), and `dispose()`. */
function wireComposer(textarea, { maxPx, send, commands, edited, threadId, filesRun }) {
  const menu = el("div", { class: "slash-menu", role: "listbox", id: `slash-${Math.random().toString(36).slice(2, 8)}`, hidden: true });
  textarea.setAttribute("aria-controls", menu.id);
  textarea.setAttribute("aria-expanded", "false");
  textarea.setAttribute("aria-autocomplete", "list");
  /** @type {import("./slash.js").PickerItem[]} */
  let shown = [];
  let active = 0;
  /** @type {import("./slash.js").PickerWord | null} */
  let range = null;
  const mirror = markdownMirror(textarea);
  const sources = pickerSources(threadId, filesRun, () => {
    if (range !== null) {
      paint();
    }
  });
  // The lists are read with the box, as the phone holds them with the chat.
  for (const trigger of ["/", "@", "#"]) {
    sources.read(trigger);
  }

  // The box at its own height of one row is shorter than its text once the text wraps: the frame then closes its
  // corners (item 1205, app.css `.composer[data-multiline]`).
  // A phone's box gives wrapped words a line of their own (run.css), where they may fit on one line again: whether
  // they wrap is measured in the one-line box, so the box does not jump between the two layouts as keys are typed or
  // deleted, and its height once it is decided.
  function autosize() {
    const composer = textarea.closest(".composer");
    composer?.removeAttribute("data-multiline");
    textarea.style.height = "auto";
    // One layout read of the box at its one-line height: a key that stays on one line never makes the page measure it a
    // second time (item 2673). A phone's box that wraps gives wrapped words a line of their own, which changes the
    // height the box takes, so only that box is measured again.
    const multiline = textarea.scrollHeight > textarea.clientHeight + 1;
    composer?.toggleAttribute("data-multiline", multiline);
    if (multiline) {
      textarea.style.height = "auto";
    }
    textarea.style.height = `${Math.min(textarea.scrollHeight, maxPx)}px`;
    mirror.paint();
  }

  // The dock the composer stands in says the menu is open (`data-slash`), for its arrow to step aside (app.css): a
  // `:has()` over the dock there cost every change of the page a style pass (item 2202).
  /** @param {boolean} open */
  function showMenu(open) {
    menu.hidden = !open;
    menu.closest(".dock")?.toggleAttribute("data-slash", open);
  }

  function close() {
    const wasOpen = !menu.hidden || shown.length > 0 || range !== null;
    showMenu(false);
    // A box whose menu is closed already has nothing to take down, and no key typed outside a picker writes over the
    // page for it (item 2673).
    if (!wasOpen) {
      return;
    }
    menu.replaceChildren();
    textarea.setAttribute("aria-expanded", "false");
    textarea.removeAttribute("aria-activedescendant");
    shown = [];
    range = null;
  }

  // The panel draws as the phone's: under a quiet uppercase header per section, rows of icon · name · description;
  // nothing at all while no row matches, as the phone shows nothing; a list that could not be read says so.
  function paint() {
    const sections = pickerSections(range, commands, sources.catalog(), PICKER_LIMIT);
    const problem = sources.problem();
    shown = sections.flatMap((section) => section.items);
    active = Math.min(active, Math.max(shown.length - 1, 0));
    if (shown.length === 0 && problem === null) {
      showMenu(false);
      menu.replaceChildren();
      textarea.setAttribute("aria-expanded", "false");
      textarea.removeAttribute("aria-activedescendant");
      return;
    }
    menu.replaceChildren(
      ...sections.map((section) => {
        const header = el("div", { class: "slash-header", id: `${menu.id}-${section.kind}`, "aria-hidden": "true" }, section.title);
        const options = section.items.map((item) => {
          const index = shown.indexOf(item);
          const option = el(
            "div",
            { class: "slash-option", role: "option", id: `${menu.id}-${index}`, "aria-selected": String(index === active), dataset: { kind: item.kind } },
            el("span", { class: "slash-mark", dataset: { kind: item.kind } }, pickerMark(item)),
            el("span", { class: "slash-label" }, rowName(item)),
            el("span", { class: "slash-hint" }, item.detail),
          );
          // A press must not blur the field before the click; touch and assistive activation also emit click.
          option.addEventListener("mousedown", (event) => event.preventDefault());
          option.addEventListener("click", () => pick(item));
          return option;
        });
        return el("div", { class: "slash-section", role: "group", "aria-label": section.title }, header, ...options);
      }),
    );
    if (problem !== null) {
      menu.append(el("div", { class: "slash-note" }, t("composer.pickersFailed", { problem })));
    }
    showMenu(true);
    textarea.setAttribute("aria-expanded", "true");
    if (shown.length > 0) {
      textarea.setAttribute("aria-activedescendant", `${menu.id}-${active}`);
      menu.querySelectorAll('[role="option"]')[active]?.scrollIntoView({ block: "nearest" });
    } else {
      textarea.removeAttribute("aria-activedescendant");
    }
  }

  // A pick puts the item's token and a space in place of the word, as the phone's tap does; a command the web acts on
  // at once (a mode, /teach) takes the word away and acts.
  function pick(item) {
    const { start } = range;
    const caret = textarea.selectionStart;
    if (item.starter !== undefined) {
      askStarter(item, start, caret);
      return;
    }
    put(item, start, caret);
  }

  function put(item, start, caret) {
    const replaced = item.run === undefined ? completing(textarea.value, start, caret, item.token) : withoutWord(textarea.value, start, caret);
    textarea.value = replaced.text;
    textarea.setSelectionRange(replaced.caret, replaced.caret);
    close();
    autosize();
    edited();
    textarea.focus();
    item.run?.();
  }

  // An MCP server's prompt (item 2029): ask for its arguments, then put the text the server expands it to in the box as
  // a draft in place of the word; nothing is sent.
  function askStarter(item, start, caret) {
    const { server, prompt } = item.starter;
    close();
    const fields = prompt.arguments.map((argument) => ({
      argument,
      input: el("input", { class: "input", type: "text", required: argument.required, autocomplete: "off" }),
    }));
    void formDialog({
      title: item.name,
      description: t("composer.starterDescription"),
      body: fields.map(({ argument, input }) =>
        field(argument.name, input, argument.description ?? t(argument.required ? "composer.starterRequired" : "composer.starterOptional")),
      ),
      submitLabel: t("composer.insertStarterDraft"),
      valid: () => fields.every(({ argument, input }) => !argument.required || input.value.trim() !== ""),
      onSubmit: async () => {
        const args = Object.fromEntries(fields.filter(({ input }) => input.value !== "").map(({ argument, input }) => [argument.name, input.value]));
        const { text } = await api.post("/mcp/prompts/expand", { server, name: prompt.name, arguments: args });
        const replaced = withoutWord(textarea.value, start, caret);
        const at = replaced.caret;
        textarea.value = `${replaced.text.slice(0, at)}${text}${replaced.text.slice(at)}`;
        textarea.setSelectionRange(at + text.length, at + text.length);
        autosize();
        edited();
        textarea.focus();
      },
      returnFocus: textarea,
    });
  }

  // The panel follows the caret: open on a word that starts with `/`, `@` or `#`, closed anywhere else.
  function follow() {
    const found = pickerTrigger(textarea.value, textarea.selectionStart);
    if (found === null) {
      close();
      return;
    }
    if (range === null || range.trigger !== found.trigger) {
      active = 0;
      sources.read(found.trigger);
    }
    range = found;
    paint();
  }

  function onKeydown(event) {
    // WebKit ends the composition before the key that commits it, so that key shows only as keyCode 229 (item 116).
    if (event.isComposing || event.keyCode === 229) {
      return;
    }
    if (!menu.hidden && shown.length > 0) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        active = (active + (event.key === "ArrowDown" ? 1 : shown.length - 1)) % shown.length;
        paint();
        return;
      }
      if ((event.key === "Enter" && !event.shiftKey) || event.key === "Tab") {
        event.preventDefault();
        pick(shown[active]);
        return;
      }
    }
    if (!menu.hidden && event.key === "Escape") {
      event.preventDefault();
      close();
      return;
    }
    // Enter sends, with ⌘ or Ctrl or without; where ⌘Enter is the key that sends, Enter alone breaks the line. On a
    // touch screen Return is the line's break whatever the setting says (item 440): the round send button next to the
    // box is what sends there, and a keyboard with no ⌘ cannot send the other way.
    const sendsByEnter = settingValue(SEND_KEY) === "enter" && !touchFirst();
    if (event.key === "Enter" && !event.shiftKey && (sendsByEnter || event.metaKey || event.ctrlKey)) {
      event.preventDefault();
      send();
    }
  }

  textarea.addEventListener("input", () => {
    autosize();
    follow();
  });
  textarea.addEventListener("keydown", onKeydown);
  textarea.addEventListener("click", follow);
  textarea.addEventListener("blur", close);
  return {
    menu,
    field: mirror.field,
    autosize,
    catalog: sources.catalog,
    setInterim: mirror.setInterim,
    dispose: () => {
      textarea.removeEventListener("keydown", onKeydown);
      textarea.removeEventListener("click", follow);
      textarea.removeEventListener("blur", close);
      mirror.dispose();
    },
  };
}

/**
 * The frame the composers share (item 115): the slash menu over it, the box (one line, `boxLabel` its name, growing
 * with its text up to `maxPx`), the attached files and the picks (item 318) in rows under the box, then one bar: the
 * "+" that opens the file picker directly (documents, photos and screenshots alike; a phone opens its own sheet),
 * the `options` row for the pills (app.css keeps the mode at the left and sends the rest to the right)
 * and the round send button (`sendLabel` its words). `commands` are the page's own commands (`PickerItem`s, `modeCommands`),
 * listed after Dot's six (slash.js `dotCommands`); `send()` runs on Enter and on the button, once the words are read as
 * the phone reads them (`sendTyped`). `threadId` is the chat behind the box, or null; `filesRun` the run whose chat's
 * changed files `#` offers, or null.
 * `draftKey` (or null) keeps the text and the ready files under `dot.draft.<key>` until `clear()` after a send.
 * `shape` (`"expanded"`, or null) keeps the box in its expanded shape (the words over the controls) whatever it holds,
 * where it is null the shape follows the words (`composerShape`). The frame carries
 * `data-empty` while the box holds no text, so the send rests quiet. `setStop(handler)` (item 120) turns the send into a
 * Stop, a round button in the danger colour with a square, while the box holds no text and no file: pressed, it runs
 * `handler`; a word typed or a file listed (a long paste among them, item 269) brings the send back, and
 * `setStop(null)` ends it. `setAction(action)` names the press itself, as Dot Next's composer does (composerbuttons.js,
 * item 2664: `send`, `queue`, `steer`, `stop` or `confirmEdit`): the button wears that action's glyph and words. Returns `element`, `textarea`, `attachments`,
 * `picks` (picks.js: `body()` goes into the message's request, `sent()` once a message that starts a run went),
 * `options`, `head` (a row over the box that the page fills, hidden until it shows it),
 * `sendButton`, `setSendLabel(text)`, `setStop(handler)`, `setAction(action)`, `autosize()`, `watchText(watcher)` (runs `watcher()` after
 * every change of the text, a clear among them, and returns what stops it; item 259), `clear()` (the text and the
 * files; the picks wait for `picks.sent()`), `sendQuoted(go)` (a send the page makes itself, with the quote), `takeWords()` and `giveBack(words)` (a send on its way), `pauseDraft()` and `resumeDraft()` (while the box holds what is not the
 * draft, a queued message being edited, item 376, the draft stays as it was) and `dispose()`.
 */
export function composerFrame({
  label,
  boxLabel,
  placeholder,
  maxPx,
  commands: ownCommands,
  send,
  sendLabel,
  draftKey,
  shape = null,
  threadId = null,
  filesRun = null,
}) {
  // Dot's commands as the phone lists them, then the page's; a box with a chat behind it offers /teach (item 423,
  // teach.js) among them, as its "+" does.
  /** @type {import("./slash.js").PickerItem[]} */
  const teach =
    threadId === null
      ? []
      : [
          {
            kind: "command",
            token: "/teach",
            name: "/teach",
            detail: t("composer.teachHint"),
            run: () => openTeachPanel({ threadId }),
          },
        ];
  const commands = [...dotCommands(), ...ownCommands, ...teach];
  const textarea = el("textarea", {
    class: "textarea",
    rows: "1",
    placeholder,
    "aria-label": boxLabel,
    // What the marks open; `#` only where a run's chat stands behind the box.
    title: filesRun === null ? t("composer.boxTitleNoChat") : t("composer.boxTitle"),
  });
  const element = el("section", { class: "card composer", "aria-label": label });
  const key = draftKey === null ? null : `${DRAFT_PREFIX}${draftKey}`;

  let drafting = true;
  // The words a send on its way took from the box (`takeWords`), which the draft keeps until the send went or failed.
  let taken = false;
  // The quote a message put in the box (item 2665): a chip of its first line, not `>` marks in the field. What is sent,
  // and what a draft keeps, still starts with those marks, which is what the model reads.
  let quoted = null;
  const quoteText = el("span", { class: "composer-quote-text" });
  const quoteChip = el(
    "div",
    { class: "composer-quote", hidden: true },
    quoteText,
    el(
      "button",
      {
        class: "btn ghost sm icon-only",
        type: "button",
        title: t("messages.removeQuote"),
        "aria-label": t("messages.removeQuote"),
        onclick: () => {
          paintQuote(null);
          edited();
        },
      },
      icon("x"),
    ),
  );

  /** Show `next` as the chip, or take the chip away. Does not keep the draft: the caller does, when the change is the owner's. */
  function paintQuote(next) {
    quoted = next === null || next === "" ? null : next;
    quoteChip.hidden = quoted === null;
    if (quoted !== null) {
      setText(quoteText, quoteChipText(quoted));
    }
  }

  /** The field's words with the chip's quote in front, the text a send and a draft keep. */
  function outgoingText() {
    return quotedWords(textarea.value, quoted);
  }

  // What is typed besides a quote (item 1972): the chip is not a message, so a quote alone leaves the field empty.
  function typedWords() {
    return textarea.value.trim();
  }

  function keep() {
    if (key === null || !drafting) {
      return;
    }
    const files = attachments.ready();
    if (typedWords() === "" && files.length === 0 && picks.count() === 0 && quoted === null) {
      removePref(key);
      return;
    }
    writePref(key, JSON.stringify({ text: outgoingText(), files, picks: picks.saved() }));
  }

  // A file listed or taken away keeps the draft and repaints the send, as a change of the words does: with a file there
  // it is never a Stop, and a message of files alone goes the way its words would.
  function filesChanged() {
    edited();
  }

  const attachments = createAttachments({ dropTarget: element, input: textarea, onChange: filesChanged });
  // A pick added or taken away is a change of the message as a change of its text is: the draft keeps it and the
  // watchers hear it (the run's page says before the send what a pick does on a task at work).
  const picks = createPicks({ onChange: () => edited() });
  const sendText = el("span", { class: "label" }, sendLabel);
  const sendButton = el(
    "button",
    { class: "btn primary send", type: "button", title: sendLabel, "aria-label": sendLabel },
    icon(composerActionGlyph("send")),
    sendText,
  );
  const options = el("div", { class: "composer-options" });
  let sendWords = sendLabel;
  let stop = null;
  // The press the page names (composerbuttons.js), or null for the frame's own: a page outside a chat knows only the
  // send and, while a run works, its Stop (item 2664).
  let action = null;
  // What the button showed last: a key typed in the box then draws its words only, never its glyph again.
  let painted = null;
  // The shape the composer was last given: a key that keeps it writes nothing on the page (item 2673).
  let paintedShape = null;

  function stopping() {
    return stop !== null && typedWords() === "" && attachments.count() === 0;
  }

  /** The press the button makes now: the page's action, else the send or the Stop the frame knows of. */
  function shownAction() {
    return action ?? (stopping() ? "stop" : "send");
  }

  function paintEmpty() {
    element.toggleAttribute("data-empty", typedWords() === "");
    // One row while the words are short, the words over the controls once they are not (item 2015).
    const formed = shape ?? composerShape(textarea.value, attachments.count(), picks.count());
    if (formed !== paintedShape) {
      element.dataset.shape = formed;
      paintedShape = formed;
    }
    const shown = shownAction();
    const stopShown = shown === "stop";
    element.toggleAttribute("data-stop", stopShown);
    if (shown !== painted) {
      painted = shown;
      element.dataset.action = shown;
      sendButton.replaceChildren(icon(composerActionGlyph(shown)), sendText);
    }
    const words = action === null ? (stopShown ? t("composer.stop") : sendWords) : composerActionWords(shown);
    if (sendText.textContent !== words) {
      sendText.textContent = words;
      sendButton.title = action === null && stopShown ? t("composer.stopHint") : words;
      sendButton.setAttribute("aria-label", words);
    }
  }

  const watchers = new Set();
  // Every change of the text, typed, put there by the slash menu or cleared, keeps the draft, repaints the send and
  // tells the watchers (`watchText`, item 259).
  function edited() {
    keep();
    paintEmpty();
    for (const watcher of watchers) {
      watcher();
    }
  }

  const wired = wireComposer(textarea, { maxPx, send: sendTyped, commands, edited, threadId, filesRun });

  // The send reads the words as the phone does (slash.js): `/stop` stops the run at work and `/model` opens the model's
  // menu, each in place of a message; a `/skill`, an `@account` or an `@app` token becomes a pick of the message (a chip
  // under the box until the message goes) and leaves the words, and `/plan` first asks for a plan first, where the page
  // offers it (a page that does not keeps the word as typed). Then `send()`.
  function sendTyped() {
    const text = textarea.value;
    // A quote pasted in front stays as it was typed; the commands and the picks are read from the words after it, as
    // they are once a reopened draft has split it into the chip (item 2708).
    const { lead, command, read } = readBox(text, wired.catalog());
    if (command.kind === "stop" || command.kind === "model") {
      // The command goes; the quote stays in its chip, or as it was pasted.
      setWords(lead);
      if (command.kind === "stop") {
        stop?.();
      } else {
        options.querySelector('[data-pill="model"]')?.click();
      }
      return;
    }
    if (read.planFirst) {
      picks.setPlanFirst(true);
    }
    const planKept = read.planFirst && !picks.planFirst();
    for (const name of read.skills) {
      picks.add("skill", name);
    }
    for (const name of read.accounts) {
      picks.add("account", name);
    }
    for (const name of read.apps) {
      picks.add("plugin", name);
    }
    const kept = `${lead}${planKept ? `/plan ${read.words}`.trim() : read.words}`;
    if (kept !== text.trim()) {
      setWords(kept);
    }
    sendQuoted(send);
  }

  // Every send that reads the box goes through here: Send, the pick of its menu and ⌘⇧Enter, which the page makes with
  // `sendQuoted` (item 2708). The page reads the field. A quote goes in front for that read, and comes back to the chip
  // when the send does not take the words (nothing to send, or files still going up). A send that takes them clears the
  // chip in `takeWords`. Returns what `go` returns.
  function sendQuoted(go) {
    const held = quoted;
    const text = quoteForSend(textarea.value, held, attachments.count());
    if (text !== null) {
      textarea.value = text;
      paintQuote(null);
    }
    const result = go();
    if (text !== null && !taken) {
      const split = splitQuote(textarea.value);
      textarea.value = split.words;
      paintQuote(split.quote ?? held);
      edited();
      wired.autosize();
    }
    return result;
  }

  function setWords(value) {
    textarea.value = value;
    edited();
    wired.autosize();
  }
  // The microphone, where the browser has speech recognition (item 574): its recorder stands in the place of the controls
  // while it listens, and the words go into the box when it ends (item 605); a message is still sent by the owner's press.
  const microphone = createMicrophone({ textarea, setInterim: wired.setInterim });
  // The "+" opens a menu: the files, and the task the owner shows Dot once (item 423, teach.js). A composer with no chat
  // behind it (the curtain while Dot opens) adds files alone. A finger's tap opens the files at once (item 1089), as a
  // messaging app's "+" does: the phone's own menu of the photos, the camera, a scan and the files comes up without a
  // second tap; a finger's hold opens Dot's menu; a mouse's click, and a tablet's tap, as before.
  function plusItems() {
    const items = [{ label: t("composer.addFiles"), icon: "plus", run: () => attachments.openPicker() }];
    if (threadId !== null) {
      items.push({
        label: t("composer.teach"),
        icon: "monitor",
        run: () => openTeachPanel({ threadId }),
      });
    }
    return items;
  }

  // How the press that clicks the "+" was made: `pointerdown` comes before its `click`.
  let plusPointer = "mouse";

  function plusMenu() {
    const touched = plusPointer === "touch";
    // A key's press that clicks it next has no pointer.
    plusPointer = "mouse";
    if (touched && PHONE.matches) {
      attachments.openPicker();
      return;
    }
    const box = plusButton.getBoundingClientRect();
    openMenu({ label: t("composer.add"), items: plusItems(), at: { x: box.left, y: box.top - 4 }, back: plusButton, button: plusButton });
  }

  const plusButton = el(
    "button",
    { class: "btn ghost sm plus-button", type: "button", title: t("composer.plus"), "aria-label": t("composer.plus"), onclick: plusMenu },
    icon("plus"),
  );
  plusButton.addEventListener("pointerdown", (event) => {
    plusPointer = event.pointerType;
  });
  // A press that became a scroll clicks nothing: a key's press after it is no finger's.
  plusButton.addEventListener("pointercancel", () => {
    plusPointer = "mouse";
  });
  openOnHold(plusButton, () => ({ label: t("composer.add"), items: plusItems(), back: plusButton }));
  // A row over the box for what the page has to say about the next send (the run's page: what a message does while a
  // task works), empty and out of sight until the page fills it.
  const head = el("div", { class: "composer-head", hidden: true });
  element.append(
    wired.menu,
    head,
    quoteChip,
    attachments.list,
    picks.list,
    attachments.picker,
    el(
      "div",
      { class: ["composer-bar", microphone === null ? "" : "has-mic"].filter(Boolean).join(" ") },
      plusButton,
      wired.field,
      options,
      microphone?.button,
      microphone?.recorder,
      sendButton,
    ),
  );
  sendButton.addEventListener("click", () => (shownAction() === "stop" ? stop?.() : sendTyped()));

  textarea.addEventListener("input", edited);
  // A Quote button of a message (item 1972) puts that message in the chip. The words in the field stay.
  const onQuote = (/** @type {CustomEvent<string>} */ event) => {
    const next = quoteOf(event.detail);
    if (next === null) {
      return;
    }
    paintQuote(next);
    edited();
    textarea.focus();
  };
  document.addEventListener(QUOTE_EVENT, onQuote);

  const draft = draftKey === null ? null : readDraft(draftKey);
  if (draft !== null) {
    // A draft kept the quote as `>` lines. The chip shows it and the field shows the words.
    const split = splitQuote(draft.text);
    textarea.value = split.words;
    paintQuote(split.quote);
    attachments.restore(draft.files);
    if (draft.picks !== undefined) {
      picks.restore(draft.picks);
    }
    // The box measures its text once it is on the page.
    requestAnimationFrame(wired.autosize);
  }
  paintEmpty();
  // The box's own height, on the box itself, for the menu that opens above it (item 447): a phone's keyboard leaves only
  // what is above the box, and the box grows with a draft, its chips and its files. It stays on the box rather than the
  // page, where the curtain's composer and a page's live at once (waiting.js) and would write over each other.
  const stopHeight = trackHeight(element, element, "--composer-h");
  // Snapshots (item 405): a box with a draft of its own takes the captures the daemon made, the ones that waited
  // and each new one, as files of the draft.
  const stopSnapshots =
    draftKey === null
      ? () => undefined
      : takesSnapshots((files, animated) => {
          attachments.arrive(files, animated);
          filesChanged();
        });

  return {
    element,
    textarea,
    attachments,
    picks,
    options,
    head,
    sendButton,
    setSendLabel: (text) => {
      sendWords = text;
      paintEmpty();
    },
    setStop: (handler) => {
      stop = handler;
      paintEmpty();
    },
    setAction: (next) => {
      action = next;
      paintEmpty();
    },
    autosize: wired.autosize,
    /** Write `text` into the box (a choice tapped in a page, item 658): in place of nothing, or on a line after what is
     * there; the box keeps it as a draft, and has the focus, for the user to read and send. */
    fill: (text) => {
      textarea.value = textarea.value.trim() === "" ? text : `${textarea.value.replace(/\s+$/, "")}\n${text}`;
      edited();
      wired.autosize();
      textarea.focus();
      textarea.setSelectionRange(textarea.value.length, textarea.value.length);
    },
    watchText: (watcher) => {
      watchers.add(watcher);
      return () => watchers.delete(watcher);
    },
    clear: () => {
      // A message was sent: what is still being heard is not for the next one.
      microphone?.abort();
      // The words a send took went with it: the draft forgets them now.
      if (taken) {
        taken = false;
        drafting = true;
      }
      textarea.value = "";
      paintQuote(null);
      edited();
      wired.autosize();
      attachments.clear();
      // What the draft keeps now: nothing, or the picks a steer left for the next message.
      keep();
    },
    /** A send is on its way (item 1999): the words leave the box at once, as they will once it went, and the draft
     * keeps them until `clear()`; returns them. `giveBack(words)` puts them back when the send did not go, before what
     * was typed meanwhile. */
    /** Runs `go`, a send of the page's own that reads the box, with the chip's quote in front of the words (item 2708). */
    sendQuoted,
    takeWords: () => {
      const words = textarea.value;
      taken = true;
      drafting = false;
      textarea.value = "";
      paintQuote(null);
      edited();
      wired.autosize();
      return words;
    },
    giveBack: (words) => {
      const combined = textarea.value.trim() === "" ? words : words === "" ? textarea.value : `${words}\n${textarea.value}`;
      const split = splitQuote(combined);
      textarea.value = split.words;
      paintQuote(split.quote);
      taken = false;
      drafting = true;
      edited();
      wired.autosize();
    },
    pauseDraft: () => {
      drafting = false;
    },
    resumeDraft: () => {
      drafting = true;
    },
    dispose: () => {
      stopSnapshots();
      stopHeight();
      microphone?.dispose();
      wired.dispose();
      textarea.removeEventListener("input", edited);
      document.removeEventListener(QUOTE_EVENT, onQuote);
    },
  };
}

/** The message modes as commands of the `/` panel (item 495), each acting at once: it names the mode of the chat's next
 * messages and puts nothing in the text. `setMode(id)` names it.
 * @param {{ id: string, label: string, hint: string }[]} modes
 * @param {(id: string) => void} setMode
 * @returns {import("./slash.js").PickerItem[]} */
export function modeCommands(modes, setMode) {
  return modes.map((mode) => ({ kind: "command", token: `/${mode.id}`, name: `/${mode.id}`, detail: `${mode.label}: ${mode.hint}`, run: () => setMode(mode.id) }));
}

/**
 * A pill of the bar (item 108): an icon (`icon`, a node or null: the mark of a provider, a lock, a brain), the value it
 * holds ("Muse Spark 1.3") and a chevron; `caption` names it for a screen reader ("Model") without showing. `id` names
 * it (`data-pill`). `setValue(text, extra)` paints the value and a muted word after it (or ""); `setIcon(node)` swaps
 * the icon.
 */
export function composerPill({ id, caption, value, icon: mark }) {
  const valueNode = el("span", { class: "composer-pill-value" }, value);
  const extraNode = el("span", { class: "composer-pill-extra", hidden: true });
  const iconNode = el("span", { class: "composer-pill-icon" }, mark);
  const element = el(
    "button",
    { class: "composer-pill", type: "button", "data-pill": id },
    iconNode,
    el("span", { class: "visually-hidden" }, caption),
    valueNode,
    extraNode,
    icon("chevron"),
  );
  return {
    element,
    setValue: (text, extra) => {
      setText(valueNode, text);
      setText(extraNode, extra);
      extraNode.hidden = extra === "";
    },
    setIcon: (node) => {
      iconNode.replaceChildren(node);
    },
  };
}
