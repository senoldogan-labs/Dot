// What a conversation holds outside one run: the runs before it in the thread, each as the question and its answer, so a
// follow-up reads as the next turn of one chat.

import { t } from "./i18n.js";
import { api, query } from "./api.js";
import { visibleInConversation } from "./chatnoise.js";
import { messageWords } from "./answerwords.js";
import { compact, el, repeatsAnswer } from "./dom.js";
import { icon } from "./icons.js";
import { foldSteps, PHONE } from "./layout.js";
import { DRAWN_TURNS, openingStart } from "./historywindow.js";
import { answerMessage, besideLine, chatNoteLine, scopeLine,
  needsAside, outcomeOf, routineMessage, scheduleLine, showDotReaction, showMessageFiles, showMessagePicks, userMessage } from "./messages.js";
import { chatCardRenderer } from "./chatcards.js";
import { ROUTINE_SOURCES } from "./routinewords.js";
import { pageCard } from "./pageframe.js";
import { prose } from "./prose.js";
import { helperReportFrom } from "./helperreport.js";
import { reportNote, taskResultLine, workReportNote } from "./reportnote.js";
import { workReportOf } from "./workreport.js";
import { sayFoot, stepMessage } from "./reactions.js";
import { asksWhileUnverified } from "./runoutcome.js";
import { GENERATED_PICTURE_TOOL, madePictures, narrates, pictureCard, showPictures, stepGroups, thoughtRow, toolRow } from "./tools.js";
import { firstWordsPhrase } from "./workstatus.js";

// The runs of a chat read at a time (item 2115): a long chat opens with its newest page and the "Load earlier activity"
// pill above it reads the page before, as the reference app does. Measured on a chat of 300 turns: see roadmap/2115.md.
export const PAGE_RUNS = 30;
// The last turns whose tool calls are read before the page is drawn (items 374 and 708), side by side: they stand right
// above the run's own, where a chat opens and goes on from when a message is sent, so they are there whole instead of
// growing in under the reader, which moved the page for most of a second as it opened. Older turns read theirs as they
// come near what is seen. A chat draws exactly these turns as it opens (DRAWN_TURNS, historywindow.js): the newest of the
// page is whole on the first paint, and the rest of the page it read waits for "Load earlier activity" (items 2633 and
// 2673).
const READ_FIRST = DRAWN_TURNS;
const OPS_MARGIN = "800px";
// The most helper runs the chat's bots' ends are read from: every run of the chat's helpers, not only the newest of each
// bot's chat, so each failed attempt is told (item 2738). It is the most the helpers' route gives (`MOST_HELPER_RUNS`
// in server/views.py; tests/unit/test_helper_limits.py holds them equal). Dot Next's view reads fewer
// (`MOST_HELPERS` in server/thread_sync.py) and says why.
const HELPER_RUNS = 200;
// The events of a run are read this many at a time (the most `GET /runs/{id}/events` gives).
const EVENTS_PAGE = 2000;
const FINISH_TOOL = "finish";
// The calls whose row shows only once they are refused, as on the run's own page: a finish, and a reaction (item 664).
const QUIET_TOOLS = new Set([FINISH_TOOL, "react"]);
const FINISHED = new Set(["done", "failed", "cancelled"]);
// The source of a run that goes on from where the run before it was cut off (agent/resume.py): its goal is that run's
// goal, so it is not shown as asked again.
export const RESUME_SOURCE = "resume";
// The source of a run that tells the chat that its command in the background ended (item 229).
export const BACKGROUND_SOURCE = "background";
// The source of a run that goes on with the lead's chat when a work order it gave came back at rest (item 1075): its
// goal is Dot's note, not the owner's message.
export const WORK_ORDER_SOURCE = "work_order";
// The source of a run a helper's report started (item 1351): its goal is Dot's note with the report, not the owner's.
export const HELPER_REPORT_SOURCE = "helper_report";
// The source of an agent's first meeting with the owner (item 993, agent/welcome.py): its goal is Dot's words for that
// meeting, not the owner's, so the conversation draws none.
export const WELCOME_SOURCE = "welcome";

/** Whether `run` follows up a reaction of yours (item 844): its goal is Dot's words for the reaction, which stands as a
 * chip on the message reacted to, so the conversation draws no message of yours for it, as a messaging app sends none.
 */
export function followsReaction(run) {
  return typeof run.follows_reaction === "string";
}

/** The runs of a thread that the user started, oldest first; delegated runs belong to the run that delegated them.
 * `runs` lists newest first, so it is turned round before the stable sort by when each began: runs begun at the same
 * instant keep the order they were made in (item 3636). */
function conversation(runs) {
  return runs
    .toReversed()
    .filter((candidate) => candidate.parent_run_id === null)
    .toSorted((a, b) => a.created_at - b.created_at);
}

/** The cursor a page of earlier runs is read from: when the oldest run held began, and the opaque token the daemon
 * gave that run (`cursor`), sent back as it was given so runs begun at the same instant as it are read too (item
 * 3636). A run kept by an older build holds no token: the time alone is sent, as before. */
