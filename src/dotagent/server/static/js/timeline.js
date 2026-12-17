// The conversation of one run, built from its events as they arrive: what the agent said, which tools it used, what it
// asked, what the delegated runs did and, at the end, the answer. Events of a delegated run land in a panel nested in the
// tool call that started it, closed until the reader opens it or the run asks the reader something (item 123). The
// work log groups successful adjacent tool calls under a disclosure.


import { workerName } from "./helperrow.js";
import { helperReportFrom } from "./helperreport.js";
import { isMemberMessage, memberMessage, reportNote, taskResultLine, workReportNote } from "./reportnote.js";
import { workReportOf } from "./workreport.js";
import { AUTO_LINES, settingValue } from "./appearance/settings.js";
import { approvalCard, fromEvent, LEFT_IN_RUN } from "./approvals.js";
import { choiceCard, isChoiceQuestion } from "./choicecard.js";
import { sentFiles, sentPictures } from "./attachments.js";
import { memoryChange } from "./contextpanel.js";
import { stillAsks } from "./openasks.js";
import { clip, clock, compact, dateTime, duration, el, modelName, repeatsAnswer, setText } from "./dom.js";
import { t, tCount } from "./i18n.js";
import { draftCard, draftsBar } from "./drafts.js";
import { actorFace } from "./actors.js";
import { faceState } from "./face.js";
import { helperCard } from "./helpercard.js";
import { icon } from "./icons.js";
import { foldSteps } from "./layout.js";
import { readGrowing } from "./markdown.js";
import { answerMessage, besideLine, chatNoteLine, needsAside, outcomeOf, scheduleLine, scopeLine, userMessage } from "./messages.js";
import { chatCardRenderer } from "./chatcards.js";
import { pageCard } from "./pageframe.js";
import { sentPicks } from "./picks.js";
import { blockNode, prose } from "./prose.js";
import { sayFoot, stepMessage } from "./reactions.js";
import { callKind, describeArguments, GENERATED_PICTURE_TOOL, madePictures, narrates, pictureCard, shortPaths, showPictures, stepGroups, thoughtRow, toolRow, toolWords } from "./tools.js";
import { detailsFold } from "./ui.js";
import { callPhrase, firstWordsPhrase } from "./workstatus.js";

const GOAL_CHARS = 160;
const LATEST_CHARS = 140;
// The tool that ends a run. Its answer is shown as the answer, so the call itself stays out of the steps unless it failed.
const FINISH_TOOL = "finish";
// The desktop batch, whose step may wait for the owner to step away from the Mac (item 1890).
const DESKTOP_ACT_TOOL = "desktop_act";
// The calls whose row shows only once they are refused: the answer stands for a finish, and the badge on your message
// for a reaction of Dot's (item 664).
const QUIET_TOOLS = new Set([FINISH_TOOL, "react"]);
// The reasons `agent/loop.py` `_cannot_answer` moves a run to a standby model for, by the key that says each (item 2317).
/** @type {Record<string, import("./i18n.js").WordKey>} */
const SWITCH_REASONS = {
  "quota exhausted": "timeline.switchQuota",
  "out of credits": "timeline.switchCredits",
  "usage window spent": "timeline.switchWindow",
  "rate limited": "timeline.switchRate",
  "its replies stayed empty": "timeline.switchEmpty",
  "its service's content filter stopped the reply": "timeline.switchFilter",
  "it declined the task": "timeline.switchDeclined",
};
const VERDICT_TEXT = { ask: t("timeline.verdictAsk"), handoff: t("timeline.verdictHandoff"), deny: t("timeline.verdictDeny") };
// The ways a model turn ends that need no word of their own.
const ORDINARY_ENDS = new Set(["stop", "tool_calls", ""]);

// The words of a delegated run's status, as its row says how it ended; any other status reads as its own name.
const STATUS_WORDS = {
  queued: t("timeline.statusQueued"),
  running: t("timeline.statusRunning"),
  ending: t("timeline.statusEnding"),
  done: t("timeline.statusDone"),
  failed: t("timeline.statusFailed"),
  cancelled: t("timeline.statusCancelled"),
};
// How a subagent's row says its state in a word beside the time ("Running 8m 15s"); a state not listed here shows none.
const ROW_WORDS = {
  queued: t("timeline.rowQueued"),
  running: t("timeline.rowRunning"),
  ending: t("timeline.rowEnding"),
  blocked: t("timeline.rowWaiting"),
  done: t("timeline.rowDone"),
  failed: t("timeline.rowFailed"),
  cancelled: t("timeline.rowStopped"),
};
// The words of a delegated run's status ring, for its tooltip and for a screen reader.
const RING_LABELS = { ...STATUS_WORDS, blocked: t("timeline.statusWaiting") };
// What the page says while the model thinks (item 246), in the thought's block and on the line of its group.
const THINKING = t("timeline.thinking");
// The last line of a delegated run's row before its first step.
const STARTING = t("timeline.starting");
// The faces the head of a group of helpers shows, the rest counted (item 245), and how much of a helper's answer its row
// keeps for its last line.
const FLOCK_FACES = 3;
const PREVIEW_CHARS = 240;
// What a line of the conversation says of a change of the memory (item 313); it shows this much of the note.
const MEMORY_CHANGES = { Saved: t("timeline.memorySaved"), Updated: t("timeline.memoryUpdated"), Forgot: t("timeline.memoryForgot") };
const MEMORY_WORDS_CHARS = 120;
// How the helpers of a group stand, in the order a reader scans them: those under way first, then how
// the others ended.
/** @type {Array<[import("./i18n.js").WordKey, string[]]>} */
const FLOCK_WORDS = [
  ["timeline.flockWorking", ["queued", "running", "ending"]],
  ["timeline.flockWaiting", ["blocked"]],
  ["timeline.flockDone", ["done"]],
  ["timeline.flockFailed", ["failed"]],
  ["timeline.flockStopped", ["cancelled"]],
];

/** Show the status of a delegated run on the ring of its chip. */
function paintRing(ring, status) {
  const label = RING_LABELS[status] ?? status;
  ring.className = `status-ring s-${status}`;
  ring.title = label;
  ring.setAttribute("aria-label", label);
}

/** The state word of a subagent's row, beside its time, in the colour of how it stands (run.css). */
function paintWord(word, status) {
  word.dataset.state = status;
  setText(word, ROW_WORDS[status] ?? status);
}

/** A markdown text as one plain line (item 245): without the marks of its headings, lists, bold and code, its links as
 * their words. */