function cursorOf(run) {
  return { before: run.created_at, cursor: typeof run.cursor === "string" ? run.cursor : null };
}

/**
 * The runs before `run` in its thread `threadId`, as `{ earlier, read, cut, from, threadId }` (oldest first): the newest `PAGE_RUNS` runs before
 * it in the list's order (`GET /runs?before=&before_cursor=`, items 1360 and 3636), so a run opened from a link, however old, opens with the turns right
 * before it. A delegated run stands alone: the list is empty. `read` holds what the last turns did (`READ_FIRST`), a
 * run's id to `{ events }`, or to `{ error }`, why they could not be read. `cut` says that the chat may have runs before
 * those read, which the pill above the turns reads (`earlierTurns`) from the cursor `from`, the oldest run read.
 * `ended` are the ends of the chat's bots' runs that failed or were stopped, which an earlier turn draws (item 2738).
 * Nothing more is read once `signal` aborted.
 */
export async function loadHistory(run, signal) {
  if (run.parent_run_id !== null) {
    return { earlier: [], read: new Map(), cut: false, from: cursorOf(run), threadId: run.thread_id, ended: [] };
  }
  const { earlier, cut, from } = await earlierPage(run.thread_id, cursorOf(run), signal);
  const last = earlier.slice(-READ_FIRST).filter((past) => FINISHED.has(past.status));
  const [settled, ended] = await Promise.all([
    Promise.allSettled(last.map((past) => allEvents(past.id, signal))),
    earlier.length === 0 ? [] : botEnds(run.thread_id, signal),
  ]);
  const read = new Map();
  last.forEach((past, index) => {
    const outcome = settled[index];
    if (outcome.status === "rejected") {
      read.set(past.id, { error: outcome.reason });
    } else if (outcome.value !== null) {
      read.set(past.id, { events: outcome.value });
    }
  });
  return { earlier, read, cut, from, threadId: run.thread_id, ended };
}

/**
 * The ends of the bot runs of the chat `threadId` that failed or were stopped (item 2719), as an earlier turn draws them
 * (item 2738): each the run, the run of the chat that handed it the part, its bot's name and how it ended. A helper that
 * is no bot's message names none (`agent_name`, item 553) and has no line.
 */
async function botEnds(threadId, signal) {
  const helpers = await api.get(`/threads/${encodeURIComponent(threadId)}/helpers${query({ limit: HELPER_RUNS })}`, { signal });
  return helpers
    .filter(
      (helper) =>
        (helper.status === "failed" || helper.status === "cancelled") &&
        typeof helper.agent_name === "string" &&
        helper.agent_name !== "",
    )
    .map((helper) => ({
      runId: helper.id,
      parentId: helper.parent_run_id,
      name: helper.agent_name,
      status: helper.status,
      at: helper.finished_at ?? helper.created_at,
    }));
}

/** The page of the chat `threadId`'s runs before the cursor `from` (`cursorOf`): its own runs oldest first, whether
 * runs may be left before them (a whole page came), and the cursor of the oldest run of the page. */
async function earlierPage(threadId, from, signal) {
  const found = await api.get(
    `/runs${query({ thread_id: threadId, before: from.before, before_cursor: from.cursor, limit: PAGE_RUNS })}`,
    { signal },
  );
  const oldest = found.at(-1);
  return { earlier: conversation(found), cut: found.length === PAGE_RUNS, from: oldest ? cursorOf(oldest) : from };
}

/**
 * What opens a run that tells its chat that a command in the background ended (item 229): Dot wrote it, not the
 * owner, so it reads as a note, its first line, which says which command ended and how.
 */
export function backgroundNote(goal) {
  return el("div", { class: "note background-note" }, icon("terminal"), el("span", null, goal.split("\n")[0]));
}

/** What opens a run that a work order coming back started in the lead's chat (item 1075): Dot's note, as a note. */
export function workOrderNote(goal) {
  return el("div", { class: "note background-note" }, icon("users"), el("span", null, goal.split("\n")[0]));
}

/** Every event of the run `runId`, a page at a time after the last one read; null once `signal` aborted (the page
 * went), when what is read is not wanted any more. */
async function allEvents(runId, signal) {
  const events = [];
  let after = 0;
  for (;;) {
    if (signal.aborted) {
      return null;
    }
    const page = await api.get(`/runs/${runId}/events${query({ after, limit: EVENTS_PAGE })}`, { signal });
    events.push(...page);
    if (page.length < EVENTS_PAGE) {
      return events;
    }
    after = page[page.length - 1].id;
  }
}

/** What a run said and ran, read and drawn into the turn's `flow`; nothing is drawn once `signal` aborted. `bots` are
 * the ends of the chat's bots' runs that failed or were stopped (`loadHistory`), of which this turn's are drawn. */
async function fillFlow(past, flow, asked, signal, reactions, onRead, bots) {
  let events;
  try {
    events = await allEvents(past.id, signal);
  } catch (error) {
    flowNotShown(past, flow, error);
    return;
  }
  if (events !== null && !signal.aborted) {
    drawRead(past, flow, asked, events, reactions, signal, bots);
    onRead(events);
  }
}

/** Draws what was read of a run into the turn's `flow`. A failure to read or to draw it says why, with the way to the
 * run: the turn keeps its question and its answer. */
function drawRead(past, flow, asked, events, reactions, signal, bots) {
  try {
    drawFlow(past, flow, asked, events, reactions, signal, bots);
  } catch (error) {
    flowNotShown(past, flow, error);
  }
}

function flowNotShown(past, flow, error) {
  console.error("what an earlier run did could not be shown", { run: past.id, error });
  flow.replaceChildren(
    el(
      "div",
      { class: "note" },
      icon("alert"),
      el("span", null, t("history.whatThisTaskDidCould", { message: error.message })),
      el("a", { class: "small", href: `#/runs/${past.id}` }, t("history.openTask")),
    ),
  );
  flow.hidden = false;
}

/** A message you sent a turn while it worked, with the reaction `reaction` Dot put on it (null for none). */
function placedPage(page) {
  const card = pageCard(page.id, page.title);
  card.dataset.message = page.message;
  return card;
}

function steerMessage(block, reaction) {
  const message = userMessage({ text: block.steer.text, sentAt: block.steer.sentAt, files: block.steer.files, editFromHere: null, id: block.steer.id });
  if (reaction !== null) {
    showDotReaction(message, reaction);
  }
  return message;
}

/** What a run said and ran, in the order it happened (item 374): its words, the calls of the stretch that followed,
 * its words again — the answer itself is the turn's message, so a line that only repeats it is left out. `events`
 * are all its events, so a call without a result was cut off. The files and picks its message came with go under
 * `asked`, the turn's message, and a message that steered the run stands where it came (item 403), as on the run's
 * own page. What the run said stands with the button and the chips of the reactions (item 586) when `reactions` is given.
 * `signal` ends with the page. `bots` are the ends of the chat's bots' runs that failed or were stopped (item 2738):
 * this turn's are drawn where they came, as the open page's timeline draws them (item 2719). */