function plainLine(text) {
  return text
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/^[ \t]*(?:#{1,6}|[-*+]|\d+[.)])[ \t]+/gm, "")
    .replace(/\*\*|__|`/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * The rows of helpers with one per helper (item 2259): the runs of a bot that was sent work more than once (each
 * message starts a run in its one chat with the run that sent it) count once, as the one at work stands, else the
 * newest, in the place of the first, as the daemon's view counts them (`one_per_chat`); any other helper's run is a
 * helper of its own. Pure.
 * @template T
 * @param {T[]} rows each a helper's scope: its `runId`, `actorId`, for a bot's run `agentName`, and its `panel.helper`
 * @returns {T[]}
 */
function oneEach(rows) {
  /** @type {Map<string, T>} */
  const kept = new Map();
  for (const row of rows) {
    const scope = /** @type {{ runId: string, actorId: string, agentName?: string | null, panel?: { helper?: { ended: number | null } } | null }} */ (
      /** @type {unknown} */ (row)
    );
    const key = scope.agentName ? `agent:${scope.actorId}` : `run:${scope.runId}`;
    const held = /** @type {{ panel?: { helper?: { ended: number | null } } | null } | undefined} */ (/** @type {unknown} */ (kept.get(key)));
    const working = (one) => one?.panel?.helper?.ended === null;
    if (held === undefined || working(scope) || !working(held)) {
      kept.set(key, row);
    }
  }
  return [...kept.values()];
}

/** How the helpers of a group stand, from their statuses: "2 working · 1 done". The line over a phone's composer says it
 * of the run's helpers too (item 297). */
export function flockState(statuses) {
  return FLOCK_WORDS.map(([word, kinds]) => ({ word, count: statuses.filter((status) => kinds.includes(status)).length }))
    .filter(({ count }) => count > 0)
    .map(({ word, count }) => t(word, { count }))
    .join(" · ");
}

// A turn of the agent opens with its still face (item 103). A live one is drawn as the message it becomes (item 274):
// `drawn` holds the lines each of its blocks was drawn from, `read` the blocks its words were last read as (read on from
// there as words come, `readGrowing`), `queued` is set while a draw waits for the next frame and `ended` once the
// message is in or the step is asked again.
function newBubble(scope, step, live) {
  // The first of the agent's lines after someone else spoke (you, its helpers, its agents) wears its face, as a chat
  // shows who speaks (item 859, the owner's ask; item 374 kept the face for the answer alone); the lines that follow it
  // line up with its words. The steps, the thoughts and the notes between them are not someone speaking.
  const body = el("div", { class: live ? "prose stream" : "" });
  const face = speaksFirst(scope.container) ? el("span", { class: "turn-face" }, actorFace(scope.actorId, "idle", null)) : null;
  const node = el("div", { class: live ? "bubble live say" : "bubble say", role: "article", "aria-label": "Dot" }, face, body);
  scope.container.append(node);
  const caret = el("span", { class: "stream-caret", "aria-hidden": "true" });
  return { node, body, step, text: "", drawn: [], read: null, caret, queued: false, ended: false };
}

/**
 * Whether the agent's line `node` is an update on the way to its calls or its message (item 1131), `live` while its
 * words still stream. A screen reader hears an update apart from the answer (whose article is named Answer): the kind
 * comes from the events, never from the words. The article keeps its speaker's name first.
 */
function sayKind(node, progress, live) {
  node.className = ["bubble", live ? "live" : "", "say", progress ? "say-progress" : ""].filter((name) => name !== "").join(" ");
  // Words that may be the answer stream in sight (item 1166) only while they stream: their step's end says what
  // they are.
  if (!live) {
    node.removeAttribute("data-either");
  }
  const speaker = node.dataset.speaker ?? node.getAttribute("aria-label") ?? "";
  node.dataset.speaker = speaker;
  node.setAttribute("aria-label", progress ? t("outcome.updateOf", { speaker }) : speaker);
}

// What stands between two of the agent's lines without anyone else speaking: its steps, thoughts and notes, and what
// it asks or shows on the way (a card, a hand-off to an agent, a page, a restart).
// Dot's first words (item 2018) come before the run's own and leave its first message its speaker's name.
const NOT_SPEAKING = ".step-run, .note, .approval, .agent-handoff, .shown-page, details.restart, .say-first";

/** Whether a line of the agent's put at the end of `container` is the first since someone else spoke. */
function speaksFirst(container) {
  for (let at = container.lastElementChild; at !== null; at = at.previousElementSibling) {
    if (at.matches(".bubble.say:not(.say-first)")) {
      return false;
    }
    if (!at.matches(NOT_SPEAKING)) {
      return true;
    }
  }
  return true;
}

// What holds the last line of a message: a list's last item, a table's last cell, a quote's last block.
const LINE_HOLDERS = new Set(["UL", "OL", "TABLE", "THEAD", "TBODY", "TR", "BLOCKQUOTE"]);
// What an item of a list holds that has a last line of its own: a list inside it, a quote, a box of code, a paragraph.
const ITEM_BLOCKS = "ul, ol, blockquote, .code-block, p";

/** The element the last line of `node` (a `div.prose`) ends in: its last block, or the last item, cell or block in it. */
function lastLine(node) {
  let at = node.lastElementChild ?? node;
  for (;;) {
    // A block of code is drawn in its own box with its head (items 439 and 537): the caret is in the code, not after it.
    if (at.classList.contains("code-block")) {
      at = at.lastElementChild ?? at;
      break;
    }
    // A table is in a box with its head, and scrolls in a holder of its own: the caret is in its last cell.
    if (at.classList.contains("prose-table")) {
      at = at.querySelector("table") ?? at;
      continue;
    }
    const inner = at.lastElementChild;
    if (inner === null || !(LINE_HOLDERS.has(at.tagName) || (at.tagName === "LI" && inner.matches(ITEM_BLOCKS)))) {
      break;
    }
    at = inner;
  }
  return at.tagName === "HR" ? node : at;
}

/**
 * The live message `live` drawn as it stands, formatted as the message will stay once it ends, with the caret at the
 * end of its last line (item 274). It is drawn at most once a frame however fast the model writes, and a block read
 * from the same lines as at the draw before stays as it was drawn: a draw changes the block being written and what
 * follows it alone. The message that ends it is drawn the same, so its end moves nothing on the page.
 */
function drawLive(live) {
  live.queued = false;
  if (live.ended) {
    return;
  }
  live.read = readGrowing(live.read, live.text);
  const blocks = live.read.blocks;
  let kept = 0;
  while (kept < live.drawn.length && kept < blocks.length && live.drawn[kept] === blocks[kept].source) {
    kept += 1;
  }
  live.caret.remove();
  for (const stale of [...live.body.children].slice(kept)) {
    stale.remove();
  }
  live.body.append(...blocks.slice(kept).map((sourced) => blockNode(sourced.block)));
  live.drawn = blocks.map((sourced) => sourced.source);
  lastLine(live.body).append(live.caret);
}

/** Draw a step's live message: as `drawLive`, and a message whose model has sent only spaces so far is marked blank
 * (item 1091), which run.css keeps out of sight. */
function drawStreaming(live) {
  drawLive(live);
  live.node.toggleAttribute("data-blank", live.drawn.length === 0);
}

// How a call of the step a resumed run was in ended (agent/resume.py).
const CALL_ENDS = {
  succeeded: t("timeline.callFinished"),
  failed: t("timeline.callFailed"),
  cut_off: t("timeline.callCutOff"),
  not_started: t("timeline.callNotStarted"),
};
// Why a schedule's replay stopped (agent/job_replay.py `StopReason`), each a key of the line's fold.
const REPLAY_STOPS = {
  not_found: "timeline.jobReplayNotFound",
  refused: "timeline.jobReplayRefused",
  flagged: "timeline.jobReplayFlagged",
  failed: "timeline.jobReplayFailed",
};

// What cut off the run that a resumed run goes on from (agent/resume.py `CutOff`): the resumed run's line, each a
// whole sentence ("Resumed this turn after Dot restarted"), and in full.
const CUT_OFFS = {
  daemon_restarted: { after: t("timeline.resumedAfterRestart"), how: t("timeline.cutRestartHow") },
  daemon_shutdown: { after: t("timeline.resumedAfterShutdown"), how: t("timeline.cutShutdownHow") },
  process_ended: { after: t("timeline.resumedAfterProcessEnded"), how: t("timeline.cutProcessEndedHow") },
  process_died: { after: t("timeline.resumedAfterProcessDied"), how: t("timeline.cutProcessDiedHow") },
  blocked: { after: t("timeline.resumedAfterBlocked"), how: t("timeline.cutBlockedHow") },
  failed: { after: t("timeline.resumedAfterFailed"), how: t("timeline.cutFailedHow") },
  continued: { after: t("timeline.resumedAfterContinued"), how: t("timeline.cutContinuedHow") },
};
// Why a schedule's task was tried once more (scheduler/recovery.py `RetryWhy`).
const RETRY_WHYS = {
  cut_off: t("timeline.retriedCutOff"),
  passing_error: t("timeline.retriedPassing"),
  stalled: t("timeline.retriedStalled"),
  plan_limit: t("timeline.retriedPlanLimit"),
};

/** One call of the step a resumed run was in, as "what it did: how it ended". */
function callEnd(call) {
  const end = `${toolWords(call.tool)}: ${CALL_ENDS[call.end] ?? call.end}`;
  return call.end === "cut_off" && !call.repeatable ? t("timeline.callMayHaveChanged", { end }) : end;
}

/** What a run spent of each of its limits that is set (agent/limits.py), e.g. "61.2 of 60 minutes and 512k of 500k tokens". */
function limitSpent(data) {
  const minutes = data.max_minutes > 0 ? t("timeline.limitMinutes", { spent: (data.seconds / 60).toFixed(1), max: data.max_minutes }) : "";
  const usage = data.max_tokens > 0 ? t("timeline.limitUsage", { spent: compact(data.tokens), max: compact(data.max_tokens) }) : "";
  return minutes !== "" && usage !== "" ? t("timeline.limitBoth", { minutes, usage }) : `${minutes}${usage}`;
}

/** The one line a live group shows for the call that ran last, in its row's words (item 402): the tool's name goes
 * before them for any call but a command, whose mark says what it is, and alone for a call that names nothing. */
function describeCall(tool, args) {
  const detail = describeArguments(args);
  if (detail === "") {
    return clip(toolWords(tool), LATEST_CHARS);
  }
  return clip(callKind(tool) === "command" ? detail : `${toolWords(tool)} · ${detail}`, LATEST_CHARS);
}

/** The line a compaction leaves in the conversation (item 312): "Context compacted", and the size of the context
 * before and after it where the event says them (an event of before item 312 does not). */
function compactionLine(data) {
  const sized = typeof data.tokens_before === "number" && typeof data.tokens_after === "number";
  const text = sized ? t("timeline.compactedSized", { before: compact(data.tokens_before), after: compact(data.tokens_after) }) : t("timeline.compacted");
  return el("div", { class: "compaction-line" }, icon("minimize"), el("span", null, text));
}

/**
 * The line a change of the memory leaves in the conversation (item 313, after Grok's "Updated memory"): what changed and
 * the first words of the note. The line of a saved or changed note opens it in Settings › Memory; a removed note is gone.
 */
function memoryLine(note) {
  const parts = [icon("database"), el("span", { class: "memory-change" }, MEMORY_CHANGES[note.change])];
  if (note.words.trim() !== "") {
    parts.push(el("span", { class: "memory-words" }, `“${clip(note.words, MEMORY_WORDS_CHARS)}”`));
  }
  return note.change === "Forgot"
    ? el("div", { class: "note memory-line" }, ...parts)
    : el("a", { class: "note memory-line", href: `#/settings/memory?note=${encodeURIComponent(note.id)}` }, ...parts);
}

/**
 * The group of helpers that follow one another (item 245): a head with their faces,
 * how many they are and how they stand, the time from the first one's start to the last one's end and a chevron that
 * folds their rows away. It is open from the start.
 */
function buildFlock() {
  const faces = el("span", { class: "helpers-faces", "aria-hidden": "true" });
  const title = el("span", { class: "helpers-title" });
  const state = el("span", { class: "helpers-state" });
  const time = el("span", { class: "helpers-time" });
  const main = el("span", { class: "helpers-main" }, title, state);
  const head = el("summary", { class: "helpers-head" }, faces, main, time, el("span", { class: "chev" }, icon("chevron")));
  // How the group works, said while a subagent works: side by side, the chat waits, each answer comes back (the way a
  // developer tool says it); it goes once none works.
  const how = el("p", { class: "helpers-how" }, t("timeline.flockHow"));
  const body = el("div", { class: "helpers-body" }, how);
  const node = el("details", { class: "helpers", open: true }, head, body);
  return { node, body, faces, title, state, time };
}

/**
 * The timeline of the run `rootRunId`, which was created at `startedAt` (seconds). `push(record)` takes events in order,
 * `settle(runs, now)` the records of its delegated runs, `knows(runId)` says whether a run has its place in it,
 * `helper(runId)` gives what its row keeps of a delegated run (see helperCard; null for a run without a row),
 * `helperStatuses()` the statuses of the delegated runs, `helperReleased()` those of them the run stopped waiting for,
 * `rootOpenCalls()` the run's own calls that have no result yet (`{ tool, args }`), and `draft(record)` paints a draft's card as the draft now
 * stands (item 314: one answered after the run's stream ended). `revealing()` says whether an answer that arrives now
 * ends a run under the reader's eyes, to be read aloud when Settings › General says so, rather than one read again; the
 * callbacks tell the page about what the timeline cannot show by itself: `onGrow()` after every event, `onPlan(steps, targets)`,
 * `onStats({ step, input, output })` after every model turn and every side call of the run (`step` 0: a compaction, a
 * review, a description of images), `onScaffold({ contextTokens, summariseAt })` for the run's
 * scaffold event (its context and the prompt past which the run summarizes), `onSetup({ kind, short, iconName, text, tone })` for each line of how the run was set up (item 365; the
 * conversation keeps none), `onCalls({ calls, failed })` after every tool call of the run, `onCompacted({ count, flagged })` after
 * every compaction of the run (item 260; the conversation shows a quiet line where it happened, item 312; `flagged`
 * counts the checks that found a section missing or a name the conversation never had),
 * `onRunStatus({ status, model, endedAt })` (`endedAt` is null until the run is over; `endReason` comes with its end), `onAnswer(node, { status, needs })` when
 * the answer is on the page, with how the run ended as the answer says it (`outcomeOf`) and what it needs from the owner, `onImage(name)` for every screenshot a tool returned and `onBrowserStep()` for the root run's
 * browser tool call (Dot's computer starts its view on it). `onGoalFiles(files)` takes the files that came
 * with the run's goal, to show them under it, and `onGoalPicks(picks)` what the owner picked for it in the composer
 * (item 318); null where the page shows no goal, and they stand in the timeline. `reactions` are the page's reactions of
 * the chat (reactions.js), whose button and chips stand in the foot of each message of the run's own, its answer and what
 * it said in its steps (item 586); null where the timeline shows none. `onReactionHold(held)` says that the owner holds
 * the run with a ✋, which waits for what they write next, or that the hold is over. `onAsk(node)` takes a card that waits
 * for the owner's answer once it stands in its place, and `onAnswered(node)` gives it back to that place once it is
 * answered (item 973: the page holds it at the composer's place meanwhile). `branchOf(runId)` gives what starts a new chat
 * from the finished answer of the page's own run (item 2862), or null where it cannot.
 */
export function createTimeline({ chat = null, rootRunId, actorId, startedAt, revealing, onGrow, onPlan, onStats, onScaffold, onSetup, onCalls, onTool, onMemory, onCompacted, onRunStatus, onAnswer, onImage, onQuestionLeft, onHeld, onBrowserStep, onGoalFiles, onGoalPicks, onUseHere, actor, onAsk, onAnswered, onDotReaction = (/** @type {string} */ _reaction) => undefined, reactions = null, onReactionHold = (/** @type {boolean} */ _held) => undefined, branchOf = (/** @type {string} */ _runId) => null }) {
  const element = el("div", { class: "timeline" });
  const steps = stepGroups(!foldSteps());
  // The timeline says once it holds a group of steps or a thought (`data-steps`), for run.css to show the way to the
  // steps by: a `:has()` over the conversation there cost every change of the page a style pass (item 2202).
  function markSteps() {
    element.dataset.steps = "";
  }
  // The sizes of a compaction stay out of the conversation until this is pressed; the record is still in the page, so
  // nothing is thrown away. It shows once the page holds such a record, of this run or of an earlier turn
  // (`.chat-internal` and `data-internal`, app.css), and says the state the page is in, which outlives a timeline.
  const shown = document.documentElement.dataset.chatDetails === "on";
  const internals = el(
    "button",
    { class: "chat-details-toggle", type: "button", "aria-pressed": String(shown) },
    t(shown ? "timeline.hideInternals" : "timeline.showInternals"),
  );
  internals.addEventListener("click", () => {
    const on = document.documentElement.dataset.chatDetails !== "on";
    if (on) {
      document.documentElement.dataset.chatDetails = "on";
    } else {
      delete document.documentElement.dataset.chatDetails;
    }
    internals.setAttribute("aria-pressed", String(on));
    setText(internals, t(on ? "timeline.hideInternals" : "timeline.showInternals"));
  });
  element.append(internals);
  // The card a delegated run's row shows when the pointer rests on it or the focus comes to it (item 226).
  const card = helperCard(element);
  const scopes = new Map();
  const cards = new Map();
  // The choice cards of questions the run left and went on without (item 2457), by approval id, folded once decided.
  const choiceCards = new Map();
  // The scopes of the delegated runs that have not ended: their rows count their time on (`tick`).
  const liveChildren = new Set();
  // The delegated runs the run stopped waiting for (item 1351): they work on in the background.
  const released = new Set();
  // The "<Bot> failed" and "<Bot> was stopped" lines of the agents' runs, by run id, and the work orders' attempts whose
  // report came back (item 2588): the report says who did which order and how it ended, so the attempt's run has no line
  // of its own beside it, whichever of the two came first.
  /** @type {Map<string, Element>} */
  const endedRows = new Map();
  /** @type {Set<string>} */
  const reportedAttempts = new Set();
  // The calls of the run's own that have no result yet, by call id (`rootOpenCalls`): whether it only waits on helpers.
  const rootOpen = new Map();
  const totals = { calls: 0, failed: 0 };
  // The results of `generate_image` of the run and of the runs it delegated to: the strip under its answer (item 2432).
  const pictureResults = [];
  // The cards of the drafts the runs wrote, by draft id, in the order they came (item 314): a decision repaints its card
  // wherever it is; while two or more wait, a bar after the last of them sends the ticked ones together.
  const drafts = new Map();
  const draftBar = draftsBar(() => [...drafts.values()]);
  // The first draft of each run's scope, or the row its drafts stand in (item 2328).
  /** @type {WeakMap<object, Element>} */
  const firstDrafts = new WeakMap();

  // `began` is when the run started.
  function makeScope({ runId, actorId: scopeActor, container, panel, parent, began }) {
    return {
      runId,
      actorId: scopeActor,
      container,
      panel,
      parent,
      began,
      calls: new Map(),
      finishing: new Map(),
      group: null,
      // The group that holds the calls of the model turn under way, open or ended by the rows of the helpers it started.
      turnRun: null,
      // Whether the newest step wrote words, which tell its calls: no line of a call is drawn beside them (item 1976).
      said: false,
      // Whether the run said words of its own drawn as a message, which Dot's first words gave way to (item 2573).
      spoke: false,
      live: null,
      // The block of the latest step's thinking (item 246; see startThought).
      thought: null,
      // The messages of the scope's turn, each with its words: an answer that repeats one of them leaves it out.
      replies: [],
      touched: false,
      // The agent the scope's run is of, by its name, or null (item 668).
      agentName: null,
      // How many helpers that are no agent the scope's run started: the next is named after them (item 669).
      helpers: 0,
      // The cards that wait for the reader's answer in this scope and the delegated runs inside it.
      asking: 0,
      // While the run waits for its model to be reached again: the note that says so and the attempts it counts.
      unreachable: null,
      // The line of the policy's last question or hand-off, which the card that comes next takes along (item 434).
      policyLine: null,
      // The helpers whose rows follow one another at the end of the scope (item 245): `members` (their scopes),
      // `anchor` (the last element they make up) and `group` (null while there is only one).
      flock: null,
    };
  }

  scopes.set(rootRunId, makeScope({ runId: rootRunId, actorId, container: element, panel: null, parent: null, began: startedAt }));

  function endSteps(scope) {
    scope.group = null;
  }

  /** The page's own run says words of its own drawn as a message (item 2573): Dot's first words ("Looking into it…")
   * held their place, and go, so one message of Dot's answers yours; none come back after them. */
  function giveWayToWords(scope) {
    if (scope.runId !== rootRunId) {
      return;
    }
    scope.spoke = true;
    scope.container.querySelector(":scope > .say-first")?.remove();
  }

  /** The desktop batch of `scope` at work, whose step waits for the owner to step away (item 1890), or null: a run
   * has one at a time (desktop_act runs alone), the newest of its calls that has not come back. */
  function awayCall(scope) {
    const open = [...scope.calls.values()].filter((entry) => entry.tool === DESKTOP_ACT_TOOL && entry.row.pending());
    return open.at(-1) ?? null;
  }

  /** Put something the reader must see at the end of the scope. It ends the group before it, so it never hides in a fold. */
  function place(scope, node, _ts) {
    endSteps(scope);
    scope.container.append(node);
  }

  /** The one note that stands for a wait for the run's model (item 158), placed at `ts` when the wait begins. */
  function waitNote(scope, ts) {
    if (scope.unreachable === null) {
      const text = el("span", null);
      place(scope, el("div", { class: "note warn" }, icon("clock"), text), ts);
      scope.unreachable = { text, tries: 0 };
    }
    return scope.unreachable;
  }

  /**
   * Put the row of the delegated run of `scope` at the end of its parent's scope, as `place` does. Rows that follow one
   * another gather in one group (item 245): the second one makes it and takes the first one in.
   */
  function placeHelper(scope, ts) {
    const parent = scope.parent;
    endSteps(parent);
    const flock = parent.flock;
    if (flock !== null && parent.container.lastElementChild === flock.anchor) {
      if (flock.group === null) {
        flock.group = buildFlock();
        flock.anchor.replaceWith(flock.group.node);
        flock.group.body.append(flock.anchor);
        flock.anchor = flock.group.node;
      }
      flock.group.body.append(scope.panel.node);
      flock.members.push(scope);
      paintFaces(flock);
    } else {
      parent.container.append(scope.panel.node);
      parent.flock = { members: [scope], anchor: scope.panel.node, group: null };
    }
    scope.panel.flock = parent.flock;
    paintFlock(parent.flock, ts);
  }

  /** The faces in the head of a group of helpers: the first ones', the rest counted, a bot that was sent work twice
   * once (item 2259). */
  function paintFaces(flock) {
    const members = oneEach(flock.members);
    const faces = members.slice(0, FLOCK_FACES).map((member) => actorFace(member.actorId, "idle", null));
    const more = members.length - FLOCK_FACES;
    flock.group.faces.replaceChildren(...faces, ...(more > 0 ? [el("span", { class: "helpers-more" }, `+${more}`)] : []));
  }

  /** The head of a group of helpers as it stands at `now` (seconds): how many they are, how they stand, and the time from
   * the first one's start to the last one's end, which counts on while one works. */
  function paintFlock(flock, now) {
    if (flock.group === null) {
      return;
    }
    const helpers = flock.members.map((member) => member.panel.helper);
    const live = helpers.some((memberHelper) => memberHelper.ended === null);
    const began = Math.min(...helpers.map((memberHelper) => memberHelper.began));
    const ended = live ? now : Math.max(...helpers.map((memberHelper) => memberHelper.ended));
    // A bot sent work again is the same helper, as its newest run stands (item 2259): three bots, not 13 helpers.
    const each = oneEach(flock.members).map((member) => member.panel.helper);
    setText(flock.group.title, tCount(each.length, "timeline.helperOne", "timeline.helperMany"));
    setText(flock.group.state, flockState(each.map((memberHelper) => memberHelper.status)));
    flock.group.state.classList.toggle("bad", !live && helpers.some((memberHelper) => memberHelper.status === "failed"));
    flock.group.node.toggleAttribute("data-live", live);
    setText(flock.group.time, duration(Math.max(ended - began, 0)));
  }

  /**
   * A live message that loses its place before its step's end reaches it (item 660): another step's words open a
   * message of their own, a step's end comes for another step, or the run ends. It ends as a step's end ends it: drawn
   * whole without its caret and counted among the replies (an empty one goes), so it never keeps a caret on the page
   * and an answer that repeats it leaves it out. OpenCode's run once sent a step's held tail under the next step's
   * number, which did all of this; item 660 fixed that there, and this is the net behind it.
   */
  function settleLive(scope, live) {
    live.ended = true;
    if (live.text.trim() === "") {
      live.node.remove();
      return;
    }
    // An update stays one (sayKind): only its step's end says it was the message, and words that may have been it
    // fold with the steps until then.
    live.node.classList.remove("live");
    live.node.removeAttribute("data-either");
    const body = prose(live.text);
    live.body.replaceWith(body);
    // Its step's end may still come for it: it is drawn there again (the assistant handler), not in a second message.
    scope.replies.push({ node: live.node, text: live.text, step: live.step, body });
  }

  /** The run is over: the message it still holds open ends with it (settleLive). */
  function closeLive(scope) {
    const live = scope.live;
    scope.live = null;
    if (live !== null) {
      settleLive(scope, live);
    }
  }

  /**
   * A turn that ends with a plain reply has that text twice: as its last message and as the result of the run. The result
   * is shown as the answer, so every message that repeats it goes, as an earlier turn leaves them out (history.js), also
   * when a step came after it: a task run told to finish (the loop's note on a reply without a tool) thinks once more and
   * calls finish with the same words (item 460), or with its first line reworded (item 567).
   */
  function dropRepeatedReply(scope, result, restated) {
    // The replies the loop knows the answer restates (item 620): the finish followed them and nothing else, and wrote
    // them again, often every line reworded, which the comparison of words cannot tell.
    const restatedSteps = new Set(restated);
    const repeated = scope.replies.filter((reply) => restatedSteps.has(reply.step) || repeatsAnswer(reply.text, result));
    scope.replies = [];
    for (const reply of repeated) {
      reply.node.remove();
    }
    return repeated.length > 0;
  }

  function settleSteps(scope) {
    endSteps(scope);
    endThought(scope);
    for (const { row } of scope.calls.values()) row.settle();
  }

  function stepRun(scope) {
    if (scope.group === null || scope.group !== scope.container.lastElementChild) {
      scope.group = el("div", { class: "step-run" });
      scope.turnRun = scope.group;
      scope.container.append(scope.group);
      markSteps();
    }
    return scope.group;
  }

  /**
   * The group a tool call of `scope` goes in, and the line of the decision on it: the open group, else the group of its
   * model turn when the rows of the helpers that turn started stand last in the scope, else a new one. A turn's helpers
   * run a few at a time (`[agent] parallel_tools`): the call of one that starts once another ended stays with the calls
   * of its turn, so its row joins the group of its turn's helpers (item 285).
   */
  function callRun(scope) {
    const turn = scope.turnRun;
    if (scope.group === null && turn !== null && scope.flock !== null && scope.container.lastElementChild === scope.flock.anchor) {
      return turn;
    }
    return stepRun(scope);
  }

  /** A delegated run asks the reader something (item 123): its row opens, and so do the rows it sits in and their
   * groups (item 245), so the card is in sight, its steps in the page with it (item 767). */
  function reveal(scope) {
    for (let at = scope; at.panel !== null; at = at.parent) {
      at.asking += 1;
      // "Messages only" hides a helper's row unless it asks (run.css, item 2128).
      at.panel.node.dataset.asking = "";
      at.panel.showSteps();
      at.panel.node.open = true;
      if (at.panel.flock.group !== null) {
        at.panel.flock.group.node.open = true;
      }
    }
  }

  /** The reader answered: a row with nothing left inside it that waits for them folds again, unless they opened or
   * closed it by hand. */
  function unreveal(scope) {
    for (let at = scope; at.panel !== null; at = at.parent) {
      // Floored at 0: a question closed twice (by its card and by its helper's end) leaves no row marked as asking.
      at.asking = Math.max(0, at.asking - 1);
      if (at.asking === 0) {
        delete at.panel.node.dataset.asking;
      }
      if (at.asking === 0 && !at.touched) {
        at.panel.node.open = false;
      }
    }
  }

  // The compactions of the run so far, and those whose check flagged something (item 260).
  const compactions = { count: 0, flagged: 0 };

  /** Put a line at the end of the scope, as `place` does, and return it. */
  function note(scope, ts, iconName, text, tone, details = "") {
    const line = el("div", { class: tone === "" ? "note" : `note ${tone}` }, icon(iconName), el("span", null, text, detailsFold(details)));
    place(scope, line, ts);
    return line;
  }

  /**
   * A line of how the run was set up (item 365): the side panel lists it under Set up (`onSetup`), and the
   * conversation keeps none, so a line that comes mid-run splits no stretch of work. `kind` and `short` are what it
   * adds to that section's head ("words" for a notes' or skills' search by words alone, whose parts are said once).
   * A delegated run's lines are on its own page.
   */
  function setupLine(scope, kind, short, iconName, text, tone, details = "") {
    if (scope.runId === rootRunId) {
      onSetup({ kind, short, iconName, text, tone, details });
    }
  }

  function childScope(runId, data, ts) {
    const parent = scopes.get(data.parent_run_id) ?? scopes.get(rootRunId);
    // The row names the run (item 669): an agent by its name, any other helper by its place among its parent's.
    const agentName = typeof data.agent_name === "string" && data.agent_name !== "" ? data.agent_name : null;
    if (agentName === null) {
      parent.helpers += 1;
    }
    const name = agentName ?? t("timeline.helperNamed", { number: parent.helpers });
    // A run of an agent (item 87, a message to it) wears the agent's face; any other delegated run its own.
    const face = actorFace(data.agent_id ?? runId, "working", null);
    const status = el("span", { role: "img" });
    paintRing(status, "running");
    // The mode and, once it starts, the model of the delegated run: for a screen reader; the row shows none of it.
    const meta = el("span", { class: "visually-hidden" }, data.mode ?? "task");
    // The last line of the delegated run: its step and tool, then how it ended and how many steps it took.
    const progress = el("span", { class: "child-last small muted meta-facts child-progress" }, el("span", null, STARTING));
    const time = el("span", { class: "child-time" });
    const word = el("span", { class: "child-word" });
    paintWord(word, "running");
    const open = el(
      "a",
      { class: "child-open", href: `#/runs/${runId}`, title: t("timeline.helperPage"), "aria-label": t("timeline.helperTask") },
      icon("external"),
    );
    open.addEventListener("click", (event) => event.stopPropagation());
    const inner = el("div", { class: "timeline" });
    // One row (item 82): the face with its state at the corner, the goal over the last line, the time it has taken,
    // the way to its page and the chevron; opened, the run's steps hang under it. It starts closed (item 123).
    const summary = el(
      "summary",
      { class: "child-row" },
      el("span", { class: "child-face" }, face, status),
      el("span", { class: "visually-hidden" }, t("timeline.helperLabel")),
      el(
        "span",
        { class: "child-main" },
        // The job is the title; an agent's name stands before it, a numbered subagent's stays for a screen reader.
        el(
          "span",
          { class: "child-title" },
          el("span", { class: agentName === null ? "child-name visually-hidden" : "child-name" }, name),
          " ",
          el("span", { class: "child-goal" }, clip(shortPaths(data.goal ?? ""), GOAL_CHARS)),
        ),
        progress,
      ),
      meta,
      el("span", { class: "child-state" }, word, time),
      open,
      el("span", { class: "chev" }, icon("chevron")),
    );
    const node = el("details", { class: "child" }, summary);
    // The run's steps are drawn into `inner` from the start, and `inner` joins the row the first time it opens (item
    // 767): until then they are kept out of the page, which spends nothing on them, so a chat whose helpers took
    // hundreds of steps opens light. Once in, they stay. A click on the summary (a key on it is one) comes before the
    // browser opens the row, so they are in the frame that shows it open; `reveal` puts them in before it opens the
    // row, and a row opened any other way takes them in at its toggle.
    const showSteps = () => {
      if (inner.parentNode === null) {
        node.append(inner);
      }
    };
    summary.addEventListener("click", () => {
      scope.touched = true;
      showSteps();
    });
    node.addEventListener("toggle", () => {
      if (node.open) {
        showSteps();
      }
    });
    // What the row's card tells of the delegated run, kept up to date by its events (see helperCard).
    const helper = {
      goal: data.goal ?? "",
      model: data.model ?? null,
      effort: data.effort ?? null,
      speed: data.speed ?? "standard",
      status: "running",
      began: ts,
      ended: null,
      action: null,
      words: null,
      calls: 0,
    };
    card.attach(summary, helper, () => actorFace(data.agent_id ?? runId, faceState(helper.status), null));
    // `line`: the facts its last line shows (see paintChild); `showSteps()` puts the run's steps in the row.
    const panel = { node, face, status, word, meta, progress, line: STARTING, time, steps: 0, helper, flock: null, showSteps };
    const scope = makeScope({ runId, actorId: data.agent_id ?? runId, container: inner, panel, parent, began: ts });
    // The agent the run is of, by its name (item 668): its answer stands in the parent's conversation as its message.
    scope.agentName = agentName;
    scopes.set(runId, scope);
    liveChildren.add(scope);
    placeHelper(scope, ts);
    return scope;
  }

  /**
   * That a bot's run ended other than done, as one line in the conversation that handed it the part (item 2719): the
   * helper's row is no line of the chat, and a failed or stopped run has no answer of its own to show, so without this
   * the chat would never say it. "<Bot> failed" or "<Bot> was stopped"; the run's page has the rest. A work order's
   * attempt that its report tells has no line beside the report.
   */
  function agentEnded(scope, child, status, ts) {
    if (reportedAttempts.has(child.runId)) {
      return;
    }
    const failed = status === "failed";
    const line = note(scope, ts, failed ? "alert" : "stop", t(failed ? "timeline.botFailed" : "timeline.botStopped", { name: child.agentName }), failed ? "bad" : "");
    line.dataset.agentEnded = status;
    endedRows.set(child.runId, line);
  }

  /** The row of a delegated run as it stands at `ts`: its last line as facts, drawn again only when they changed (item
   * 310), and the time it has taken. */
  function paintChild(scope, ts, facts) {
    const line = facts.join("\n");
    if (scope.panel.line !== line) {
      scope.panel.line = line;
      scope.panel.progress.replaceChildren(...facts.map((fact) => el("span", null, fact)));
    }
    setText(scope.panel.time, duration(Math.max(ts - scope.began, 0)));
  }

  /** Whether `scope` is a delegated run whose row shows it at work: an event of a run its record says has ended (the
   * store's, put over a replay, item 734) paints neither its line nor its state. */
  function atWork(scope) {
    return scope.panel !== null && liveChildren.has(scope);
  }

  /** The row of the delegated run of `scope` shows that the run ended with `status` at `ts` after `stepCount` steps,
   * its answer `result`. */
  function endChild(scope, status, stepCount, ts, result) {
    Object.assign(scope.panel.helper, { status, ended: ts, calls: 0 });
    paintRing(scope.panel.status, status);
    paintWord(scope.panel.word, status);
    scope.panel.face.setAttribute("data-state", faceState(status));
    scope.panel.face.classList.add("ended");
    // Its last line is the start of its answer (item 245), after how it ended unless it is done;
    // a run with no answer says how it ended and in how many steps.
    const answer = clip(plainLine(result), PREVIEW_CHARS);
    const said = STATUS_WORDS[status] ?? status;
    const facts = answer === "" ? [said, tCount(stepCount, "timeline.stepOne", "timeline.stepMany")] : status === "done" ? [answer] : [said, answer];
    scope.panel.node.dataset.ended = status;
    paintChild(scope, ts, facts);
    liveChildren.delete(scope);
    paintFlock(scope.panel.flock, ts);
    // Whatever it asked is moot now: a row the reader never opened or closed by hand is closed again.
    if (!scope.touched) {
      scope.panel.node.open = false;
    }
  }

  /**
   * The rows of the delegated runs as the store has them at `now` (seconds), from `runs`, their records (the `children`
   * of the run's detail), for what the page did not read of their events: a run with no row gets one, the row of a
   * run that ended shows how it ended, and the row of a run at work counts the steps the store counts, so the
   * conversation says what the sidebar says (item 285). Until item 197, the end of a stopped run was stored before the
   * ends of the runs it delegated, and the page reads the events of a run up to its own end.
   */
  function settle(runs, now) {
    for (const run of runs) {
      const known = scopes.get(run.id);
      const scope =
        known ??
        childScope(
          run.id,
          { goal: run.goal, parent_run_id: run.parent_run_id, agent_id: run.agent_id, mode: run.mode, model: run.model, effort: run.effort, speed: run.speed },
          run.created_at,
        );
      if (!liveChildren.has(scope)) {
        continue;
      }
      if (run.finished_at !== null) {
        settleSteps(scope);
        endChild(scope, run.status, run.steps, run.finished_at, run.result);
      } else if (run.steps > scope.panel.steps) {
        scope.panel.steps = run.steps;
        scope.panel.node.dataset.steps = String(run.steps);
        // A step the page saw the call of is said by what it does; one it did not read, by its number.
        paintChild(scope, now, [scope.panel.helper.words ?? t("timeline.stepAt", { step: run.steps })]);
      }
    }
  }

  /** The row of every delegated run that has not ended says how long it has worked at `now` (seconds): the page calls
   * this every second while the run works, so a folded row's time counts on between the events of its run (item 123),
   * and as an event comes. The card a row shows follows (item 226), and so does the head of the group the row is in
   * (item 245). What reads the same as before is not written again (item 310): the page calls this on every event of
   * the run and its helpers. */
  function tick(now) {
    const flocks = new Set();
    for (const scope of liveChildren) {
      setText(scope.panel.time, duration(Math.max(now - scope.began, 0)));
      flocks.add(scope.panel.flock);
    }
    for (const flock of flocks) {
      paintFlock(flock, now);
    }
    card.refresh(now);
  }

  function startThought(scope, step) {
    endThought(scope);
    const row = thoughtRow(THINKING);
    row.node.dataset.live = "true";
    stepRun(scope).append(row.node);
    scope.thought = { ...row, step, live: true, settled: false };
    return scope.thought;
  }

  /** The block of step `step`'s thinking, which grows by `piece` as the model streams it. A step that thinks again
   * after it wrote goes on in the same block. */
  function growThought(scope, step, piece) {
    let thought = scope.thought;
    if (thought === null || thought.step !== step || thought.settled) {
      thought = startThought(scope, step);
    } else if (!thought.live) {
      thought.live = true;
      thought.node.dataset.live = "true";
      thought.label.textContent = THINKING;
    }
    // One text node takes every piece (a node a piece left thousands in a long thought).
    const words = thought.text.lastChild;
    if (words instanceof Text) {
      words.appendData(piece);
    } else {
      thought.text.append(piece);
    }
  }

  /** The model is done thinking: its block says "Thought", folded or open as the reader left it. */
  function endThought(scope) {
    const thought = scope.thought;
    if (thought?.live) {
      thought.live = false;
      thought.node.dataset.live = "false";
      thought.label.textContent = t("timeline.thought");
    }
  }

  /** The step is asked again from its start: what it thought goes with what it wrote. */
  function dropThought(scope, step) {
    const thought = scope.thought;
    if (thought !== null && thought.step === step && !thought.settled) {
      const stretch = thought.node.parentElement;
      thought.node.remove();
      if (stretch?.childElementCount === 0) stretch.remove();
      scope.thought = null;
    }
  }

  /** The step's `assistant` event: the thinking it keeps, its secrets masked (agent/loop.py), stands for what streamed;
   * on a page that reads the run's events afterwards it makes the block. Events stored before item 246 keep none. */
  function settleThought(scope, data) {
    const kept = typeof data.thinking === "string" ? data.thinking : "";
    const current = scope.thought !== null && scope.thought.step === data.step && !scope.thought.settled ? scope.thought : null;
    if (current === null && kept === "") {
      return;
    }
    const thought = current ?? startThought(scope, data.step);
    endThought(scope);
    thought.settled = true;
    if (kept !== "") {
      thought.text.textContent = kept;
    }
  }

  function markWaiting(scope, waiting, ts) {
    if (scope.runId === rootRunId) {
      onRunStatus({ status: waiting ? "blocked" : "running", model: null, endedAt: null });
      return;
    }
    if (!atWork(scope)) {
      return;
    }
    scope.panel.helper.status = waiting ? "blocked" : "running";
    paintRing(scope.panel.status, scope.panel.helper.status);
    paintWord(scope.panel.word, scope.panel.helper.status);
    paintFlock(scope.panel.flock, ts);
  }

  /** Add a tool call as a row to the group it belongs to; `call` is `{ id, tool, args }`. */
  function showCall(scope, call) {
    const row = toolRow({ tool: call.tool, args: call.args, runId: scope.runId });
    callRun(scope).append(row.node);
    const entry = { row, args: call.args, tool: call.tool };
    scope.calls.set(call.id, entry);
    if (scope.runId === rootRunId) {
      totals.calls += 1;
      onCalls({ calls: totals.calls, failed: totals.failed });
    }
    return entry;
  }

  const richCards = chatCardRenderer();
  const handlers = {
    run_started(scope, record) {
      if (scope.runId === rootRunId) {
        onRunStatus({ status: "running", model: record.data.model, endedAt: null });
        return;
      }
      scope.panel.meta.textContent = `${scope.panel.meta.textContent} · ${record.data.model}`;
      scope.panel.helper.model = record.data.model;
    },

    run_finished(scope, record) {
      const { status, result } = record.data;
      if (scope.runId === rootRunId) {
        rootOpen.clear();
      }
      // What the run said, as it ended, it needs from the user (older runs have none).
      const needs = typeof record.data.needs === "string" ? record.data.needs.trim() : "";
      const isRoot = scope.runId === rootRunId;
      settleSteps(scope);
      // The words a stopped run had streamed and not finished stay as its answer, with a note that it was stopped
      // (item 23 of the 2026-11-26 review): the bubble that held them goes for the answer, which says them again.
      const stoppedWords = isRoot && status === "cancelled" && scope.live !== null ? scope.live.text.trim() : "";
      closeLive(scope);
      if (stoppedWords !== "") {
        scope.replies = scope.replies.filter((reply) => {
          if (reply.text.trim() !== stoppedWords) {
            return true;
          }
          reply.node.remove();
          return false;
        });
      }
      // A reply that streamed the same words was read as they came: the bubble that held them goes for the answer.
      dropRepeatedReply(scope, result, record.data.restated ?? []);
      // A run that stopped for what only the owner gives waits on them, and says so (item 1061).
      // A helper's needs go to the run that asked it, not to the owner: only the root run waits on them.
      const outcome = isRoot ? outcomeOf(status, needs, record.data.waiting === true, record.data.end_reason) : status;
      const answer = answerMessage({
        actorId: scope.actorId,
        status: outcome,
        // A run not verified that asks something of the owner says both in the one block after its answer (item 2837).
        needs: isRoot ? needs : "",
        text: result,
        endedAt: record.ts,
        startedAt: scope.began,
        href: isRoot ? null : `#/runs/${scope.runId}`,
        // The answer of a run that ends under the reader's eyes is read aloud when Settings › General says so (item 574).
        readNow: isRoot && revealing(),
        // The reactions on the page's own run (item 586); a delegated run's answer is read in the row that holds it.
        reactions: isRoot ? reactions : null,
        // New chat from here, on the page's own run's finished answer (item 2862).
        branch: isRoot && outcome === "done" ? branchOf(scope.runId) : null,
        runId: scope.runId,
        stoppedWords,
        errored: typeof record.data.error === "object" && record.data.error !== null,
        id: `r:${scope.runId}`,
      });
      if (isRoot) {
        showPictures(answer, madePictures(rootRunId, [...pictureResults, record]));
      }
      // The answer's words take the place of Dot's first words (item 2573); a run that ended with none of its own keeps them.
      if (typeof result === "string" && result.trim() !== "") {
        giveWayToWords(scope);
      }
      place(scope, answer, record.ts);
      if (isRoot && needs !== "") {
        place(scope, needsAside(needs, outcome), record.ts);
      }
      if (isRoot) {
        // The answer is drawn whole, its foot with it (item 366 typed a finished answer in again over two seconds; the
        // words were all there, so the copy and the foot waited on a show).
        onAnswer(answer, { status: outcomeOf(status, needs, record.data.waiting === true, record.data.end_reason), needs, result: typeof result === "string" ? result : null });
        onRunStatus({ status, endReason: record.data.end_reason, model: null, endedAt: record.ts });
        return;
      }
      endChild(scope, status, scope.panel.steps, record.ts, result);
      if (scope.agentName !== null && (status === "failed" || status === "cancelled")) {
        agentEnded(scope.parent, scope, status, record.ts);
      }
    },

    assistant(scope, record) {
      const data = record.data;
      // A new turn: its calls go in the open group, or in the group its first call makes.
      scope.turnRun = scope.group;
      settleThought(scope, data);
      if (scope.panel !== null) {
        scope.panel.steps = Math.max(scope.panel.steps, data.step);
        // A turn that calls a tool has its line painted by its first call, so the tool's name does not go and come back
        // at every step (item 310). The row of a run that ended keeps how it ended (item 734).
        if (atWork(scope) && !data.tool_calls.some((name) => !QUIET_TOOLS.has(name))) {
          paintChild(scope, record.ts, [t("timeline.stepAt", { step: scope.panel.steps })]);
        }
      }
      const bubble = scope.live !== null && scope.live.step === data.step ? scope.live : null;
      const stray = bubble === null ? scope.live : null;
      scope.live = null;
      if (stray !== null) {
        // A live message of another step is not this step's to end. Words of the next step that end this step's own are
        // this step's tail, come under the next step's number (OpenCode's old order, item 660): they go. Any other ends
        // as it stands rather than stay streaming.
        if (stray.step === data.step + 1 && data.text.trimEnd().endsWith(stray.text.trim())) {
          stray.ended = true;
          stray.node.remove();
        } else {
          settleLive(scope, stray);
        }
      }
      // This step's message, ended when another step's words took its place, is drawn again where it stands: in the
      // scope still, whose steps may be out of the page (a closed helper's row, item 767).
      const settled =
        bubble === null
          ? scope.replies.find((reply) => reply.step === data.step && reply.body !== undefined && scope.container.contains(reply.node))
          : undefined;
      if (settled !== undefined) {
        scope.replies = scope.replies.filter((reply) => reply !== settled);
      }
      if (bubble !== null) {
        bubble.ended = true;
      }
      const hasText = data.text.trim() !== "";
      if (!hasText) {
        if (bubble !== null) {
          bubble.node.remove();
        }
        if (settled !== undefined) {
          scope.replies.push(settled);
        }
        if (scope.runId === rootRunId) {
          onStats({ step: data.step, input: data.input_tokens, output: data.output_tokens });
        }
        return;
      }
      // A message ends the group of steps before it: the steps that follow it make a new one.
      endSteps(scope);
      scope.turnRun = null;
      const target = bubble ?? (settled !== undefined ? { node: settled.node, body: settled.body } : newBubble(scope, data.step, false));
      // A message said on the way to a step's calls is the run telling what it does next (item 1131): it folds with the
      // steps, and the line of the work says it while the run is at it. A message with no call after it stays one.
      sayKind(target.node, narrates(data.tool_calls), false);
      if (!narrates(data.tool_calls)) {
        giveWayToWords(scope);
      }
      target.body.replaceWith(prose(data.text));
      scope.replies.push({ node: target.node, text: data.text, step: data.step });
      if (!ORDINARY_ENDS.has(data.finish)) {
        target.node.append(el("div", { class: "small muted" }, t("timeline.endedEarly", { finish: data.finish })));
      }
      // The reactions on what the page's own run said in a step (item 586): the words are in the thread, the key is the step.
      if (reactions !== null && scope.runId === rootRunId) {
        target.node.append(sayFoot(reactions, scope.runId, stepMessage(data.step)));
      }
      if (scope.runId === rootRunId) {
        onStats({ step: data.step, input: data.input_tokens, output: data.output_tokens });
      }
    },

    // A model call of the run (agent/loop.py and the router): a step's tokens came with its assistant event already, so
    // only the side calls add theirs to the run's numbers.
    model_call(scope, record) {
      const data = record.data;
      if (scope.runId === rootRunId && data.purpose !== "step") {
        onStats({ step: 0, input: data.input_tokens, output: data.output_tokens });
      }
    },

    delta(scope, record) {
      const data = record.data;
      if (data.kind === "thinking") {
        growThought(scope, data.step, data.text);
        return;
      }
      if (data.kind === "reset") {
        if (scope.live !== null) {
          scope.live.ended = true;
          scope.live.node.remove();
          scope.live = null;
        }
        dropThought(scope, data.step);
        return;
      }
      endThought(scope);
      if (scope.live === null || scope.live.step !== data.step) {
        // Another step's live message gives way to this one's, ended as it stands rather than left streaming.
        if (scope.live !== null) {
          settleLive(scope, scope.live);
        }
        endSteps(scope);
        scope.live = newBubble(scope, data.step, true);
        // Words a run outside a chat writes are an update until their step ends with no call (the daemon's `says`):
        // they stream where they will stay, not as a message that folds into the steps at the step's end. Those that
        // may be the answer ("either", item 1166) stream in sight, so an answer is read as it is written.
        sayKind(scope.live.node, data.says === "update" || data.says === "either", true);
        scope.live.node.toggleAttribute("data-either", data.says === "either");
        // Words that stream in sight as a message take the place of Dot's first words (item 2573).
        if (data.says !== "update") {
          giveWayToWords(scope);
        }
      }
      const live = scope.live;
      live.text += data.text;
      if (!live.queued) {
        live.queued = true;
        requestAnimationFrame(() => drawStreaming(live));
      }
    },

    tool_call(scope, record) {
      const data = record.data;
      if (scope.runId === rootRunId) {
        rootOpen.set(data.call_id, { tool: data.tool, args: data.args ?? {} });
      }
      if (QUIET_TOOLS.has(data.tool)) {
        scope.finishing.set(data.call_id, data.args);
        return;
      }
      if (scope.runId === rootRunId && data.tool.startsWith("browser_")) {
        onBrowserStep();
      }
      if (atWork(scope)) {
        // The tool in the words the steps use ("Write file", "Web Research · Web scrape").
        // What it does now, in the words of the line over the composer ("Running swift test").
        paintChild(scope, record.ts, [callPhrase(data.tool, data.args)]);
        scope.panel.helper.action = describeCall(data.tool, data.args);
        scope.panel.helper.words = callPhrase(data.tool, data.args);
        scope.panel.helper.calls += 1;
      }
      showCall(scope, { id: data.call_id, tool: data.tool, args: data.args });
    },

    // Dot's first words (item 2018): said at once as the run starts, then the model's line of what it looks at first
    // in their place, while the run had said nothing. They are Dot's words, not a step: drawn in every way of showing
    // the work, until the run's own words take their place (item 2573).
    first_words(scope, record) {
      if (scope.runId !== rootRunId || scope.spoke) {
        return;
      }
      const words = el("div", null, prose(firstWordsPhrase(record.data.text ?? "")));
      const firstWords = scope.container.querySelector(":scope > .say-first");
      if (firstWords !== null) {
        firstWords.replaceChildren(words);
        return;
      }
      scope.container.append(el("div", { class: "bubble say say-first", role: "article", "aria-label": t("outcome.update") }, words));
    },

    tool_result(scope, record) {
      const data = record.data;
      if (scope.runId === rootRunId) {
        rootOpen.delete(data.call_id);
      }
      const finishArgs = scope.finishing.get(data.call_id);
      if (finishArgs !== undefined) {
        scope.finishing.delete(data.call_id);
        if (data.ok) {
          return;
        }
        showCall(scope, { id: data.call_id, tool: data.tool, args: finishArgs });
      }
      const entry = scope.calls.get(data.call_id) ?? showCall(scope, { id: data.call_id, tool: data.tool, args: {} });
      const { row, args } = entry;
      row.finish(data);
      if (scope.panel !== null) {
        scope.panel.helper.calls = Math.max(0, scope.panel.helper.calls - 1);
      }
      if (data.ok) {
        steps.finish(row.node, data.tool);
      } else if (data.refused !== true && data.steered !== true) {
        if (scope.runId === rootRunId) {
          totals.failed += 1;
          onCalls({ calls: totals.calls, failed: totals.failed });
        }
      }
      // What the call read goes into the side panel's context (item 539): a search's words, a page's address. Only a call
      // that succeeded, so a page the policy refused or the network could not reach is not a page the run read.
      if (data.ok && scope.runId === rootRunId) {
        onTool({ tool: data.tool, args });
      }
      // A picture the run made is part of its answer (item 1969): shown where it came, at the conversation's width,
      // and not among the screens of Dot's computer; once the run ended, in the strip under its answer too (item 2432).
      if (data.tool === GENERATED_PICTURE_TOOL) {
        pictureResults.push(record);
        if (data.ok) {
          for (const name of data.images) {
            place(scope, pictureCard(name), record.ts);
          }
        }
      } else {
        for (const name of data.images) {
          onImage(name);
        }
      }
      const remembered = memoryChange(data, args);
      if (remembered !== null) {
        if (scope.runId === rootRunId) {
          onMemory(remembered);
        }
        place(scope, memoryLine(remembered), record.ts);
      }
    },

    policy(scope, record) {
      const data = record.data;
      const verdict = VERDICT_TEXT[data.verdict] ?? data.verdict;
      const line = note(
        scope,
        record.ts,
        "shield",
        `${verdict}: ${clip(data.summary, 200)} — ${clip(data.reason, 240)}`,
        data.verdict === "deny" ? "bad" : "warn",
      );
      // A question or a hand-off: its card comes next (agent/gate.py); a step refused again comes with none, and its
      // line is its record. The line keeps the step's words, so that only its own card takes it away.
      line.dataset.step = typeof data.summary === "string" ? data.summary : "";
      scope.policyLine = data.verdict === "deny" ? null : line;
    },

    approval_requested(scope, record) {
      // A question asked while the run works, with options to pick one of (item 2457), stands in the conversation as its
      // choice card, where it was asked, rather than in the panel at the composer's place; the run waits on it as on any.
      if (isChoiceQuestion(fromEvent(record.run_id, record.data))) {
        const choice = choiceCard({ approval: fromEvent(record.run_id, record.data), chat });
        cards.set(record.data.approval_id, { card: choice, scope, severity: record.data.severity });
        place(scope, choice.node, record.ts);
        reveal(scope);
        markWaiting(scope, true, record.ts);
        return;
      }
      const approvalNode = approvalCard({ approval: fromEvent(record.run_id, record.data), heading: null, onSettled: () => undefined, leftNote: LEFT_IN_RUN, onUseHere, actor, chat });
      // The line that asked says what the card says, word for word: the card stands alone (item 871, after
      // OpenMausBot's quiet approvals). Wherever it stands, a step's row or a thought between them (item 891), but only
      // its own step's: a refusal, with no card, keeps its line, the one record of it (the pre-push review). The card's
      // summary is the line's step and then why Dot asks (`_ask_user` of agent/gate.py).
      const step = scope.policyLine?.dataset.step ?? "";
      const asked = typeof record.data.summary === "string" ? record.data.summary : "";
      if (scope.policyLine?.isConnected && step !== "" && (asked === step || asked.startsWith(`${step} — `))) {
        scope.policyLine.remove();
      }
      scope.policyLine = null;
      cards.set(record.data.approval_id, { card: approvalNode, scope, severity: record.data.severity });
      place(scope, approvalNode.node, record.ts);
      // While it waits, the card stands at the composer's place (item 973); its place here is kept for its answer.
      onAsk(approvalNode.node);
      reveal(scope);
      markWaiting(scope, true, record.ts);
    },

    // A question the run left for the user and went on without, or a step handed to them that nobody answered in time
    // and the run kept for them (item 482); either waits in the run's list of what it left.
    question_left(scope, record) {
      const data = record.data;
      if (typeof data.kept_until === "number") {
        const summary = clip(data.summary, 300);
        note(scope, record.ts, "hand", data.severity === "handoff" ? t("timeline.keptHandoff", { summary }) : t("timeline.keptAllow", { summary }), "warn");
      } else if (isChoiceQuestion(fromEvent(record.run_id, data))) {
        // Asked while the run works, with options to pick one of (item 2457): the choice card, answered with a tap.
        const choice = choiceCard({ approval: fromEvent(record.run_id, data), chat });
        choiceCards.set(data.approval_id, choice);
        place(scope, choice.node, record.ts);
      } else {
        const question = typeof data.args.question === "string" ? data.args.question : data.summary;
        note(scope, record.ts, "help", t("timeline.askedWentOn", { question: clip(question, 300) }), "warn");
      }
      if (scope.runId === rootRunId) {
        onQuestionLeft();
      }
    },

    approval_decided(_scope, record) {
      const choice = choiceCards.get(record.data.approval_id);
      if (choice !== undefined) {
        choiceCards.delete(record.data.approval_id);
        choice.settle(record.data.status, typeof record.data.note === "string" ? record.data.note : "", typeof record.data.decided_by === "string" ? record.data.decided_by : null);
        return;
      }
      const entry = cards.get(record.data.approval_id);
      if (entry !== undefined) {
        cards.delete(record.data.approval_id);
        // Answered, the card goes back to its place in the conversation, where what was decided is kept (item 973).
        onAnswered(entry.card.node);
        // An action allowed, or a step the reader did, leaves the chat, live and when the chat opens again (item 434):
        // the run goes on with it. A refusal stays, and so does a question with its answer.
        if (record.data.status === "approved" && entry.severity !== "question") {
          entry.card.node.remove();
        } else {
          entry.card.settle(record.data.status, record.data.note);
        }
        // Each card answered folds its rows by one (a count, item 245); the run waits on while another of its
        // questions is open (item 1050: two read-only calls of a step may each ask), and once none is, the time spent
        // waiting was not spent working.
        unreveal(entry.scope);
        if (!stillAsks(cards.values(), entry.scope)) {
          markWaiting(entry.scope, false, record.ts);
        }
      }
    },

    // An action that nobody was asked about (yolo) or that the review model answered. A yolo step draws nothing (item
    // 500): the record and the event keep it, and the chat does not warn about the mode. A review model's line goes into
    // the group of the call it belongs to, so a run keeps its steps together; the stored approval has the same facts. The
    // action and the reason read once each: a record kept before item 253 ended its summary with its note, which is not
    // said again.
    approval_auto(scope, record) {
      const data = record.data;
      if (data.decided_by === "yolo") {
        return;
      }
      // A step the owner allowed when it was kept for them (item 483), which the run did now; one of a kind they allowed
      // for the rest of the chat (item 866).
      const permit = data.decided_by === "permit";
      const chatPermit = data.decided_by === "chat-permit";
      const denied = data.status === "denied";
      // Settings › General may keep such lines out of the chat (item 346); a refusal stays, as its action did not run.
      if (!denied && settingValue(AUTO_LINES) === "hidden") {
        return;
      }
      const verdict = permit
        ? t("timeline.autoPermit")
        : chatPermit
          ? t("timeline.autoChatPermit")
          : denied
            ? t("timeline.autoDenied")
            : t("timeline.autoApproved");
      const said = data.note === "" || data.summary.endsWith(data.note);
      const reason = said ? "" : ` — ${clip(data.note, 240)}`;
      const text = `${verdict}: ${clip(data.summary, 200)}${reason}`;
      const tone = denied ? "auto-decision denied" : "auto-decision";
      callRun(scope).append(el("div", { class: tone }, icon("shield"), el("span", null, text)));
    },

    // The checker of goal mode compared the answer with the goal. Its verdicts are the run's own business, not lines of
    // the chat (items 1098 and 1112, the owner's ask: "the goal check lines should not show"): the answer says what came
    // of the work, a run sent back shows the work it does, and one that stops says why in its answer.
    goal_check() {},

    steer(scope, record) {
      const files = record.data.files ?? [];
      const text = record.data.text;
      // A work order that came back (item 2451) is Dot's note, folded to who did what and how it ended.
      const report = workReportOf(record.data);
      if (report !== null) {
        // It stands for its attempt's end: that run's "<Bot> failed" line goes (item 2588).
        if (report.attemptRunId !== null) {
          reportedAttempts.add(report.attemptRunId);
          endedRows.get(report.attemptRunId)?.remove();
          endedRows.delete(report.attemptRunId);
        }
        place(scope, workReportNote(report), record.ts);
        return;
      }
      // A task's result handed to this chat (item 2759) is Dot's note, a line that says which task and what it found,
      // never your message (its note carries Dot's `reaction` mark, which the line below passes over).
      if (record.data.source === "task_result") {
        place(scope, taskResultLine(record.data, text), record.ts);
        return;
      }
      // A helper's report (item 2329) is Dot's note, folded, never your message; it is drawn from the report's own fields,
      // or from the note's words for an event written before them (item 2899), never as the note's words to the model.
      // It carries the `reaction` mark of every note of Dot's, which the line below passes over, so it comes first.
      if (record.data.source === "helper_report") {
        const reported = helperReportFrom(record.data, text);
        // A member's reply in a group chat is that member's own message there (item 2912), a helper's report a folded line.
        place(scope, isMemberMessage(reported) ? memberMessage(reported) : reportNote(reported), record.ts);
        return;
      }
      // Dot's note about a reaction of yours (item 586) is no message of yours, nor a line of the conversation: the chips
      // under the message say what you put on it, and a hold has its own line.
      if (record.data.reaction !== undefined) {
        return;
      }
      // The queued follow-up of a reaction that you sent on with Steer is yours to send (item 586): the note the run read
      // holds your words, and they stand as your message, though the reaction vouches for nothing.
      if (record.data.owner_text !== undefined) {
        place(scope, userMessage({ text: record.data.owner_text, sentAt: record.ts, files, editFromHere: null, id: `e:${record.id}` }), record.ts);
        return;
      }
      // An answer to a question the run left (item 2332): the question's own line shows it, so it is not drawn twice.
      if (record.data.question_id !== undefined) {
        return;
      }
      // Dot's words that you did a step kept for you (item 482) are no message of yours.
      if (record.data.vouches === false) {
        note(scope, record.ts, "hand", clip(text, 400), "");
        return;
      }
      place(scope, userMessage({ text, sentAt: record.ts, files, editFromHere: null, id: `e:${record.id}` }), record.ts);
    },

    // A schedule the run made (item 665): a line of the conversation that leads to it.
    schedule_made(scope, record) {
      place(scope, scheduleLine(record.data), record.ts);
    },

    // Hosts a run added to a bug bounty program's scope (item 2215): a line with Remove.
    scope_added(scope, record) {
      place(scope, scopeLine(record.data), record.ts);
    },

    // A request of its own sent as the run worked, started in a chat of its own (item 915): a line that leads to it.
    started_beside(scope, record) {
      place(scope, besideLine(record.data), record.ts);
    },

    // A note a run of another chat sent to this run at work (item 957): Dot's words, a line that leads to that chat.
    chat_note(scope, record) {
      place(scope, chatNoteLine(record.data), record.ts);
    },

    // Dot's reaction on your latest message (item 664): it stands on that message, which the page finds.
    dot_reaction(scope, record) {
      if (scope.runId === rootRunId) {
        onDotReaction(record.data.reaction);
      }
    },

    // The run read a message you sent as it worked (item 2945): the 👋 of "seen" stands on that message, which is the
    // latest of yours, as the steer event just before this one drew it.
    steer_seen(scope, record) {
      if (scope.runId === rootRunId) {
        onDotReaction(record.data.reaction);
      }
    },

    // The files that came with the goal; they sit under the goal's bubble.
    attachments(scope, record) {
      if (scope.runId === rootRunId && onGoalFiles !== null) {
        onGoalFiles(record.data.files);
        return;
      }
      for (const attachment of [sentPictures(record.data.files), sentFiles(record.data.files)]) {
        if (attachment !== null) {
          place(scope, attachment, record.ts);
        }
      }
    },

    // What the goal was sent with from the composer (item 318): its chips sit under the goal's bubble too.
    picks(scope, record) {
      if (scope.runId === rootRunId && onGoalPicks !== null) {
        onGoalPicks(record.data);
        return;
      }
      place(scope, sentPicks(record.data), record.ts);
    },

    cards_shown(scope, record) {
      const node = richCards.show(record);
      if (node !== null) {
        place(scope, node, record.ts);
      }
    },

    // A page the run showed (`show_page`, item 193), in its frame.
    page_shown(scope, record) {
      const shownPage = pageCard(record.data.page_id, record.data.title);
      shownPage.dataset.message = `e:${record.id}`;
      place(scope, shownPage, record.ts);
    },

    plan(scope, record) {
      const planSteps = record.data.steps;
      if (scope.runId === rootRunId) {
        // Plans stored before targets existed have none.
        onPlan(planSteps, record.data.targets ?? "");
        return;
      }
      const done = planSteps.filter((step) => step.status === "done").length;
      const failed = planSteps.filter((step) => step.status === "failed").length;
      const counts = { done, total: planSteps.length, failed };
      note(scope, record.ts, "list", failed > 0 ? t("timeline.planFailed", counts) : t("timeline.plan", counts), "");
    },

    // Dot was asked to close its plan's open steps before it finished: a note of the machinery, which the plan's own
    // marks show, and no line of the conversation (item 852, the owner's ask).
    plan_reminder() {},

    // The run called finish in the same reply as a call that did not work, so its answer was written before it saw the
    // result: it was sent back once to read it and finish again (item 552). A correction the run makes on its own goes
    // to the side panel, not the conversation (item 1117, as 852).
    finish_after_failure(scope, record) {
      const calls = record.data.calls.map(toolWords).join(", ");
      setupLine(scope, "correction", t("timeline.correction"), "list", t("timeline.finishAfterFailure", { calls }), "warn");
    },

    // The run reached a limit of [agent] run_max_minutes or run_max_tokens: it was told to finish, and its next reply ends it.
    limit_reached(scope, record) {
      note(scope, record.ts, "clock", t("timeline.limitReached", { spent: limitSpent(record.data) }), "warn");
    },

    // The run's Claude Code program was cut off from outside (killed, crashed) and Dot started it again in the same run (item
    // 1581): one line, which opened says how it ended (`signal`, `returncode`, `steps`, `silent_s`). A new session is said so.
    claude_code_continued(scope, record) {
      const data = record.data;
      // A program Dot ended itself after it failed has no exit of its own: what it said, else that Dot ended it.
      const noExit = data.said || t("timeline.programEndedByDot");
      const how = data.signal ? `${data.signal} (${data.returncode})` : data.returncode === null ? noExit : t("timeline.codeReturncode", { returncode: data.returncode });
      const details = t("timeline.programCut", { how, steps: data.steps, silent: data.silent_s });
      const words = data.fresh_session ? "timeline.programContinuedFresh" : "timeline.programContinued";
      note(scope, record.ts, "bolt", t(words, { at: data.cut_at }), "warn", details);
    },

    // The final answer named paths that do not exist and that the run never touched ([agent] verify_answer_paths): the
    // run was sent back once to create them or to correct the answer.
    answer_paths(scope, record) {
      const missing = record.data.missing;
      const listed = clip(missing.join(", "), 300);
      setupLine(scope, "correction", t("timeline.correction"), "file", tCount(missing.length, "timeline.answerPathsOne", "timeline.answerPathsMany", { listed }), "warn");
    },

    // The run goes on from where the run before it was cut off ([agent] resume, Continue or dotx resume): a line with a
    // bolt that says Dot restarted and resumed the turn (item 299); opened, how that run was cut off, how each call of
    // the step it was in ended, and the way to that run.
    resumed(scope, record) {
      const data = record.data;
      const cutOff = CUT_OFFS[data.cut_off] ?? { after: t("timeline.resumedAfter", { after: data.cut_off }), how: String(data.cut_off) };
      const restarted = data.automatic && (data.cut_off === "daemon_restarted" || data.cut_off === "daemon_shutdown");
      const head = el(
        "summary",
        { class: "tool-head" },
        el("span", { class: "tool-state restart-mark" }, icon("bolt")),
        el("span", { class: "restart-label" }, restarted ? t("timeline.restartedResumed") : cutOff.after),
        el("span", { class: "chev" }, icon("chevron")),
      );
      const calls =
        data.calls.length === 0
          ? null
          : el("div", null, el("h4", null, t("timeline.lastStep")), el("ul", { class: "restart-calls" }, ...data.calls.map((call) => el("li", null, callEnd(call)))));
      const body = el(
        "div",
        { class: "tool-body restart-body" },
        el("p", null, `${cutOff.how} ${data.automatic ? t("timeline.resumedOnItsOwn") : t("timeline.resumedByHand")}`),
        calls,
        el("a", { class: "small", href: `#/runs/${data.from_run_id}` }, t("timeline.openContinued")),
      );
      place(scope, el("details", { class: "restart" }, head, body), record.ts);
    },

    // A schedule's recorded browser steps replayed before the model's first step (item 2742, agent/job_replay.py): one
    // line, how many went through and in how long, or the step it stopped before and that the model went on; opened,
    // why it stopped. Each replayed call stands as its own row too.
    job_replay(scope, record) {
      const data = record.data;
      if (data.done) {
        note(scope, record.ts, "play", tCount(data.steps, "timeline.jobReplayedOne", "timeline.jobReplayedMany", { seconds: data.seconds }), "");
        return;
      }
      const why = t(REPLAY_STOPS[data.reason] ?? "timeline.jobReplayFailed");
      note(scope, record.ts, "play", t("timeline.jobReplayStopped", { step: data.stopped_at }), "warn", why);
    },

    // A schedule's task tried once more on its own (item 1206, scheduler/recovery.py): a line that says so; opened, why
    // the task before it ended and the way to that task.
    schedule_retry(scope, record) {
      const data = record.data;
      const why = RETRY_WHYS[data.why] ?? String(data.why);
      const head = el(
        "summary",
        { class: "tool-head" },
        el("span", { class: "tool-state restart-mark" }, icon("refresh")),
        el("span", { class: "restart-label" }, t("timeline.retried")),
        el("span", { class: "chev" }, icon("chevron")),
      );
      const body = el(
        "div",
        { class: "tool-body restart-body" },
        el("p", null, `${why} ${t("timeline.retriedOnce")}`),
        el("a", { class: "small", href: `#/runs/${data.from_run_id}` }, t("timeline.openRetried")),
      );
      place(scope, el("details", { class: "restart" }, head, body), record.ts);
    },

    // How much help the run's model gets: reminders of the goal for a model of the weak tier. The run's context and the
    // point past which it summarizes go to the context meter (item 222). A scaffold event of before item 250 names no point
    // of summary.
    scaffold(scope, record) {
      const data = record.data;
      if (scope.runId === rootRunId) {
        onScaffold({
          contextTokens: data.context_tokens,
          summariseAt: typeof data.summarise_at === "number" ? data.summarise_at : null,
        });
      }
      if (data.reminder_every !== null) {
        const every = { count: data.reminder_every };
        setupLine(scope, "cadence", t("timeline.cadenceShort", every), "target", t("timeline.cadence", { ...every, reason: data.reason }), "");
      }
    },

    reminder(scope, record) {
      const at = { step: record.data.step };
      setupLine(scope, "reminder", t("timeline.reminderShort", at), "target", t("timeline.reminder", at), "");
    },

    // The tool groups of a run whose tools come in groups ([agent] tool_surface): the ones it starts with, then each
    // group a step turns on.
    tool_groups(scope, record) {
      const data = record.data;
      if (data.step === 0) {
        const groups = { on: data.on.join(", "), off: data.off.join(", "), reason: data.reason };
        const text = data.off.length === 0 ? t("timeline.groupsOn", groups) : t("timeline.groupsOnOff", groups);
        setupLine(scope, "tools", t("timeline.groupsShort"), "layers", text, "");
      } else {
        const names = data.turned_on.join(", ");
        const text = tCount(data.turned_on.length, "timeline.turnedOnOne", "timeline.turnedOnMany", { names, step: data.step });
        setupLine(scope, "tools", t("timeline.turnedOnShort", { names }), "layers", text, "");
      }
    },

    // The notes a run was handed. At its start the line shows only when the chat had not recalled one of them before
    // (`fresh`, item 335): a follow-up handed the same notes again says nothing. An event older than `fresh` shows.
    memories(scope, record) {
      const data = record.data;
      const fresh = typeof data.fresh === "number" ? data.fresh : data.ids.length;
      if (data.live !== true && typeof data.site !== "string" && fresh === 0) {
        return;
      }
      const count = tCount(data.ids.length, "timeline.memoryOne", "timeline.memoryMany");
      const words = typeof data.tokens === "number" ? tCount(Math.round(data.tokens * 0.75), "timeline.wordOne", "timeline.wordMany") : "";
      const tokens = words === "" ? "" : `, ${t("timeline.memoriesAbout", { words })}`;
      const newer = fresh < data.ids.length ? ` ${t("timeline.memoriesNew", { count: fresh })}` : "";
      // Item 308: the notes of a site the run just reached say where they were learned.
      const text =
        data.live === true
          ? t("timeline.memoriesLive", { memories: count })
          : typeof data.site === "string"
            ? t("timeline.memoriesSite", { memories: count, site: data.site })
            : t("timeline.memoriesRecalled", { memories: `${count}${newer}${tokens}` });
      const short =
        data.live === true
          ? t("timeline.memoriesLiveShort", { memories: count })
          : typeof data.site === "string"
            ? t("timeline.memoriesSiteShort", { memories: count, site: data.site })
            : `${count}${newer}`;
      setupLine(scope, "memories", short, "database", text, "");
    },

    // The run's start found its notes or its skills by their words alone: the embedding service failed (item 256).
    embedding_failed(scope, record) {
      const skills = record.data.purpose === "skills";
      // The short words go into setup.js's sentence ("notes and skills found by their words alone", item 1173).
      const text = skills ? t("timeline.skillsByWords") : t("timeline.notesByWords");
      const short = skills ? t("setup.wordsSkills") : t("setup.wordsNotes");
      setupLine(scope, "words", short, "database", text, "warn", clip(record.data.error, 240));
    },

    // A compaction is a quiet line across the conversation where it happened, with the size of the context before and
    // after it (item 312, after Codex's); the Details panel counts the compactions and the checks that flagged
    // something (item 260), the Cost panel has the summaries' share, and the event keeps the model, the method and the
    // check.
    compacted(scope, record) {
      if (scope.runId !== rootRunId) {
        return;
      }
      const check = record.data.check;
      compactions.count += 1;
      if (check !== undefined && check !== null && !check.ok) {
        compactions.flagged += 1;
      }
      onCompacted({ ...compactions });
      // The reader sees one short line. The sizes stay in the details.
      const recordNode = el("div", { class: "chat-internal" }, compactionLine(record.data));
      place(scope, el("div", { class: "compaction" }, el("p", { class: "compaction-notice" }, t("timeline.condensed")), recordNode), record.ts);
      // The details' toggle shows once the timeline holds such a record (app.css; item 2202: no `:has()` over the page).
      element.dataset.internal = "";
    },

    // A draft a run wrote for the owner (item 314): a card where it was written, and the owner's Send or Discard on it,
    // or a send that failed, which may come long after the run ended.
    draft_created(scope, record) {
      const made = draftCard(record.data, () => draftBar.paint());
      drafts.set(record.data.id, made);
      // A run's drafts are one row that slides sideways, where its first draft was written (item 2328), as the phone
      // gathers a chat's drafts in one place: the steps between them stay where they were.
      const first = firstDrafts.get(scope);
      if (first === undefined || !first.isConnected) {
        place(scope, made.node, record.ts);
        firstDrafts.set(scope, made.node);
      } else if (first.classList.contains("draft-row")) {
        first.append(made.node);
      } else {
        const row = el("div", { class: "draft-row", role: "group", "aria-label": t("drafts.row") });
        first.replaceWith(row);
        row.append(first, made.node);
        firstDrafts.set(scope, row);
      }
      draftBar.paint();
      // An answer that came after the run's last event is not in the run's stream: the card reads the draft once.
      made.refresh();
    },

    draft_decided(_scope, record) {
      drafts.get(record.data.id)?.update(record.data);
    },

    // A side question (/btw) and its answer: shown in the conversation, never part of the run's own context.
    aside_question(scope, record) {
      place(scope, el("div", { class: "aside-question", dataset: { aside: record.data.id } }, el("span", { class: "aside-tag" }, "/btw"), el("span", null, record.data.text)), record.ts);
    },

    aside_answer(scope, record) {
      const head = el("div", { class: "aside-head" }, icon("help"), el("span", null, t("timeline.sideAnswer", { model: record.data.model })));
      place(scope, el("div", { class: "aside-answer" }, head, prose(record.data.text)), record.ts);
    },

    aside_failed(scope, record) {
      note(scope, record.ts, "alert", t("timeline.sideFailed", { model: record.data.model }), "bad", String(record.data.error));
    },

    // The run's model could not answer (`reason`, as `agent/loop.py` `_cannot_answer` names it: a spent quota, credits,
    // usage window or rate, empty or filtered replies, a refusal), so the run goes on with a standby model ([models]
    // standby) from this step on; the chip of the run, or the header of a delegated run, names the new model. The
    // reason is said in the page's language (item 2317); one the page does not know is said as the daemon wrote it.
    model_switched(scope, record) {
      const data = record.data;
      const reasonKey = SWITCH_REASONS[data.reason];
      const reason = reasonKey === undefined ? data.reason : t(reasonKey);
      note(scope, record.ts, "refresh", t("timeline.modelSwitched", { from: data.from, reason, to: data.to }), "warn");
      if (scope.runId === rootRunId) {
        onRunStatus({ status: "running", model: data.to, endedAt: null });
        return;
      }
      scope.panel.meta.textContent = scope.panel.meta.textContent.replace(` · ${data.from}`, ` · ${data.to}`);
      scope.panel.helper.model = data.to;
    },

    // The run's model declined its task and was given the task's grounds once, openly (item 1889): the program's scope,
    // the owner's words.
    refusal_asked_again(scope, record) {
      note(scope, record.ts, "help", t("timeline.refusalAskedAgain", { model: modelName(String(record.data.model)) }), "warn");
    },

    // The run's model held to its refusal: the run ends with its words, and the line over the composer offers a
    // restart on a model the owner picks (item 1889).
    model_refused(scope, record) {
      note(scope, record.ts, "alert", t("timeline.modelRefused", { model: modelName(String(record.data.model)) }), "bad");
    },

    // The run's model could not be reached (`error`: the connection broke or timed out, or its server failed with a
    // status that retrying gets past), or its quota or rate is spent (`spent` says which, item 713): the run
    // asks step `step` again in `retry_in_s` seconds, and keeps asking until `until` ([agent] model_wait_s, or
    // quota_wait_s for a spent quota). Its server cannot be connected to at all (`offline`: its host, item 769): the run
    // asks again as soon as it connects, and `retry_in_s` is null; `model_reconnected` says it connected again after
    // `offline_s` seconds. One note stands for the whole wait, each attempt rewrites it, with the clock time of the next
    // (a count of seconds is out of date by the time it is read); `model_back` says that the model answered again after
    // `waited_s` seconds (item 158).
    model_waiting(scope, record) {
      const data = record.data;
      const wait = waitNote(scope, record.ts);
      wait.tries += 1;
      const until = clock(data.until);
      let words;
      if (typeof data.offline === "string") {
        words = t("timeline.waitOffline", { host: data.offline, model: data.model, until });
      } else {
        const why =
          data.spent === undefined || data.spent === null ? t("timeline.waitUnreachable", { model: data.model }) : t("timeline.waitSpent", { model: data.model, spent: data.spent });
        const times = { why, at: clock(record.ts + data.retry_in_s), until, count: wait.tries };
        words = wait.tries === 1 ? t("timeline.waitFirst", times) : t("timeline.waitAgain", times);
      }
      wait.text.replaceChildren(...[words, detailsFold(String(data.error))].filter((part) => part !== null));
    },
    model_reconnected(scope, record) {
      const data = record.data;
      waitNote(scope, record.ts).text.replaceChildren(
        t("timeline.reconnected", { host: data.host, took: duration(data.offline_s), model: data.model }),
      );
    },
    model_back(scope, record) {
      const data = record.data;
      scope.unreachable = null;
      note(scope, record.ts, "refresh", t("timeline.modelBack", { model: data.model, took: duration(data.waited_s) }), "");
    },

    // A step of desktop_act needs the Mac's own pointer or keyboard while the owner is at the Mac (item 1890): the
    // batch waits from step `step` until nobody has touched them for `away_after_s`, at most until `until`;
    // `came_back` says that Dot had them and let go when the owner came back. `desktop_away` ends the wait: `end` is
    // away (the batch goes on), limit (the owner stayed) or owner (they wrote to the run), after `waited_s`.
    // The batch's own row says it while it waits (item 2659), in place of a bare spinner, until `desktop_away`; a call at
    // work is a row of its own (item 2658), never folded into a group.
    desktop_waiting_away(scope, record) {
      const data = record.data;
      const words = { step: data.step, after: duration(data.away_after_s), until: clock(data.until) };
      const waiting = awayCall(scope);
      if (waiting !== null) {
        const line = t("timeline.awayRow", { minutes: Math.max(1, Math.round((data.until - record.ts) / 60)) });
        waiting.row.waiting(line);
      }
      note(scope, record.ts, "pointer", t(data.came_back ? "timeline.awayCameBack" : "timeline.awayWaiting", words), "");
    },
    desktop_away(scope, record) {
      const data = record.data;
      const waited = awayCall(scope);
      if (waited !== null) {
        waited.row.waiting("");
      }
      const words = { step: data.step, took: duration(data.waited_s) };
      const key = data.end === "away" ? "timeline.awayGone" : data.end === "owner" ? "timeline.awayOwnerWrote" : "timeline.awayGaveUp";
      note(scope, record.ts, "pointer", t(key, words), "");
    },

    // The schedule that started this run had a reasoning level (`asked`) its model does not offer, and keeps the one the
    // model takes for it (`kept`) from now on (item 1307); said once, the firings after it find the level offered.
    schedule_effort_changed(scope, record) {
      const data = record.data;
      note(scope, record.ts, "refresh", t("timeline.scheduleEffort", { asked: data.asked, kept: data.kept }), "");
    },

    // A helper model ([models] helpers) could not answer a question of the run; `until` (seconds) is when it may be
    // asked again, null for a missing key.
    helper_unavailable(scope, record) {
      const data = record.data;
      const facts = { model: data.model, reason: data.reason };
      const text = data.until === null ? t("timeline.helperDown", facts) : t("timeline.helperDownUntil", { ...facts, until: dateTime(data.until) });
      note(scope, record.ts, "key", text, "warn");
    },

    // The typed judge ([judge]) could not answer (`reason`, `error`); until `until` (seconds) nothing is asked of it and
    // the policy's patterns and the goal checker decide alone.
    judge_unavailable(scope, record) {
      const data = record.data;
      const text = t("timeline.judgeDown", { reason: data.reason, until: dateTime(data.until) });
      note(scope, record.ts, "key", text, "warn", String(data.error));
    },

    // The judge service rejected a request of the typed judge or of judge_items, or answered outside its reference (`error`): an
    // error of the code or the model, logged with the request; nothing is paused.
    judge_error(scope, record) {
      note(scope, record.ts, "key", t("timeline.judgeError"), "warn", String(record.data.error));
    },

    // The user took the browser over (`url`: the tab they got) and the run waits at its next tool call; and gave it
    // back after `held_s` seconds, with a note to the model that the page may have changed.
    takeover(scope, record) {
      const text = record.data.url ? t("timeline.takeoverAt", { url: record.data.url }) : t("timeline.takeover");
      note(scope, record.ts, "hand", text, "");
      onHeld(true);
    },
    handback(scope, record) {
      note(scope, record.ts, "hand", t("timeline.handback", { seconds: Math.round(record.data.held_s) }), "");
      onHeld(false);
    },

    // The run stopped waiting for a delegated run, which works on in the background (item 1351).
    helper_released(_scope, record) {
      released.add(record.data.run_id);
    },

    // The owner held the run with a ✋ (item 586): it waits at its next step for what they write next, or for the ✋ to be
    // taken back, and stops when nobody writes for as long as a hold may last (`[reactions] hold_minutes`).
    reaction_hold(scope, record) {
      note(scope, record.ts, "hand", t("timeline.held"), "");
      if (scope.runId === rootRunId) {
        onReactionHold(true);
      }
    },
    reaction_hold_ended(scope, record) {
      const words = {
        message: t("timeline.holdMessage"),
        released: t("timeline.holdReleased"),
        lapsed: t("timeline.holdLapsed", { took: duration(record.data.held_s) }),
      };
      note(scope, record.ts, "hand", words[record.data.reason] ?? t("timeline.holdOver"), "");
      if (scope.runId === rootRunId) {
        onReactionHold(false);
      }
    },

    // A typed judgment sent a step to another model of the run (`model`, `option`, `probabilities`); or that model
    // could not answer the step, which is asked again on the run's own model.
    step_routed(scope, record) {
      const data = record.data;
      const odds = Object.entries(data.probabilities).map(([option, p]) => `${option} ${p.toFixed(2)}`).join(", ");
      const routed = { step: data.step, model: data.model };
      setupLine(scope, "route", t("timeline.routedShort", routed), "refresh", t("timeline.routed", { ...routed, odds }), "");
    },
    step_route_failed(scope, record) {
      const data = record.data;
      const back = { step: data.step, model: data.model };
      setupLine(scope, "route-back", t("timeline.routeBackShort", back), "refresh", t("timeline.routeBack", back), "warn", String(data.error));
    },

    // The progress watchdog saw that the run is not getting anywhere (`detail`) and answered with a rung of its ladder
    // (`action`); the consult rung brings the advice of the review model, or the `error` that ended the run. An event
    // without `action` comes from the older stall guard, which only counted its `warnings`. A rung the run climbs on
    // its own (nudge, replan, consult) goes to the side panel; the conversation keeps only the question to the owner and
    // the stop, which change what the owner sees (item 1117).
    stall(scope, record) {
      const data = record.data;
      if (data.action === undefined) {
        setupLine(scope, "correction", t("timeline.correction"), "alert", t("timeline.repeated", { warning: data.warnings }), "warn");
        return;
      }
      const answers = {
        nudge: t("timeline.stallNudge"),
        replan: t("timeline.stallReplan"),
        consult: t("timeline.stallConsult"),
        ask: t("timeline.stallAsk"),
        stop: t("timeline.stallStop"),
      };
      const parts = [t("timeline.stalled", { detail: clip(data.detail, 300) }), answers[data.action]];
      if (data.error !== undefined) {
        parts.push(t("timeline.stallNoAnswer", { error: clip(data.error, 300) }));
      }
      if (data.diagnosis !== undefined) {
        parts.push(clip(data.diagnosis, 400));
      }
      const nextSteps = data.next_steps ?? [];
      if (nextSteps.length > 0) {
        parts.push(t("timeline.stallNext", { steps: nextSteps.map((step, index) => `${index + 1}. ${clip(step, 300)}`).join(" ") }));
      }
      const ends = data.action === "stop" || data.error !== undefined;
      if (ends) {
        note(scope, record.ts, "alert", parts.join(" "), "bad");
      } else if (data.action === "ask") {
        note(scope, record.ts, "alert", parts.join(" "), "warn");
      } else {
        setupLine(scope, "correction", t("timeline.correction"), "alert", parts.join(" "), "warn");
      }
    },
  };

  function push(record) {
    let scope = scopes.get(record.run_id);
    if (scope === undefined) {
      scope = childScope(record.run_id, record.kind === "run_queued" ? record.data : { goal: "", parent_run_id: rootRunId }, record.ts);
    }
    const handler = handlers[record.kind];
    if (handler !== undefined) {
      handler(scope, record);
    }
    onGrow();
  }

  // What the row of the delegated run `runId` keeps up to date for its card, null for a run without a row here.
  const helper = (runId) => scopes.get(runId)?.panel?.helper ?? null;
  // The statuses of the run's helpers, in the order they started, a bot sent work again once, as its newest run stands
  // (item 2259).
  const helperStatuses = () => oneEach([...scopes.values()].filter((scope) => scope.panel?.helper !== undefined)).map((scope) => scope.panel.helper.status);
  // The statuses of those the run stopped waiting for (item 1351).
  const helperReleased = () =>
    oneEach([...scopes.values()].filter((scope) => released.has(scope.runId) && scope.panel?.helper !== undefined)).map(
      (scope) => scope.panel.helper.status,
    );
// What the subagents that work do now, one line each, in the order they started: who works on it (item 2760: the face
// it wears and the bot's name, or "Helper"), its job and what it does ("Running swift test").
const helperNow = () =>
  [...liveChildren]
    .filter((scope) => scope.panel !== null)
    .map((scope) => ({
      actor: scope.actorId,
      name: workerName(scope.agentName),
      job: clip(shortPaths(scope.panel.helper.goal), GOAL_CHARS),
      words: scope.panel.helper.words ?? t("timeline.starting"),
    }));
  return {
    element,
    push,
    tick,
    settle,
    knows: (runId) => scopes.has(runId),
    helper,
    helperStatuses,
    helperReleased,
    helperNow,
    rootOpenCalls: () => [...rootOpen.values()],
    draft: (record) => drafts.get(record.id)?.update(record),
    // The chat is left: what its cards hold of the page goes, the charts of helper rows never opened among them.
    dispose: () => richCards.dispose(),
  };
}