function drawFlow(past, flow, asked, events, reactions, signal, bots) {
  // The charts of its cards are let go with the page (item 2708).
  const richCards = chatCardRenderer(signal);
  const answer = (past.result ?? "").trim();
  const blocks = [];
  let batch = null;
  // The calls waiting for their results, with the stretch they are in; a finish waits apart, and shows only when it
  // was refused, as on the run's own page.
  const open = new Map();
  const finishing = new Map();
  const steps = stepGroups(!foldSteps());
  const stepRun = () => {
    if (batch === null) {
      batch = el("div", { class: "step-run" });
      blocks.push({ steps: batch });
    }
    return batch;
  };
  const place = (tool, args) => {
    const row = toolRow({ tool, args, runId: null });
    stepRun().append(row.node);
    return row;
  };
  const message = asked?.classList.contains("user-message") ? asked : null;
  // The files and picks of the message go in with the flow, inside keepPlace's change: a browser without scroll
  // anchoring would otherwise see the reader's text pushed down by their height.
  let files = null;
  let picks = null;
  // The replies the run's answer restates, by their steps, as its end names them (item 620).
  const restated = new Set(events.find((event) => event.kind === "run_finished")?.data.restated ?? []);
  // Dot's reaction (item 664) stands on the latest message of yours when it came: the turn's own, or a steer since.
  let reaction = null;
  let reactedTo = null;
  // The ends of the chat's bots' runs of this turn, by when they came, none of an attempt a work order's report tells
  // (item 2588): the report says how it ended, so its line would be the same end twice.
  const reported = new Set(
    events
      .flatMap((event) => (event.kind === "steer" ? [workReportOf(event.data)?.attemptRunId] : []))
      .filter((id) => typeof id === "string"),
  );
  const alone = bots.filter((end) => end.parentId === past.id && !reported.has(end.runId)).sort((a, b) => a.at - b.at);
  let nextEnd = 0;
  const placeEnds = (ts) => {
    while (nextEnd < alone.length && alone[nextEnd].at <= ts) {
      batch = null;
      blocks.push({ ended: alone[nextEnd] });
      nextEnd += 1;
    }
  };
  for (const event of events) {
    placeEnds(event.ts);
    // A compaction is not a turn of the conversation: one short line, and its record under the details toggle.
    if (!visibleInConversation(event)) {
      batch = null;
      blocks.push({ internal: event });
      continue;
    }
    if (event.kind === "first_words") {
      // Dot's first words (item 2018), in every way of showing the work; the main model's line takes the place of the words
      // said at once, and the turn's own words take theirs (item 2573, below).
      const first = blocks.find((block) => block.first !== undefined);
      if (first === undefined) {
        blocks.push({ first: firstWordsPhrase(event.data.text ?? "") });
      } else {
        first.first = firstWordsPhrase(event.data.text ?? "");
      }
      continue;
    }
    if (event.kind === "narration") {
      // A call's line is the live line's alone (owner 2026-11-27): never one of the conversation's messages.
      continue;
    }
    if (event.kind === "assistant") {
      if (typeof event.data.thinking === "string" && event.data.thinking !== "") {
        const thought = thoughtRow(t("timeline.thought"));
        thought.text.textContent = event.data.thinking;
        stepRun().append(thought.node);
      }
      const said = (event.data.text ?? "").trim();
      // Only words drawn tell the step's calls: those the answer restates are not drawn here.
      if (said !== "" && !restated.has(event.data.step) && !repeatsAnswer(said, answer)) {
        batch = null;
        blocks.push({ say: said, step: event.data.step, progress: narrates(event.data.tool_calls ?? []) });
      }
    } else if (event.kind === "attachments" && message !== null) {
      files = event.data.files;
    } else if (event.kind === "picks" && message !== null) {
      picks = event.data;
    } else if (event.kind === "steer" && event.data.source === "task_result") {
      // A task's result handed to this chat (item 2759) is Dot's line, never your message, as on the run's own page.
      batch = null;
      blocks.push({ taskResult: event.data });
    } else if (event.kind === "steer" && workReportOf(event.data) !== null) {
      // A work order that came back (item 2451) is Dot's note, folded, as on the run's own page.
      batch = null;
      blocks.push({ report: workReportOf(event.data) });
    } else if (event.kind === "steer") {
      // Dot's note about a reaction of yours (item 586) is no line of the conversation, as on the run's own page: the
      // chips under the message say what you put on it.
      if (event.data.reaction !== undefined) {
        continue;
      }
      // An answer to a question the run left (item 2332): the question's own line shows it, so it is not drawn twice.
      if (event.data.question_id !== undefined) {
        continue;
      }
      batch = null;
      // Dot's words that you did a step kept for you (item 482) are no message of yours; the queued follow-up of a
      // reaction that you sent on with Steer is (item 586): its note holds your words, and they stand as your message.
      blocks.push(
        event.data.owner_text !== undefined
          ? { steer: { text: event.data.owner_text, files: event.data.files ?? [], sentAt: event.ts, id: `e:${event.id}` } }
          : event.data.vouches === false
            ? { kept: event.data.text }
            : { steer: { text: event.data.text, files: event.data.files ?? [], sentAt: event.ts, id: `e:${event.id}` } },
      );
    } else if (event.kind === "schedule_made") {
      // A schedule the turn made (item 665) is a line of the conversation where it came, as on the run's own page.
      batch = null;
      blocks.push({ schedule: event.data });
    } else if (event.kind === "scope_added") {
      // Hosts the turn added to a program's scope (item 2215): a line of the conversation with Remove.
      batch = null;
      blocks.push({ scoped: event.data });
    } else if (event.kind === "started_beside") {
      // A request of its own the owner sent as it worked, started in a chat of its own (item 915): a line here.
      batch = null;
      blocks.push({ beside: event.data });
    } else if (event.kind === "chat_note") {
      // A note a run of another chat sent to the run at work here (item 957): Dot's words, a line of the conversation.
      batch = null;
      blocks.push({ noted: event.data });
    } else if (event.kind === "steer_seen") {
      // The run read the message of yours just before (item 2945): its 👋 stands on that message, whatever stands on a
      // later one.
      const read = [...blocks].reverse().find((block) => block.steer !== undefined);
      if (read !== undefined) {
        read.seen = event.data.reaction;
      }
    } else if (event.kind === "dot_reaction") {
      reaction = event.data.reaction;
      reactedTo = [...blocks].reverse().find((block) => block.steer !== undefined) ?? null;
    } else if (event.kind === "cards_shown") {
      batch = null;
      const node = richCards.show(event);
      if (node !== null) {
        blocks.push({ cards: node });
      }
    } else if (event.kind === "page_shown") {
      // A page the run showed (`show_page`, item 193) stands where it came, in its frame, as on the run's own page.
      batch = null;
      blocks.push({ page: { id: event.data.page_id, title: event.data.title, message: `e:${event.id}` } });
    } else if (event.kind === "tool_call" && QUIET_TOOLS.has(event.data.tool)) {
      finishing.set(event.data.call_id, event.data.args);
    } else if (event.kind === "tool_call") {
      open.set(event.data.call_id, place(event.data.tool, event.data.args));
    } else if (event.kind === "tool_result") {
      const refused = finishing.get(event.data.call_id);
      if (refused !== undefined) {
        finishing.delete(event.data.call_id);
        if (event.data.ok) {
          continue;
        }
        open.set(event.data.call_id, place(event.data.tool ?? FINISH_TOOL, refused));
      }
      const entry = open.get(event.data.call_id);
      if (entry !== undefined) {
        entry.finish(event.data);
        if (event.data.ok) steps.finish(entry.node, event.data.tool);
        open.delete(event.data.call_id);
      }
      // A picture the run made stands where it came (item 1969), as on the run's own page.
      if (event.data.ok && event.data.tool === GENERATED_PICTURE_TOOL) {
        batch = null;
        for (const name of event.data.images) {
          blocks.push({ picture: name });
        }
      }
    }
  }
  placeEnds(Infinity);
  for (const row of open.values()) row.settle();
  // Dot's first words held the place of what the turn says (item 2573): once it said words of its own as a message, or
  // has an answer, they are not drawn, so one message of Dot's answers yours.
  const spoke = answer !== "" || blocks.some((block) => block.say !== undefined && !block.progress);
  const nodes = blocks.filter((block) => !(spoke && block.first !== undefined)).map((block) =>
    block.first !== undefined
      ? el("div", { class: "turn-told say-first", role: "article", "aria-label": t("outcome.update") }, prose(block.first))
      : block.ended !== undefined
      ? botEndedNote(block.ended)
      : block.internal !== undefined
      ? internalRecord(block.internal)
      : block.cards !== undefined
      ? block.cards
      : block.page !== undefined
      ? placedPage(block.page)
      : block.picture !== undefined
      ? pictureCard(block.picture)
      : block.schedule !== undefined
      ? scheduleLine(block.schedule)
      : block.scoped !== undefined
      ? scopeLine(block.scoped)
      : block.beside !== undefined
      ? besideLine(block.beside)
      : block.noted !== undefined
      ? chatNoteLine(block.noted)
      : block.report !== undefined
      ? workReportNote(block.report)
      : block.taskResult !== undefined
      ? taskResultLine(block.taskResult, "")
      : block.steer !== undefined
      ? steerMessage(block, block === reactedTo ? reaction : (block.seen ?? null))
      : block.kept !== undefined
      ? el("div", { class: "note" }, icon("hand"), el("span", null, block.kept))
      : block.say === undefined
        ? block.steps
        : el("div", { class: block.progress ? "turn-say say-progress" : "turn-say", role: "article", "aria-label": block.progress ? t("outcome.update") : t("outcome.message") }, prose(block.say), reactions === null ? null : sayFoot(reactions, past.id, stepMessage(block.step))),
  );
  keepPlace(flow, () => {
    if (files !== null) {
      showMessageFiles(message, files);
    }
    if (picks !== null) {
      showMessagePicks(message, picks);
    }
    if (reaction !== null && reactedTo === null && message !== null) {
      showDotReaction(message, reaction);
    }
    flow.replaceChildren(...nodes);
    flow.hidden = nodes.length === 0;
  });
}

/** One line of an earlier turn for a bot's run that ended failed or was stopped (item 2738), as the open page's
 * timeline draws it (item 2719): "Scout failed" or "Scout was stopped", from the bot's run as the chat's helpers list
 * it. */
function botEndedNote(end) {
  const failed = end.status === "failed";
  const line = el(
    "div",
    { class: failed ? "note bad" : "note" },
    icon(failed ? "alert" : "stop"),
    el("span", null, t(failed ? "timeline.botFailed" : "timeline.botStopped", { name: end.name })),
  );
  line.dataset.agentEnded = end.status;
  return line;
}

/** A compaction as it stands in an earlier turn: a line says the chat was shortened, and its sizes wait for the details
 * toggle. */
function internalRecord(event) {
  const data = event.data ?? {};
  const words =
    typeof data.tokens_before === "number" && typeof data.tokens_after === "number"
      ? t("timeline.compactedSized", { before: compact(data.tokens_before), after: compact(data.tokens_after) })
      : t("timeline.compacted");
  const record = el("div", { class: "chat-internal" }, el("p", { class: "small muted" }, words));
  return el("div", { class: "compaction" }, el("p", { class: "compaction-notice" }, t("timeline.condensed")), record);
}

/** The box the conversation scrolls in: its own on a phone (`html.chat-shell` within the phone's width, run.css), else
 * null for the window. A chat's page holds `chat-shell` at every width, and on a wider window its box does not scroll
 * and is as tall as all the turns: taken for the box, every turn was near what is seen, and every one of them was read
 * and drawn in as the chat opened, which moved the page for a second (item 708). */
function scrollBox(node) {
  return PHONE.matches && document.documentElement.classList.contains("chat-shell") ? node.closest(".run-thread") : null;
}

/** Lets `turn`, laid out while its work filled in, be skipped again (item 1165), two frames on: the first lays it
 * out with its work and keeps its height, so the skipped turn is as tall as the drawn one. */
function skippableAgain(turnNode) {
  requestAnimationFrame(() => requestAnimationFrame(() => turnNode.style.removeProperty("content-visibility")));
}

/** The first element after `node` in the page: its next sibling, or its parent's, and so on up. */
function following(node) {
  for (let at = node; at !== null; at = at.parentElement) {
    if (at.nextElementSibling !== null) {
      return at.nextElementSibling;
    }
  }
  return node;
}

/** `change()` grows `part`: fills a turn's flow, or adds to its answer. When it grows above what is seen, the
 * conversation scrolls by as much as what follows it moved, so what is read stays where it was; a browser that kept
 * the place itself (scroll anchoring) moved nothing, and nothing is scrolled. WebKit says it anchors and, with earlier
 * turns skipped (item 1165), did not: the move is measured in every browser. What grows where it is seen grows in
 * place. */
function keepPlace(part, change) {
  const box = scrollBox(part);
  const seenFrom = box === null ? 0 : box.getBoundingClientRect().top;
  const follows = following(part);
  const before = follows.getBoundingClientRect().top;
  // Where `part` ends: its own foot, or, while it is hidden and has none, where what follows it starts. The gap between
  // two turns standing just inside the top of what is seen is no part seen: what grows above it moved what was read.
  const shown = part.getBoundingClientRect();
  const ends = shown.height === 0 ? before : shown.bottom;
  change();
  if (ends > seenFrom) {
    return;
  }
  const moved = follows.getBoundingClientRect().top - before;
  if (moved === 0) {
    return;
  }
  if (box === null) {
    window.scrollBy(0, moved);
  } else {
    box.scrollTop += moved;
  }
}

/** Fills a turn's operations once it comes near what is seen, once: near the window, or on a phone near the box the
 * conversation scrolls in, which the turn is in once the page stands. The watch ends with the page (`signal`). */
function whenNear(element, ops, asked, run, signal, reactions, onRead, bots) {
  requestAnimationFrame(() => {
    if (signal.aborted) {
      return;
    }
    const watch = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          watch.disconnect();
          // Laid out while its work fills in (item 1165): a turn skipped as it grows keeps its last height and grows
          // later, nearer, where neither scroll anchoring nor `keepPlace` sees it. It may be skipped again once a
          // frame kept its new height.
          element.style.contentVisibility = "visible";
          void fillFlow(run, ops, asked, signal, reactions, onRead, bots).finally(() => skippableAgain(element));
        }
      },
      { root: scrollBox(element), rootMargin: OPS_MARGIN },
    );
    watch.observe(element);
    signal.addEventListener("abort", () => watch.disconnect(), { once: true });
  });
}

/** One earlier run as what was asked, what it did and how it ended; a run still going keeps the foot of its message back.
 * What the run did is drawn at once when `known` holds it (`loadHistory`'s `read`: `{ events }`, or `{ error }`), else
 * read once the turn comes near what is seen. The answer and what the run said have the reactions' button and chips
 * (item 586) when `reactions` is given. `signal` ends with the page. `bots` are the chat's bots' runs that failed or
 * were stopped, of which this turn's are drawn (item 2738). */
function turn(past, editFromHereOf, known, signal, reactions, bots, branchOf) {
  const href = `#/runs/${past.id}`;
  const ended = FINISHED.has(past.status);
  const ops = el("div", { class: "turn-ops", hidden: true });
  const answerAs = (status, needs = "") =>
    answerMessage({
      actorId: past.agent_id ?? "dot",
      status,
      needs,
      text: past.result,
      endedAt: past.finished_at,
      startedAt: past.created_at,
      href: null,
      reactions,
      runId: past.id,
      id: `r:${past.id}`,
      branch: status === "done" ? branchOf(past) : null,
    });
  let answer = ended
    ? answerAs(outcomeOf(past.status, "", false, past.end_reason))
    : el("div", { class: "note" }, icon("clock"), el("span", null, t("history.thisTaskIsStillGoing")), el("a", { class: "small", href }, t("history.openTask")));
  // Once the run's events are read: a run that stopped for what only the owner gives waits on them, and says what
  // (item 1061), where its stored status alone said it failed. The pages it read stay in its work log, not under the
  // answer (item 2665). What does change the answer goes in where it may be above what is read, so its place is kept
  // (item 708, as for the flow).
  const onRead = (events) => {
    if (!ended) {
      return;
    }
    const finished = events.find((event) => event.kind === "run_finished");
    const needs = typeof finished?.data.needs === "string" ? finished.data.needs.trim() : "";
    const waiting = finished?.data.waiting === true;
    const waits = outcomeOf(past.status, needs, waiting, past.end_reason) !== outcomeOf(past.status, "", false, past.end_reason);
    // A run that ended not verified (item 2096) or partly done (item 2581) keeps what it needs from the owner after its
    // answer, as the live page draws it: its outcome is not verified either way, so the needs are not told by the
    // outcome. Both go in one block, the status its title, not in two (item 2837).
    const stored = outcomeOf(past.status, "", false, past.end_reason);
    const unverifiedNeeds = asksWhileUnverified(stored, needs);
    // The pictures the run made, in one strip under its answer (item 2432).
    const pictures = madePictures(past.id, events);
    if (!waits && !unverifiedNeeds && pictures.length === 0) {
      return;
    }
    keepPlace(answer, () => {
      if (unverifiedNeeds) {
        // The answer is drawn again without the status block over it: the one block after it says the status and the ask.
        const askedAnswer = answerAs(stored, needs);
        answer.replaceWith(askedAnswer, needsAside(needs, stored));
        answer = askedAnswer;
      }
      if (waits) {
        const waitingAnswer = answerAs(outcomeOf(past.status, needs, waiting, past.end_reason));
        if (needs === "") {
          answer.replaceWith(waitingAnswer);
        } else {
          answer.replaceWith(waitingAnswer, needsAside(needs));
        }
        answer = waitingAnswer;
      }
      showPictures(answer, pictures);
    });
  };
  const asked = followsReaction(past) || past.source === WELCOME_SOURCE
    ? null
    : past.source === RESUME_SOURCE
      ? el("div", { class: "note restart-note" }, icon("bolt"), el("span", null, t("history.continuedWhereTheTaskAbove")))
      : past.source === BACKGROUND_SOURCE
        ? backgroundNote(past.goal)
        : past.source === HELPER_REPORT_SOURCE
          ? reportNote(helperReportFrom({}, past.goal))
          : past.source === WORK_ORDER_SOURCE
            ? workOrderNote(past.goal)
            : ROUTINE_SOURCES.has(past.source)
              ? routineMessage({ goal: past.goal, threadId: past.thread_id })
              : userMessage({
                  text: messageWords(past.goal),
                  sentAt: past.created_at,
                  files: [],
                  editFromHere: editFromHereOf(past),
                  id: `u:${past.id}`,
                });
  const element = el("section", { class: ended ? "turn" : "turn turn-working", dataset: { galleryRun: past.id } }, asked, ops, answer);
  if (ended) {
    if (known !== undefined) {
      if ("error" in known) {
        flowNotShown(past, ops, known.error);
      } else {
        drawRead(past, ops, asked, known.events, reactions, signal, bots);
        onRead(known.events);
      }
    } else {
      whenNear(element, ops, asked, past, signal, reactions, onRead, bots);
    }
  }
  return element;
}

/**
 * The earlier turns of the conversation (`loadHistory`'s `{ earlier, read, cut, from, threadId }`) as one block, or null when there
 * are none. `editFromHereOf(run)` gives what rewinds the chat to before the message of an earlier run (item 282), or null
 * where it cannot be; `signal` ends with the page, and what the turns read with it. `reactions` are the page's reactions
 * of the chat (reactions.js), whose button and chips stand under the messages of the turns (item 586); null for none.
 * `branchOf(run)` gives what starts a new chat from the answer of an earlier run (item 2862), or null where it cannot.
 * A chat draws its newest `DRAWN_TURNS` turns (items 2633 and 2673), the ones at its foot whole from the work
 * `loadHistory` read before the page was drawn, not every turn the page read; the rest is held for "Load earlier
 * activity" (`earlierPill`). `ended` (the history's) are the ends of the chat's bots' runs that failed or were stopped,
 * which each turn among them draws (item 2738).
 */
export function earlierTurns({ earlier, read, cut, from, threadId, ended: bots = [] }, editFromHereOf, signal, reactions = null, branchOf = (/** @type {any} */ _past) => null) {
  if (earlier.length === 0 && !cut) {
    return null;
  }
  const start = openingStart(earlier, DRAWN_TURNS);
  const history = el(
    "div",
    { class: "history", role: "region", "aria-label": t("history.earlierInThisConversation") },
    earlier.slice(start).map((past) => turn(past, editFromHereOf, read.get(past.id), signal, reactions, bots, branchOf)),
  );
  const held = earlier.slice(0, start);
  if (held.length > 0 || cut) {
    // Also above a page of helpers' runs alone, which draws no turn: the runs before it are still read.
    history.prepend(earlierPill({ history, threadId, from, held, cut, editFromHereOf, signal, reactions, bots, branchOf }));
  }
  markInternal(history);
  skipWhenSized(history, signal);
  return history;
}

/**
 * Says on the earlier turns `history` what they hold that the style sheets show the conversation by, without a `:has()`
 * over the page (item 2202): an internal record (`data-internal`, the toggle of the conversation's details in app.css)
 * and a group of steps or a thought (`data-steps`, the way to the steps in run.css).
 * @param {HTMLElement} history
 */
function markInternal(history) {
  if (history.querySelector(".chat-internal") !== null) {
    history.dataset.internal = "";
  }
  if (history.querySelector(".step-run") !== null) {
    history.dataset.steps = "";
  }
}

/**
 * The quiet pill above the turns of a chat that has turns held or runs before those shown (as the reference app's
 * "Load earlier activity"): a click draws the turns the page already holds, oldest first, above those shown, what is
 * read staying where it is (`prependKeepingPlace`); once those are drawn it reads the page of runs before `from`
 * (`PAGE_RUNS`) and draws them. The pill goes once no runs are left. Coming into sight after the reader scrolled (a
 * wheel, a touch, a key) draws them too, so scrolling up goes on into the older turns. A failed read says why on the
 * pill, and a click tries again.
 */
function earlierPill({ history, threadId, from, held, cut, editFromHereOf, signal, reactions, bots, branchOf }) {
  const words = el("span", null, t("history.loadEarlier"));
  const pill = el("button", { class: "load-earlier", type: "button" }, icon("chevronUp"), words);
  // The runs read but not drawn yet, oldest first; the oldest run read, for the page before; and whether runs may be
  // left before those.
  let waiting = held;
  let oldest = from;
  let more = cut;
  let reading = false;
  const readPage = async () => {
    if (reading || signal.aborted) {
      return;
    }
    reading = true;
    pill.disabled = true;
    words.textContent = t("history.loadingEarlier");
    try {
      let older = waiting;
      waiting = [];
      if (older.length === 0) {
        if (!more) {
          watch.disconnect();
          pill.remove();
          return;
        }
        const page = await earlierPage(threadId, oldest, signal);
        if (signal.aborted) {
          return;
        }
        oldest = page.from;
        older = page.earlier;
        more = page.cut;
      }
      if (older.length > 0) {
        const turns = older.map((past) => turn(past, editFromHereOf, undefined, signal, reactions, bots, branchOf));
        prependKeepingPlace(history, pill, turns, signal);
        markInternal(history);
      }
      if (waiting.length === 0 && !more) {
        watch.disconnect();
        pill.remove();
        return;
      }
      words.textContent = t("history.loadEarlier");
    } catch (error) {
      if (signal.aborted) {
        return;
      }
      console.error("earlier activity could not be read", { thread: threadId, before: oldest, error });
      words.textContent = t("history.earlierFailed", { problem: error.message });
    } finally {
      reading = false;
      pill.disabled = false;
    }
  };
  pill.addEventListener("click", () => void readPage());
  // Scrolling up to the pill reads on, once the reader moved the page themselves: a chat opens at its foot, and a page
  // laid out before it got there must not read pages on its own.
  let scrolled = false;
  const moved = () => {
    scrolled = true;
  };
  for (const kind of ["wheel", "touchmove", "keydown"]) {
    window.addEventListener(kind, moved, { passive: true, signal });
  }
  const watch = new IntersectionObserver((entries) => {
    if (scrolled && entries.some((entry) => entry.isIntersecting)) {
      void readPage();
    }
  });
  requestAnimationFrame(() => {
    if (!signal.aborted && pill.isConnected) {
      watch.observe(pill);
    }
  });
  signal.addEventListener("abort", () => watch.disconnect(), { once: true });
  return pill;
}

/** Puts `turns` above the first turn shown in `history`, right under `pill`, so that what the reader sees stays where
 * it is: the first turn's move is measured and scrolled back by. The browser's own scroll anchoring is off meanwhile (on
 * the box the conversation scrolls in), as Chromium anchored a frame later and the page moved twice as far; WebKit's
 * does not anchor here at all (item 1165), so one way serves both. The turns are laid out once before far ones are
 * skipped again (item 1165), so each keeps its real height. */
function prependKeepingPlace(history, pill, turns, signal) {
  const anchor = pill.nextElementSibling;
  if (anchor === null) {
    pill.after(...turns);
    return;
  }
  const box = scrollBox(anchor);
  const scroller = box ?? document.scrollingElement;
  scroller.style.overflowAnchor = "none";
  delete history.dataset.sized;
  const before = anchor.getBoundingClientRect().top;
  pill.after(...turns);
  const moved = anchor.getBoundingClientRect().top - before;
  if (moved !== 0) {
    if (box === null) {
      window.scrollBy(0, moved);
    } else {
      box.scrollTop += moved;
    }
  }
  requestAnimationFrame(() =>
    requestAnimationFrame(() => {
      scroller.style.removeProperty("overflow-anchor");
      if (!signal.aborted) {
        history.dataset.sized = "";
      }
    }),
  );
}

/** Lets the browser skip laying out the turns of `history` that are far from what is seen (item 1165, app.css), once
 * every one of them was laid out in the page: its first size is seen, and a frame later, when each turn's size is
 * kept for it, `data-sized` goes on; again at every new width. Nothing is set once `signal` aborted (the page went).
 * A turn is laid out while its work fills in (`whenNear`), so that `keepPlace` sees it grow, and may be skipped again
 * after (`skippableAgain`). */
function skipWhenSized(history, signal) {
  let width = null;
  const watch = new ResizeObserver((entries) => {
    const now = entries[entries.length - 1].contentRect.width;
    if (now === width) {
      return;
    }
    width = now;
    // At a new width (a phone turned, a window narrowed) the height each turn kept is of the old one (item 1171):
    // every turn is laid out again, in the next frame (not in this callback, whose change of sizes the browser would
    // report as a loop), and a frame after that, its new height kept, the far ones are skipped again.
    requestAnimationFrame(() => {
      delete history.dataset.sized;
      requestAnimationFrame(() =>
        requestAnimationFrame(() => {
          if (!signal.aborted && width === now) {
            history.dataset.sized = "";
          }
        }),
      );
    });
  });
  watch.observe(history);
  signal.addEventListener("abort", () => watch.disconnect(), { once: true });
}

/** `act(node)` with the earlier turn `node` stands in laid out (item 1165): a turn far from what is seen is not, and
 * then Chromium gives no words of it (`innerText`) and WebKit does not scroll to it (`scrollIntoView`); the focus goes
 * to it in both. Only that turn is laid out, while `act` runs; one scrolled into sight stays laid out, as every turn in
 * sight is. Returns what `act` returns. */
export function laidOut(node, act) {
  const turnNode = node.closest(".history > .turn");
  // A turn laid out while its work fills in (`whenNear`) stays so until it is done.
  if (turnNode === null || turnNode.style.contentVisibility !== "") {
    return act(node);
  }
  turnNode.style.contentVisibility = "visible";
  try {
    return act(node);
  } finally {
    turnNode.style.removeProperty("content-visibility");
  }
}

