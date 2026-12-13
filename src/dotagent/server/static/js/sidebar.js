// The sidebar, one component on a Mac beside the page and on a phone as its drawer (items 1327 and 1328, after the reference app's):
// a head with the title; the search with three small buttons at its right (the agents' menu, a new agent, a message to
// Dot); the chats as rows of three lines in DotNext's sections (item 1920): Pinned, Needs you (what waits for the owner),
// Working (with a count and a fold), then the chats, the bots and the group chats, one list under no heading, the latest
// activity first (items 2763 and 2780), and Hidden at the very foot (the chats and the bots the owner hid); and, under it, three small buttons: the settings, Connect apps (the way to Settings › Connect apps, item 545) and the Mac's screen live. A run stops from its composer (item 289). A row whose run works says Working… in its last line and
// wears a live mark at its right, where its age stands at rest. A chat's menu (item 130) pins it, names it, copies its link, starts choosing chats with it, hides it (item 2465: under Hidden at the foot,
// a phone's swipe to the left too) and deletes it (several
// can be deleted at once); the pinned chats come first, under Pinned.
// A chat whose latest run ended after it was last seen is unread (item 131): an accent dot, until it is opened, or Mark
// read. Each chat stands once (item 202): a chat at work stands under Working, counting the runs it delegated (item 507),
// and goes back into the list once it rests; a pinned one stays under Pinned, with the same count.
// The chats a channel's messages made (item 619: the "iMessage" chat) leave the list for a section of their own at the foot
// of it, with a count and no mark (item 828); it folds like the other groups do and keeps its fold, and a search
// finds its chats as it finds the others. Dot's own chats, those of its initiative and of the schedules, are in no list
// (item 2763): one that waits for the owner or works stands in those rows like any chat, and a search finds the rest.
// The agents are a menu (item 1328), where a column of faces and a phone's rows stood: each its badge, its name and how many
// chats it has, to its conversation (item 1233), else its page; under them All agents and a new agent.

import { AGENTS_CHANGED_EVENT, ApiError, api, request, SCHEDULES_CHANGED_EVENT, sharedGet, TEAMS_CHANGED_EVENT } from "./api.js";
import { age, clip, copyText, dateTime, debounce, el, foldSearch, keepChildren, setText, visibleTicker } from "./dom.js";
import { withoutPolicyReason } from "./approvalwords.js";
import { t, tCount } from "./i18n.js";
import { goTo } from "./hop.js";
import { icon } from "./icons.js";
import { actorFace, DOT_ID, keepPhase, liven, rememberLook } from "./actors.js";
import { onAssistant } from "./assistant.js";
import { badgeCode } from "./badge.js";
import { shownOwner } from "./presence.js";
import { dotName } from "./face.js";
import { requestCompose } from "./shortcuts.js";
import { chatRowKey, sameChatRow, waitsOn } from "./rowwaits.js";
import { PHONE } from "./layout.js";
import { loopRhythm, nextFiring } from "./rhythm.js";
import { closeMenu, closeMenuLeftBehind, menuOpenedBy, openMenu, openOnHold } from "./menu.js";
import { placeWork } from "./nesting.js";
import { readFolds, writePref } from "./prefs.js";
import { isPartial, isUnverified, shownStatus } from "./runoutcome.js";
import { buildSearchFinds } from "./searchfinds.js";
import { hasNarrowedResults } from "./searchscope.js";
import { buildSettingsNav } from "./settingsnav.js";
import { deleteBot, removeTeam } from "./botremoval.js";
import { botRow, teamRow, withMenu } from "./sidebots.js";
import { chatPins, toggleChatPin } from "./chatpins.js";
import { agentsReadOnLive, askedChats, botChats, botEntries, botOfMainChat, hasUnread, listedAndHome, needsOwner, openOwnerKey, ordinaryUnread, ownersKey, READY_BOTS_HREF, teamChats, teamEntries } from "./sidebotwords.js";
import { capToggle, cappedItems } from "./sidecap.js";
import { tabAt } from "./settingstabs.js";
import { onLifecycle, onLiveRead, readFailed, readOnOpen } from "./state.js";
import { attempt, confirmDialog, toast } from "./ui.js";
import { isHiddenChat, isHiddenOwner } from "./hiding.js";
import { swipeToAct } from "./rowswipe.js";
import { startFreshWith, startFreshWithTeam } from "./fresh.js";

// The chats listed at first, the step by which "Show older chats" lists more, and the most the API lists at once.
const LIST_LIMIT = 200;
const LIST_CAP = 500;
// The moments a run changes status; a run that waits for an approval is "blocked" until it is answered.
const RELOAD_KINDS = new Set(["run_queued", "run_started", "run_finished", "approval_requested", "approval_decided", "takeover", "handback", "chat_rewound", "chat_titled"]);
// The events that move what a row says it waits on and nothing else of the list (item 2010).
const WAIT_KINDS = new Set(["helper_released", "terminals_changed"]);
// The groups above the chats: what waits for you and what works now (`GET /activity`), each hidden while empty. They
// are rows as a messaging app's (item 836), with no heading: a row says that it waits or works itself, and its group's
// name is for a screen reader.
const ACTIVITY_SECTIONS = [
  { key: "waiting", label: t("side.needsYou") },
  { key: "working", label: t("side.working") },
];
// What a chat's row says while something of it waits for the owner (item 836), in DotNext's words (item 1920): "Needs
// you", in the text's ink and the label's weight, the rest of what waits in its name for a screen reader.
const WAITS_WORDS = t("side.needsYou");
// Where Connect apps leads (item 545): the services' page of the settings (its address was under Customize until item 1336).
const CONNECTORS_PATH = "#/settings/connectors";
// Which sections at the foot the owner folded, by their ids (`imessage`), kept between visits; a fold of `chats`,
// `initiative`, `schedule`, `work`, `agents`, `bots`, `hiddenBots` or `settled` kept from before items 855, 2753, 2763
// and 2780, or of `waiting` or `working` from before item 836, whose groups no longer fold, is not read.
const FOLDS_KEY = "dot.sideFolds";
// Which sections the owner opened past their first rows (item 2281, sidecap.js), by the same ids and the list's own
// (`pinned`, `chats`, `working`), kept between visits; a `today`, `yesterday`, `week` or `older` kept from before item
// 2763, or `bots`, from before item 2780, is not read.
const OPENED_KEY = "dot.sideOpened";
// The sections at the foot of the list (item 619), by the `source` of the threads each holds (a channel's id, as the
// router makes the thread): the section's name and whether it starts folded; iMessage's is the one. The code reviews of
// the pre-push hook, the helpers' chats and the work sent to a bot (a chat of its own each, item 2718) are in no list
// (item 2464): the daemon leaves them out. A thread of any other source is a chat of the list.
// No label has a mark (items 827, 828 and 855).
const CHANNEL_SECTIONS = {
  imessage: { label: "iMessage", folded: false, sources: ["imessage"] },
};
// Working's fold keeps its place under a key of its own, so that a fold of `working` or `waiting` kept from before item
// 836 is never read as its.
const DOCK_KEY = "dock";
// The chats of Dot's own initiative and of its schedules (item 2763: the "Dot's work" section is gone): in no list unless
// the owner pinned one, it waits for them or works, or a search for words finds it (`leftOut`).
const OWN_SOURCES = new Set(["initiative", "schedule"]);
// The chats and the bots the owner hid (item 2465): one fold at the very foot of the sidebar (item 2780), folded until
// opened. A chat or a bot that waits for the owner stands in sight whatever its flag.
const HIDDEN = { label: t("side.hidden"), folded: true };
const HIDDEN_KEY = "hidden";
const SECTION_OF_SOURCE = new Map(Object.entries(CHANNEL_SECTIONS).flatMap(([id, section]) => section.sources.map((source) => [source, id])));
// What a status dot means, for screen readers; a chat whose latest run is done or cancelled shows no dot and needs no word.
const STATUS_WORD = {
  queued: t("side.statusQueued"),
  running: t("side.statusRunning"),
  blocked: t("side.statusBlocked"),
  failed: t("side.statusFailed"),
  ending: t("side.statusEnding"),
};
// The states of a run that is over: only such a chat can be marked unread (item 131).
const ENDED = new Set(["done", "failed", "cancelled"]);
const BUSY_MESSAGE = t("side.busy");
// How often the times at the right of the rows are read again, so a "5m" does not stay while the page rests.
const AGE_REFRESH_MS = 60_000;
// The states of a run that works; one that waits for you is "blocked" and keeps its dot and its age.
const WORKING = new Set(["queued", "running", "ending"]);

/** The pinned chats, the last pinned first (item 130), and the others, the latest activity first: one list, under no day's
 * heading (item 2763). */
function groupChats(chats) {
  const pinned = chats.filter((chat) => chat.pinned_at !== null).sort((a, b) => b.pinned_at - a.pinned_at);
  const rest = chats.filter((chat) => chat.pinned_at === null).sort((a, b) => b.updated_at - a.updated_at);
  return { pinned, rest };
}

/** The channel whose messages made `chat` (item 619), or null: a thread whose source is a channel's id. A chat the
 * owner pinned stays under Pinned, where they put it. */
function channelOf(chat) {
  return chat.pinned_at === null && typeof chat.source === "string" ? (SECTION_OF_SOURCE.get(chat.source) ?? null) : null;
}

function matchesQuery(chat, needle) {
  return needle === "" || foldSearch(chat.title).includes(needle);
}

/** A section's label as the button that folds it: the words, a count and a chevron that turns, at its right. */
function foldLabel(tag, folded, onToggle, ...words) {
  return el(
    tag,
    { class: "side-label" },
    el("button", { class: "side-fold", type: "button", "aria-expanded": folded ? "false" : "true", onclick: onToggle }, ...words, icon("chevron")),
  );
}

function mark(node, current) {
  if (current) {
    node.setAttribute("aria-current", "page");
  } else {
    node.removeAttribute("aria-current");
  }
}

/** Whose chat a row is, for the row's first line: the agent's name and its two-letter badge. */
function agentLabel(name, id) {
  return { name, id, code: badgeCode(name) };
}

/** The time at a row's right (the owner's ask of 2026-12-08), at `ts` (seconds): "now", "5m", "2h", "3d"; its title is the
 * whole date. The page reads it again each minute (`AGE_REFRESH_MS`). */
function ageSlot(ts) {
  return el("span", { class: "side-age", "data-ts": String(ts), title: dateTime(ts) }, age(ts));
}

/** What a row delegated, in words: "1 helper", "4 helpers", nothing for a row that delegated none (item 507). */
function helperWords(children) {
  return children.length === 1 ? t("side.helper") : children.length > 1 ? t("side.helpers", { count: children.length }) : "";
}

// The living faces of the rows by the row they stand for (a chat's id, a run's address): the list paints its rows again as
// the runs move, and a face kept from one paint to the next goes on moving where it was instead of starting again.
const livingFaces = new Map();

/** Where a row whose run works wears its badge, the agent's face, living (the owner's ask of 2026-11-27, after Grok's
 * list): it bobs, glances and now and then flips while the run works, and the row goes back to the badge once it rests. */
function livingBadge(agent, key) {
  // A group chat at work keeps its bots' faces: the row says Working, and the team has no one face to move.
  if (teamFaces.has(agent.id)) {
    return teamMark(agent.id, teamFaces.get(agent.id));
  }
  for (const [kept, entry] of livingFaces) {
    if (!entry.face.hasAttribute("data-living")) {
      livingFaces.delete(kept);
    }
  }
  const kept = livingFaces.get(key);
  if (kept !== undefined && kept.agent === agent.id) {
    keepPhase(kept.face);
    return kept.badge;
  }
  const face = actorFace(agent.id, "working", null);
  liven(face, true, agent.id);
  const badge = el("span", { class: "side-badge-face", "aria-hidden": "true" }, face);
  livingFaces.set(key, { agent: agent.id, face, badge });
  return badge;
}

// The faces of the owner's group chats by the team's id (item 2256): two of its bots', as the bots' section draws them.
const teamFaces = new Map();

/** A group chat's mark: two of its bots' faces in the square a face takes (`side-team-faces`). */
function teamMark(id, members) {
  return el(
    "span",
    { class: "side-badge-face side-team-faces", "aria-hidden": "true", dataset: { actor: id, count: String(Math.max(members.length, 1)) } },
    ...(members.length === 0 ? [actorFace(id, "idle", null)] : members.map((bot) => actorFace(bot.id, "idle", bot.look))),
  );
}

/** Where a row at rest wears its agent's face, still (item 2256, the owner's word of 2026-11-30: the rows wore two
 * letters where the phone draws each bot's face): the look the page remembers for it (`rememberLook`), a team's or an
 * agent's with none the face of its hue. */
function stillBadge(agent) {
  const members = teamFaces.get(agent.id);
  if (members !== undefined) {
    return teamMark(agent.id, members);
  }
  return el("span", { class: "side-badge-face", "aria-hidden": "true", dataset: { actor: agent.id } }, actorFace(agent.id, "idle", null));
}

/** A row's first line: the badge and name of its agent (its face, living, while its run works: `liveKey` is then the
 * row's key, else null), and at the right what it says of its run (`right`: its time and the dot of an unread chat). */
function rowTop(agent, right, liveKey) {
  return el(
    "span",
    { class: "side-chat-top" },
    liveKey !== null ? livingBadge(agent, liveKey) : stillBadge(agent),
    el("span", { class: "side-agent" }, agent.name),
    right.length === 0 ? null : el("span", { class: "side-chat-meta" }, ...right),
  );
}

/** A row's text, two lines (the owner's asks of 2026-12-08: a row shows only the agent's icon, the agent's name, the
 * chat's name and the time): the agent's face and name with the time at the right, and `title` under them, one line.
 * A chat whose title is its agent's name, or has none, shows the name once, on the title line (`data-single`). At the
 * right of the first line stand the time (`at`, seconds, or null for none) and the dot of an unread chat (`unread`, item
 * 131): no last words, no state, no mark of a loop, a team or the helpers. The face lives while the run of the row works
 * (`liveKey` is then the row's key, else null). What the row is and does is its name for a screen reader (`chatLink`). */
function chatText(title, agent, unread = false, liveKey = null, at = null) {
  const shown = clip(title, 120);
  const named = shown.trim() !== "" && foldSearch(shown.trim()) !== foldSearch(agent.name.trim());
  const right = [at === null || at === undefined ? null : ageSlot(at), unread ? el("span", { class: "side-unread" }) : null].filter((part) => part !== null);
  return el(
    "span",
    { class: "side-chat-text", dataset: named ? {} : { single: "" } },
    rowTop(agent, right, liveKey),
    named ? el("span", { class: "side-run-goal" }, shown) : null,
  );
}

/** What a chat's loop says of itself (item 580): how often it asks again and when next ("Loops every 30 minutes, next
 * 15:30", "Loops every day at 10:00, next Sat 10:00"; item 590), or null for a chat with no loop. A daemon from before
 * item 580 sends none. */
function loopWords(chat) {
  const cron = chat.loop_cron ?? null;
  if (cron === null) {
    return null;
  }
  const next = chat.loop_next_at ?? null;
  const rhythm = t("side.loops", { rhythm: loopRhythm(cron) ?? t("side.onSchedule") });
  return next === null ? rhythm : t("side.loopsNext", { rhythm, when: nextFiring(next, Date.now() / 1000) });
}

/** A chat as a link: it opens on the latest run a person started on it. Its agent's face and name, its title and, at the
 * right, the dot of a chat that is unread (item 131; `chatText`); its name for a screen reader holds the rest, what the
 * row no longer shows (its state, what it waits on, its loop, its helpers). A daemon from before item 131 sends no
 * `unread`, and its chats are read. */
function chatLink(chat, onNavigate, agent, children, waits = null) {
  const loop = loopWords(chat);
  const word = [
    chat.team === null || chat.team === undefined ? undefined : t("side.withTeam", { name: chat.team.name }),
    waits === null
      ? isPartial(chat.latest_status, chat.latest_end_reason)
        ? t("side.statusPartial")
        : isUnverified(chat.latest_status, chat.latest_end_reason)
          ? t("side.statusUnverified")
          : STATUS_WORD[shownStatus(chat.latest_status, chat.latest_end_reason)]
      : `${WAITS_WORDS.toLowerCase()}: ${waits.map((row) => `${withoutPolicyReason(row.title)}, ${row.detail}`).join("; ")}`,
    // A row that says it waits on its helpers says how many once.
    waits === null && waitsOn(chat)?.live === true ? undefined : helperWords(children),
    waits === null ? waitsOn(chat)?.words : undefined,
    // While it waits its row shows no dot of an unread chat, so its name says none either (the pre-push review).
    hasUnread(chat) && waits === null ? t("side.unread") : undefined,
    loop === null ? undefined : loop.toLowerCase(),
  ]
    .filter((part) => part !== undefined && part !== "")
    .join(", ");
  const title = clip(chat.title, 120);
  return el(
    "a",
    {
      class: "side-run",
      href: `#/runs/${chat.latest_run_id}`,
      title: clip(chat.title, 240),
      "aria-label": word === "" ? null : `${title} (${word})`,
      onclick: onNavigate,
    },
    chatText(chat.title, agent, hasUnread(chat) && waits === null, waits === null && WORKING.has(chat.latest_status) ? chat.id : null, chat.updated_at),
  );
}

/** A run at work that is no listed chat's (a run whose chat is not listed), drawn as a chat's row is (item 705): its
 * agent's face and name, and what it does; its face lives, and its name for a screen reader says it works. */
function workRow(row, onNavigate, children, agent) {
  const detail = [row.channel, row.detail].filter((part) => part !== "");
  const words = [...detail, helperWords(children)].filter((part) => part !== "").join(", ");
  return el(
    "div",
    { class: "side-chat", dataset: { actor: row.actor_id ?? "" } },
    el(
      "a",
      {
        class: "side-run",
        href: row.href,
        title: clip(row.title, 240),
        "aria-label": `${clip(row.title, 120)} (${["working", words].filter(Boolean).join(", ")})`,
        onclick: onNavigate,
      },
      chatText(row.title, agent, false, WORKING.has(row.status) ? row.href : null, row.since),
    ),
  );
}

/** What waits for the owner that is no listed chat's (a run whose chat is not listed, a delegated run), drawn as a chat's row is (item 836): its agent's face and name, and what waits; its name for a screen reader says that it waits. */
function waitingRow(row, onNavigate, agent) {
  const ended = ENDED.has(row.status);
  const facts = [ended ? row.status : "", row.detail].filter((part) => part !== "");
  return el(
    "div",
    { class: "side-chat", dataset: { actor: row.actor_id ?? "" } },
    el(
      "a",
      {
        class: "side-run",
        href: row.href,
        title: clip(row.title, 240),
        "aria-label": `${clip(withoutPolicyReason(row.title), 120)} (${[WAITS_WORDS.toLowerCase(), ...facts].join(", ")})`,
        onclick: onNavigate,
      },
      chatText(row.title, agent, false, null, row.since),
    ),
  );
}

/**
 * Where what waits for the owner stands (item 836), as `placeWork` places what works. `rows` are Waiting's, read
 * oldest first. A row whose run is a listed chat's latest stands as that chat, once however many of its rows wait, its last
 * line saying what waits (`waiting`, `{ chat, row }`), unless the chat is pinned, which keeps it under Pinned; either
 * way its row says so (`byChat`, the rows of each chat that waits, oldest first). A row that is no listed chat's stands
 * as it is, its `chat` null.
 */
function placeWaiting(rows, chats) {
  const byRun = new Map(chats.map((chat) => [chat.latest_run_id, chat]));
  const waiting = [];
  const byChat = new Map();
  // Oldest first whatever order they came in, so that a chat's line names what has waited longest.
  for (const row of [...rows].sort((one, other) => one.since - other.since)) {
    const chat = row.run_id === null ? undefined : byRun.get(row.run_id);
    if (chat === undefined) {
      waiting.push({ chat: null, row });
      continue;
    }
    const kept = byChat.get(chat.id);
    if (kept !== undefined) {
      kept.push(row);
      continue;
    }
    byChat.set(chat.id, [row]);
    if (chat.pinned_at === null) {
      waiting.push({ chat, row });
    }
  }
  return { waiting, byChat, asked: askedChats(rows, chats) };
}


/** A chat as a row to tick while chats are being chosen for deletion, with its agent's face and name and its title: as
 * tall as its row at rest, so the list keeps its place when the choosing ends. */
function chatPick(chat, checked, onToggle, agent) {
  const box = el("input", {
    class: "side-check",
    type: "checkbox",
    checked,
    "aria-label": clip(chat.title, 120),
    onchange: () => onToggle(chat.id, box.checked),
  });
  return el("label", { class: "side-run side-pick", title: clip(chat.title, 240) }, box, chatText(chat.title, agent, false, null, chat.updated_at));
}

/**
 * Build the sidebar. `homeHref` is where "New chat" leads; `onCollapse()` runs when its hide button is pressed and
 * `onNavigate()` after any link in it was followed. Returns the element, `focusSearch()`, `focusClose()`,
 * `setRoute({ tab, runId })` to mark where the user is, and `dispose()`.
 */
// A swipe that closes the drawer on a touch screen (item 888): mostly sideways, to the left, past SWIPE_PX.
const SWIPE_PX = 56;

/** Close the drawer `element` with `onCollapse` when a finger swipes it to the left, on a phone's width. */
function closesOnSwipe(element, onCollapse) {
  let start = null;
  element.addEventListener(
    "touchstart",
    (event) => {
      const touch = event.touches.length === 1 ? event.touches[0] : null;
      start = touch === null || !PHONE.matches ? null : { x: touch.clientX, y: touch.clientY };
    },
    { passive: true },
  );
  element.addEventListener(
    "touchend",
    (event) => {
      const touch = event.changedTouches[0];
      if (start !== null && touch !== undefined) {
        const dx = touch.clientX - start.x;
        const dy = touch.clientY - start.y;
        if (dx < -SWIPE_PX && Math.abs(dy) < Math.abs(dx) / 2) {
          onCollapse();
        }
      }
      start = null;
    },
    { passive: true },
  );
}

export function buildSidebar({ homeHref, onCollapse, onNavigate }) {
  let chats = null;
  /** @type {Map<string, { helpers: number, background: Array<{ title: string }> }>} */
  let waitsByChat = new Map();
  let listLimit = LIST_LIMIT;
  let failure = null;
  let needle = "";
  // Narrow the same list; the unread shortcut can still open one exact chat.
  /** @type {"all" | "waiting" | "working" | "unread"} */
  let shows = "all";
  let routeRunId = null;
  // The tab of the page that is open (`setRoute`), which marks the pages' links and the faces of the agents.
  let routeTab = null;
  // The chat that holds the run on the page; resolved from the list when the run is the latest one of a chat, otherwise
  // asked from the daemon.
  let routeThreadId = null;
  // The open chat last brought into the list's view (item 204): the list follows the page when it comes to another
  // chat, and otherwise stays where the owner scrolled it, through a delete, a pin, a rename, a reload of the activity
  // and a follow-up in the same chat, which moves the chat under Working.
  let revealedThreadId = null;
  // The open chat the owner marked unread (item 131): it stays so until it is opened again or the page comes back into
  // view. Any other open chat is seen whenever the page is in view, so a run that ends there leaves no dot.
  let keptUnread = null;
  let selecting = false;
  // The chat whose name is being typed in its row (item 130): the list is painted again once the name is kept or left.
  let renaming = null;
  let disposed = false;
  const selected = new Set();
  const rowNodes = new Map();
  // The chats' rows and the sections they stand in, kept from one painting of the list to the next while what they show
  // is the same (item 328): the list read again as the page comes back leaves them standing, so their creatures go on
  // breathing where they were. A row whose name is typed in it is made anew after.
  const keptRows = new Map();
  const keptGroups = new Map();
  const list = el("div", { class: "side-runs" });
  // The sections of the channels' chats (item 619), at the foot of the list, outside it so that folding Chats does not
  // fold them; each section and its label are kept from one painting to the next, so that the focus stays on a label
  // that was pressed.
  const channelsNav = el("div", { class: "side-channels" });
  const keptSections = new Map();
  const keptLabels = new Map();
  const ageTicker = visibleTicker(() => {
    for (const node of element.querySelectorAll(".side-age")) {
      setText(node, age(Number(node.dataset.ts)));
    }
  }, AGE_REFRESH_MS, { onReturn: true });
  const search = el("input", {
    class: "side-search-input",
    type: "search",
    placeholder: t("side.search"),
    "aria-label": t("side.search"),
    autocomplete: "off",
    spellcheck: "false",
  });
  // The search's chips and its finds beyond the chats' titles (searchfinds.js): Bots and Files hide the list
  // (`data-scope`, shell.css).
  const searchFinds = buildSearchFinds({
    chatTitle: (id) => chats?.find((chat) => chat.id === id)?.title ?? "",
    homeHref,
    onScope: (scope) => {
      element.dataset.scope = scope;
      paintLists();
    },
    // What the search found beyond the titles came: the list's "No chat matches" goes when it found something.
    onFound: () => paintLists(),
    onNavigate,
  });
  // On a touch screen the drawer has no X (item 888, the owner's ask): a chat chosen closes it, and so does a swipe to
  // the left; a narrow window of the Mac, with no touch, keeps the button.
  const close = el("button", { class: "icon-btn side-close", type: "button", title: t("sidebar.hide"), "aria-label": t("sidebar.hide"), onclick: onCollapse });
  let folds = readFolds(FOLDS_KEY);
  // The sections opened past their first rows (item 2281), and the chats a section's cap left out of the last paint,
  // so that a chat opened from elsewhere (a search, a link) is drawn in its section at once.
  let opened = readFolds(OPENED_KEY);
  let cappedAway = new Set();
  // The Show more buttons, one a section, made once so that they keep the focus.
  const capButtons = new Map();
  // A section shows every row while it is opened, and in a search or a choice of chats to delete, which need them all.
  function isOpened(key) {
    return opened[key] === true || narrowed() || selecting;
  }
  // Whether the list shows less than every chat: a search has words, or only the unread chats are asked for.
  function narrowed() {
    return needle !== "" || shows !== "all";
  }
  // Whether a chat stands in the list as it is narrowed.
  function matches(chat) {
    const waitsForYou = needsOwner(chat, waits.asked);
    const matchesFilter = {
      all: true,
      waiting: waitsForYou,
      working: !waitsForYou && !isHiddenChat(chat) && (
        WORKING.has(chat.latest_status) || work.pinned.has(chat.id) || aboveTheList(chat)
      ),
      unread: ordinaryUnread(chat, true),
    };
    return matchesQuery(chat, needle) && matchesFilter[shows];
  }
  function toggleOpened(key) {
    opened = { ...opened, [key]: opened[key] !== true };
    writePref(OPENED_KEY, JSON.stringify(opened));
    paintLists();
  }
  // The rows a section draws (item 2281): its first ones and the open chat, then its Show more or Show less, if any.
  // `rowOf` draws an item, `idOf` names the chat it is of (null for a row of no chat), `current` tells the one on the
  // page.
  function cappedRows(key, items, rowOf, idOf, current) {
    const open = isOpened(key);
    const { shown, hidden } = cappedItems(items, open, current);
    for (const item of items) {
      const id = idOf(item);
      if (id !== null && !shown.includes(item)) {
        cappedAway.add(id);
      }
    }
    const cap = capToggle(items.length, hidden, open);
    // A chat nobody has read among those behind the button puts the accent's dot on it, as a folded section's label wears.
    const unreadAway = items.some((item) => !shown.includes(item) && hasUnread(item.row ?? item));
    return cap === null ? shown.map(rowOf) : [...shown.map(rowOf), capButton(key, cap, hidden, unreadAway)];
  }
  function capButton(key, cap, hidden, unreadAway) {
    let kept = capButtons.get(key);
    if (kept === undefined) {
      const words = el("span");
      const unread = el("span", { class: "side-label-dot", role: "img", "aria-label": t("sidebar.unread"), hidden: true });
      const button = el("button", { class: "side-show-more", type: "button", onclick: () => toggleOpened(key) }, words, unread);
      kept = { button, words, unread };
      capButtons.set(key, kept);
    }
    kept.button.setAttribute("aria-expanded", cap === "less" ? "true" : "false");
    setText(kept.words, cap === "less" ? t("side.showLess") : t("side.showMore", { count: hidden }));
    kept.unread.hidden = !unreadAway;
    return kept.button;
  }
  const chatIsOpen = (chat) => chat.id === routeThreadId;
  // Whether a section is folded: as the owner left it, else as it starts (Hidden starts folded).
  function isFolded(key) {
    return folds[key] ?? (key === HIDDEN_KEY ? HIDDEN.folded : CHANNEL_SECTIONS[key]?.folded) ?? false;
  }
  function toggleFold(key) {
    folds = { ...folds, [key]: !isFolded(key) };
    writePref(FOLDS_KEY, JSON.stringify(folds));
    paintLists();
  }
  // Choosing chats starts from a chat row's menu (Select, item 2885); there is no button over the list for it.
  const count = el("span", { class: "grow side-count" });
  const allButton = el("button", { class: "btn sm", type: "button", onclick: () => toggleAll() }, t("sidebar.selectAll"));
  const deleteButton = el(
    "button",
    { class: "btn danger solid sm", type: "button", onclick: () => attempt(deleteSelected) },
    icon("trash"),
    t("sidebar.delete"),
  );
  const cancelButton = el(
    "button",
    { class: "icon-btn", type: "button", title: t("sidebar.cancelSelection"), "aria-label": t("sidebar.cancelSelection"), onclick: () => leaveSelectMode() },
    icon("x"),
  );
  const bar = el(
    "div",
    { class: "side-select-bar", hidden: true },
    el("div", { class: "row" }, count, cancelButton),
    el("div", { class: "row" }, allButton, deleteButton),
  );
  let activity = null;
  // Where the runs at work stand (`placeWork`), worked out at each paint, and Working's entries as painted.
  let work = { working: [], pinned: new Map() };
  // Where what waits for the owner stands (`placeWaiting`), worked out at each paint (item 836).
  let waits = { waiting: [], byChat: new Map(), asked: new Set() };
  // The chats that stand above the list, with what waits (item 836) and what works (item 202), worked out at each
  // paint. They are not in the list, where the chats are chosen, and every question of whether a chat is in it asks
  // this one set (item 836's pre-push review found the question asked apart in four places, each round one of them
  // missing a group).
  let above = new Set();
  const activityNav = el("nav", { class: "side-activity-nav", "aria-label": t("sidebar.activity"), hidden: true });
  // Working's label folds what works; what waits for the owner is never folded out of sight.
  const workingCount = el("span", { class: "side-label-count" });
  const workingLabel = foldLabel("h3", false, () => toggleFold(DOCK_KEY), `${t("side.working")} `, workingCount);
  // The search, with the three small buttons at its right (the row at the top of the reference app's sidebar): the agents, a new
  // agent and a new chat. One box on a Mac and on a phone: the drawer is this sidebar.
  const searchBox = el("label", { class: "side-search" }, icon("search"), search, el("kbd", { "aria-hidden": "true" }, "⌘K"));
  // The unread chats (item 2731): a chip under the search that says how many there are and narrows the list to them; the
  // count beside a chat's back button may open a chat directly (`showUnread`). The filter never navigates.
  const unreadChip = el("button", { class: "side-unread-chip", type: "button", "aria-pressed": "false", onclick: () => toggleUnread() });
  /** @type {Array<{id: "all" | "waiting" | "working", words: string}>} */
  const filters = [
    { id: "all", words: t("sidebar.all") },
    { id: "waiting", words: t("side.needsYou") },
    { id: "working", words: t("side.working") },
  ];
  const choices = filters.map(({ id, words }) => ({
    id, button: el("button", {
      class: "side-filter-chip", type: "button", "aria-pressed": String(id === shows), onclick: () => setShows(id),
    }, words),
  }));
  const unreadBar = el("div", { class: "side-unread-bar", role: "group", "aria-label": t("side.chatFilters") },
    ...choices.map(({ button }) => button), unreadChip);
  let unreadCount = 0;
  const unreadListeners = new Set();
  /** The chats of the list with something unread, theirs or a task's (item 2756), the one open aside, as the phone's
   * `unreadChats` leaves out the chat on screen: what the chip counts and the shortcut can open. */
  function unreadChats() {
    return (chats ?? []).filter((chat) => ordinaryUnread(chat, true) && !leftOut(chat) && chat.id !== routeThreadId);
  }
  /** How many chats of the list are unread: what the count beside the back button says. */
  function paintUnread() {
    const unread = unreadChats().length;
    const pressed = shows === "unread";
    for (const { id, button } of choices) {
      button.setAttribute("aria-pressed", String(shows === id));
    }
    unreadChip.setAttribute("aria-pressed", String(pressed));
    unreadChip.classList.toggle("is-on", pressed);
    setText(unreadChip, unread === 0 ? t("side.unreadFilter") : (pressed ? t("side.unreadShown", { count: unread }) : t("side.unreadCount", { count: unread })));
    if (unread !== unreadCount) {
      unreadCount = unread;
      for (const listener of unreadListeners) {
        listener(unread);
      }
    }
  }
  function setShows(next) {
    shows = next;
    paintLists();
  }
  function toggleUnread() {
    setShows(shows === "unread" ? "all" : "unread");
  }
  // The explicit shortcut beside Back opens the sole unread chat (item 2756). The sidebar filter never jumps.
  function openTheOneUnread() {
    const unread = unreadChats();
    if (unread.length !== 1) {
      return false;
    }
    goTo(`#/runs/${unread[0].latest_run_id}`);
    return true;
  }
  // A tool of the rows at the head and the foot: an icon button that leads to a page, marked while that page is open.
  const pageTool = (href, label, name, extra = "") =>
    el("a", { class: `icon-btn side-tool ${extra}`.trim(), href, title: label, "aria-label": label, onclick: onNavigate }, icon(name));
  // The agents: a menu of the owner's agents, each with its chats' count, to its conversation (item 1233), where a message
  // to it goes on, else to its page; All agents and a new agent under them. It stands where a column of the
  // agents' faces stood (item 835): faces made a toy of the list, and the agents are few.
  const agentsButton = el(
    "button",
    {
      class: "icon-btn side-tool side-agents-button",
      type: "button",
      title: t("sidebar.yourAgents"),
      "aria-label": t("sidebar.yourAgents"),
      "aria-haspopup": "menu",
      "aria-expanded": "false",
      onclick: () => void openAgentsMenu(),
    },
    icon("users"),
  );
  // A new agent: its name and its look, then its conversation. Dot itself stays one conversation. Its dialog is loaded
  // when asked for, as the page's first paint needs none of it.
  const newBot = el(
    "button",
    { class: "icon-btn side-tool side-new-agent", type: "button", title: t("sidebar.newBot"), "aria-label": t("sidebar.newBot"), onclick: () => void attempt(openNewBotDialog) },
    icon("plus"),
  );
  async function openNewBotDialog() {
    const { openNewBot } = await import("./newbot.js");
    await openNewBot(null);
  }
  // A message to Dot: the home, with the cursor in its box; it goes on in Dot's one conversation (item 1279).
  const composeButton = el(
    "a",
    {
      class: "icon-btn side-tool side-compose",
      href: homeHref,
      title: t("sidebar.writeTo", { name: dotName() }),
      "aria-label": t("sidebar.writeTo", { name: dotName() }),
      onclick: () => {
        onNavigate();
        requestCompose();
      },
    },
    icon("squarePen"),
  );
  const top = el("div", { class: "side-top" }, searchBox, el("div", { class: "side-tools" }, agentsButton, newBot, composeButton));
  // The foot: small icon buttons (the reference app's), the settings with the owner's name for a screen reader, Connect apps
  // (items 492 and 545, the way to Settings › Connect apps), what the owner saved (item 2867) and the Mac's screen live (item 1264).
  const settingsLink = pageTool("#/settings", t("sidebar.settings"), "settings", "side-settings");
  const watchLink = pageTool("#/watch", t("sidebar.watch"), "monitor");
  const savedLink = pageTool("#/saved", t("sidebar.saved"), "bookmark");
  const connectButton = el(
    "button",
    {
      class: "icon-btn side-tool side-connect",
      type: "button",
      title: t("sidebar.connectApps"),
      "aria-label": t("sidebar.connectApps"),
      onclick: () => {
        location.hash = CONNECTORS_PATH;
      },
    },
    icon("plug"),
  );
  const foot = el("div", { class: "side-foot" }, settingsLink, connectButton, savedLink, watchLink);
  const homes = new Map();
  // The owner's agents as `GET /agents` last gave them, Dot first and the others the conversation that moved last first.
  let agentList = [];
  let facesTicket = 0;
  // The newest reading of the agents (`loadFaces`).
  let facesReading = Promise.resolve();
  // Whether the newest read of the agents gave them: a read that failed draws none, and the first live reads again.
  let facesGiven = false;
  let agentsNamed = null;
  let agentsLooked = null;
  // The group chats' faces as last drawn: none before the first reading, so that a home with no team draws its rows once.
  let teamsMarked = "[]";
  // The owner's group chats as `GET /teams` last gave them (item 2256).
  let teamList = [];
  function paintFaces(found) {
    // The faces the rows wear follow the looks (item 2256): a look that came or changed draws the rows again.
    const looked = JSON.stringify(found.map(({ record }) => [record.id, record.look ?? null]));
    for (const { record } of found) {
      rememberLook(record.id, record.look ?? null);
    }
    if (agentsLooked !== null && looked !== agentsLooked) {
      keptRows.clear();
      keptOwners.clear();
      keptGroups.clear();
      agentsLooked = looked;
      paintLists();
    }
    agentsLooked = looked;
    // Each row names its agent: a name that came or changed is said in the rows already drawn.
    const named = JSON.stringify([dotName(), ...found.map(({ record }) => [record.id, record.name])]);
    if (named !== agentsNamed) {
      agentsNamed = named;
      agentNames.clear();
      for (const { record } of found) {
        agentNames.set(record.id, record.name);
      }
      relabel();
    }
    const lastAt = (summary) => summary.home?.updated_at ?? summary.latest?.created_at ?? summary.record.created_at;
    const dot = found.find(({ record }) => record.id === DOT_ID);
    const others = found.filter(({ record }) => record.id !== DOT_ID).sort((one, other) => lastAt(other) - lastAt(one));
    agentList = dot === undefined ? others : [dot, ...others];
    homes.clear();
    for (const { record, home } of agentList) {
      homes.set(record.id, home ?? null);
    }
    markAgents();
    paintBots();
  }
  /** The chats an agent's runs answered last, as the chats listed hold them: Dot's are those of no agent. */
  function chatsOf(id) {
    return (chats ?? []).filter((chat) => (id === DOT_ID ? (chat.actor_id ?? DOT_ID) === DOT_ID : chat.actor_id === id)).length;
  }
  /** Where an agent's entry leads: its conversation, else its page, whose box starts the first chat with it (Dot's is the home). */
  function goToAgent(record, home) {
    if (home !== null && home !== undefined) {
      location.hash = `#/runs/${home.latest_run_id}`;
    } else {
      location.hash = record.id === DOT_ID ? homeHref : `#/agents/${record.id}`;
    }
    onNavigate();
    // Dot's own entry starts its box (item 1265), as its row did.
    if (record.id === DOT_ID && (home === null || home === undefined)) {
      requestCompose();
    }
  }
  function openPage(hash) {
    location.hash = hash;
    onNavigate();
  }
  async function openAgentsMenu() {
    if (menuOpenedBy(agentsButton)) {
      closeMenu();
      return;
    }
    // The agents are read again as the menu opens, so that an entry leads to the conversation as it is now: a chat that
    // began, or went, since the page last read them is not the one it names; a press before the first reading waits
    // for it rather than showing none.
    await agentsRead;
    await loadFaces();
    if (menuOpenedBy(agentsButton)) {
      return;
    }
    const open = /^#\/agents\/([A-Za-z0-9_-]+)$/.exec(location.hash)?.[1] ?? null;
    /** @type {Array<import("./menu.js").MenuEntry>} */
    const items = [
      ...agentList.map(({ record, home }) => {
        const name = record.id === DOT_ID ? dotName() : record.name;
        const reading = routeTab === "runs" && home !== null && home !== undefined && home.id === routeThreadId;
        return {
          label: name,
          mark: el("span", { class: "side-badge-face", "aria-hidden": "true", dataset: { actor: record.id } }, actorFace(record.id, "idle", record.look ?? null)),
          detail: String(chatsOf(record.id)),
          current: reading || (routeTab === "agents" && record.id === open),
          title: record.role === "" || record.id === DOT_ID ? undefined : record.role,
          run: () => goToAgent(record, home),
        };
      }),
      "separator",
      { label: t("sidebar.allAgents"), icon: "users", run: () => openPage("#/agents") },
      { label: t("sidebar.newBot"), icon: "plus", run: () => void attempt(openNewBotDialog) },
      // The ready-made bots (item 2327) stood only inside the Bots page's gallery, where the owner did not find them.
      { label: t("sidebar.readyBots"), icon: "layers", run: () => openPage(READY_BOTS_HREF) },
    ];
    const box = agentsButton.getBoundingClientRect();
    openMenu({ label: t("sidebar.yourAgents"), items, at: { x: box.left, y: box.bottom + 4 }, back: agentsButton, button: agentsButton });
  }

  /** Read the agents and the group chats and draw them; what it gives settles once the newest reading has drawn. */
  function loadFaces() {
    const reading = readFaces(++facesTicket);
    facesReading = reading;
    return reading;
  }

  async function readFaces(mine) {
    let found;
    // The group chats are read beside the bots and are not needed for them: a list of teams that fails leaves the bots
    // (as the Agents page reads them apart, views/agents.js), its rows wait for the next reading.
    const teamsRead = sharedGet("/teams").catch((error) => {
      console.warn("the teams could not be read for the sidebar", error);
      return null;
    });
    try {
      found = await sharedGet("/agents");
    } catch (error) {
      console.warn("the agents could not be read for the sidebar", error);
      facesGiven = false;
      return;
    }
    facesGiven = true;
    const read = await teamsRead;
    const teams = read ?? teamList;
    if (!disposed && mine !== facesTicket) {
      // A newer reading began while this one was on its way, and only the newest draws: who waits on this one waits on
      // that one, so that the bots menu, which reads them as it opens, opens with them as they are and not with the list
      // of before its press, an entry that led to a chat's page or to an older chat (item 2471).
      await facesReading;
      return;
    }
    if (!disposed) {
      teamList = teams;
      const entries = teamEntries(teams, [], new Set());
      const marks = JSON.stringify(entries.map((team) => [team.id, team.members]));
      if (marks !== teamsMarked) {
        teamFaces.clear();
        for (const team of entries) {
          teamFaces.set(team.id, team.members);
        }
        // The rows already drawn wear a team's faces from now on, those of the first paint too; only a chat a team leads
        // has them to change.
        if (chats?.some((chat) => chat.team !== null && chat.team !== undefined)) {
          keptRows.clear();
          keptGroups.clear();
          paintLists();
        }
        keptOwners.clear();
        teamsMarked = marks;
      }
      paintFaces(found);
    }
  }

  // The bots and the group chats are rows of the one list (item 2780), by the time of their newest chat as the chats are,
  // each wearing its face (a group chat's bots' faces together), so that they are still known at a glance. While a search
  // has words or chats are being chosen, the list holds chats alone. What they show as last drawn, so that a reading of the
  // faces that changed nothing leaves their rows, and the faces of the bots at work, where they were.
  let ownersShown = null;
  /** @returns {{ bots: import("./sidebotwords.js").BotEntry[], groups: import("./sidebotwords.js").TeamEntry[] }} */
  function ownerEntries() {
    if (narrowed() || selecting || agentList.length === 0) {
      return { bots: [], groups: [] };
    }
    return { bots: botEntries(agentList, chats ?? [], waits.asked, dotName()), groups: teamEntries(teamList, chats ?? [], waits.asked) };
  }
  // The owners' rows are drawn again only when what they show changed.
  function paintBots() {
    if (ownersKey(ownerEntries(), chatPins()) !== ownersShown) {
      paintLists();
    }
  }
  // The group chat whose own page is open, whose row is marked as the page's. A chat that is open is marked by its own row
  // alone, never by its bot's or its group's as well (item 2879).
  // The chats whose row the list leaves out, the main chat of a bot whose own row stands for it (item 2921), with that bot's
  // id: the bot's row is marked while such a chat is open. Set by each painting of the lists.
  let stoodFor = new Map();
  const openOwner = () => openOwnerKey(routeTab, location.hash) ?? (stoodFor.has(routeThreadId) ? `bot:${stoodFor.get(routeThreadId)}` : null);
  /** An item of the one list: a chat, a bot or a group chat (`row` is its chat or its entry). */
  const chatItem = (chat) => ({ kind: "chat", row: chat, at: chat.updated_at });
  const ownerItems = ({ bots, groups }) => [
    ...bots.map((row) => ({ kind: "bot", row, at: row.orderAt })),
    ...groups.map((row) => ({ kind: "group", row, at: row.orderAt })),
  ];
  // What names an item in the capped rows: a chat's id, or its owner's key (`openOwner`'s).
  const itemId = (item) => (item.kind === "chat" ? item.row.id : `${item.kind}:${item.row.id}`);
  const itemIsOpen = (item) => (item.kind === "chat" ? chatIsOpen(item.row) : itemId(item) === openOwner());
  // Newest first; a bot's row stands after the chat of the same time (Dot's, which is its newest).
  const byRecency = (a, b) => b.at - a.at || Number(a.kind !== "chat") - Number(b.kind !== "chat");
  // A bot's or a group chat's row as painted last, while what it shows is the same (as a chat's, item 328).
  const keptOwners = new Map();
  function ownerRow(item) {
    const { kind, row: entry } = item;
    const { home, ...summary } = entry;
    const key = JSON.stringify([kind, { ...summary, home: home?.latest_run_id ?? null }]);
    const kept = keptOwners.get(`${kind}:${entry.id}`);
    if (kept !== undefined && kept.key === key) {
      return kept.node;
    }
    let node;
    if (kind === "bot") {
      const record = agentList.find(({ record: each }) => each.id === entry.id);
      const row = botRow(entry, ageSlot, false, () => (record === undefined ? undefined : goToAgent(record.record, record.home ?? null)));
      node = withMenu(row, entry.name, () => botActions(entry));
      if (entry.id !== DOT_ID) {
        swipeToAct(node, entry.hidden ? t("sidebar.unhideRow") : t("sidebar.hideRow"), () => attempt(() => hideBot(entry, !entry.hidden)));
      }
    } else {
      node = withMenu(
        teamRow(entry, ageSlot, false, onNavigate),
        entry.name,
        () => teamActions(entry),
        // Its Start fresh stands on the group's main chat, which the teams as last read may not have (item 2650), and its
        // Mark read on the chats: both are read as the menu opens, so that a paint after it does not draw the row anew
        // and take the menu with it, and the menu is that of the row standing then.
        async () => {
          await Promise.all([load(), loadFaces()]);
          return document.querySelector(`.side-team[data-team="${entry.id}"]`);
        },
      );
      swipeToAct(node, entry.hidden ? t("sidebar.unhideRow") : t("sidebar.hideRow"), () => attempt(() => hideTeam(entry, !entry.hidden)));
    }
    keptOwners.set(`${kind}:${entry.id}`, { key, node });
    return node;
  }
  // The rows of the owners are marked as the page's as the chats' are.
  const OWNER_ROWS = ".side-bot";
  function markOwners() {
    const open = openOwner();
    for (const node of [...list.querySelectorAll(OWNER_ROWS), ...channelsNav.querySelectorAll(OWNER_ROWS)]) {
      const id = node.dataset.bot === undefined ? `group:${node.dataset.team}` : `bot:${node.dataset.bot}`;
      mark(node, id === open);
    }
  }
  // Hide a bot from the list, or bring it back (item 2465): its schedules, watchers and runs go on, which the toast says.
  async function hideBot(entry, hidden) {
    await api.post(`/agents/${entry.id}/${hidden ? "hide" : "unhide"}`, {});
    if (hidden) {
      toast("ok", t("sidebar.botHidden", { name: entry.name }), { label: t("run.undo"), run: () => attempt(() => hideBot(entry, false)) });
    } else {
      toast("ok", t("sidebar.botShown", { name: entry.name }));
    }
  }
  // Hide a group chat from the list, or bring it back (item 2880), as a bot's: its chats and runs go on.
  async function hideTeam(entry, hidden) {
    await api.post(`/teams/${entry.id}/${hidden ? "hide" : "unhide"}`, {});
    if (hidden) {
      toast("ok", t("sidebar.teamHidden", { name: entry.name }), { label: t("run.undo"), run: () => attempt(() => hideTeam(entry, false)) });
    } else {
      toast("ok", t("sidebar.teamShown", { name: entry.name }));
    }
  }
  // A bot's row's menu (item 2326), as the phone's home has it: Mark read while one of its chats is unread, Hide or
  // Unhide (item 2465), and Delete… with the bot's page's confirmation. Dot is always first, never hidden or deleted.
  /** @returns {Array<import("./menu.js").MenuEntry>} */
  function botActions(entry) {
    /** @type {Array<import("./menu.js").MenuEntry>} */
    const read = entry.unread ? [{ label: t("sidebar.markRead"), icon: "eye", run: () => attempt(() => markAllRead(listedAndHome(botChats(entry.id, chats ?? []), entry.home))) }] : [];
    if (entry.id === DOT_ID) {
      return read;
    }
    return [
      ...read,
      pinAction(entry.id),
      entry.hidden
        ? { label: t("sidebar.unhideRow"), icon: "eye", run: () => attempt(() => hideBot(entry, false)) }
        : { label: t("sidebar.hideRow"), icon: "eyeOff", run: () => attempt(() => hideBot(entry, true)) },
      /** @type {import("./menu.js").MenuEntry} */ ("separator"),
      {
        label: t("sidebar.deleteAsk"),
        icon: "trash",
        danger: true,
        run: () => attempt(() => leaveWhenGone(deleteBot({ id: entry.id, name: entry.name }), `#/agents/${entry.id}`)),
      },
    ];
  }
  // A group chat's row's menu (item 2326): Mark read, Group settings (its page, the profile it shares with a bot's,
  // item 2289) and Remove… with its page's confirmation.
  /** @returns {Array<import("./menu.js").MenuEntry>} */
  function teamActions(entry) {
    return [
      ...(entry.unread ? [{ label: t("sidebar.markRead"), icon: "eye", run: () => attempt(() => markAllRead(listedAndHome(teamChats(entry.id, chats ?? []), teamList.find(({ record }) => record.id === entry.id)?.home))) }] : []),
      pinAction(entry.id),
      entry.hidden
        ? { label: t("sidebar.unhideRow"), icon: "eye", run: () => attempt(() => hideTeam(entry, false)) }
        : { label: t("sidebar.hideRow"), icon: "eyeOff", run: () => attempt(() => hideTeam(entry, true)) },
      { label: t("sidebar.groupSettings"), icon: "settings", run: () => openPage(`#/teams/${entry.id}/edit`) },
      // Start fresh (item 2650) was in the group's page bar until that bar went bare (the owner's ask for an empty chat's
      // screen); it stays here, while the group has a main chat to leave.
      ...(teamList.find(({ record }) => record.id === entry.id)?.home == null
        ? []
        : [{ label: t("fresh.startFresh"), icon: "squarePen", title: t("fresh.startFreshTitle"), run: () => attempt(() => startFreshTeam(entry)) }]),
      "separator",
      {
        label: t("sidebar.removeAsk"),
        icon: "trash",
        danger: true,
        run: () => attempt(() => leaveWhenGone(removeTeam({ id: entry.id, name: entry.name }), `#/teams/${entry.id}`)),
      },
    ];
  }
  /** @returns {import("./menu.js").MenuEntry} */
  function pinAction(id) {
    const pinned = chatPins().includes(id);
    return {
      label: t(pinned ? "sidebar.unpin" : "sidebar.pin"),
      icon: pinned ? "pinOff" : "pin",
      run: () => {
        toggleChatPin(id);
        paintBots();
      },
    };
  }
  // Every unread one of `own` marked seen, with its unread tasks (item 2756), then the list read again: the row loses its dot.
  async function markAllRead(own) {
    for (const chat of own.filter(hasUnread)) {
      await seeWithTasks(chat);
    }
    await Promise.all([load(), loadFaces()]);
  }
  // The chat marked seen, and each of its tasks whose end the owner has not seen (item 2756).
  async function seeWithTasks(chat) {
    for (const lane of chat.unread_tasks ?? []) {
      await api.patch(`/threads/${lane}`, { seen: true });
    }
    if (chat.unread === true) {
      await api.patch(`/threads/${chat.id}`, { seen: true });
    }
  }
  // Once the bot or the team went, its page, if it is the one open, gives way to the Bots page, as its own Delete does.
  async function leaveWhenGone(gone, page) {
    if ((await gone) && (location.hash === page || location.hash.startsWith(`${page}/`) || location.hash.startsWith(`${page}?`))) {
      openPage("#/settings/agents");
    }
  }

  // The agents' button is marked on the pages of the agents, and the foot's tools on theirs.
  function markAgents() {
    agentsButton.toggleAttribute("data-current", routeTab === "agents");
  }

  // The rows the arrow keys walk and the search's Enter opens, in order: what waits (during a search, the chats among it
  // that the search finds, item 836), what works, the list's and the channels'; while chats are being chosen, their
  // boxes. A row folded away is left out.
  function rows() {
    const nodes = selecting
      ? [...list.querySelectorAll("input.side-check"), ...channelsNav.querySelectorAll("input.side-check")]
      : [
          // In the list's order (the pinned, what waits, what works, the chats); what waits that a search did not find
          // stands in sight but out of the walk.
          ...[...list.querySelectorAll("a.side-run")].filter(
            (link) => !narrowed() || link.closest("[data-section=waiting]") === null || link.closest("[data-found]") !== null,
          ),
          ...channelsNav.querySelectorAll("a.side-run"),
        ];
    return [...nodes].filter((node) => node.getClientRects().length > 0);
  }

  // Whether a chat stands above the list, with what waits or what works, rather than in it.
  function aboveTheList(chat) {
    return above.has(chat.id);
  }

  // A chat of Dot's own initiative or schedules that no list holds (item 2763): not one the owner pinned, one that stands
  // above the list (it waits for them or works), nor while a search has words, which finds it as it finds any chat.
  function leftOut(chat) {
    return needle === "" && chat.pinned_at === null && OWN_SOURCES.has(chat.source) && !aboveTheList(chat);
  }

  // The chats of the list: every chat but those that stand above it, those the owner hid (item 2465) and Dot's own.
  function shownChats() {
    return chats === null ? [] : chats.filter((chat) => !aboveTheList(chat) && !hiddenHere(chat) && !leftOut(chat) && matches(chat));
  }

  // What stands under Hidden, at the very foot of the sidebar (items 2465 and 2780): the chats the owner hid that wait for
  // nothing of theirs and the bots and group chats they hid, newest first.
  function hiddenItems(shelved) {
    const own = chats === null ? [] : chats.filter((chat) => !aboveTheList(chat) && hiddenHere(chat) && !leftOut(chat) && matches(chat));
    return [...own.map(chatItem), ...ownerItems(shelved)].sort(byRecency);
  }

  // A chat the owner hid stands under Hidden unless something of it waits for them (`needsOwner`, item 2843): its newest
  // run, an older run of it, a helper's or a task's.
  function hiddenHere(chat) {
    return isHiddenChat(chat) && !needsOwner(chat, waits.asked);
  }

  function markCurrent() {
    // The count leaves out the open chat (item 2756): it moves with the page.
    paintUnread();
    // The chat opened stands behind its section's Show more (item 2281): the lists are drawn again with it in sight.
    if ((routeThreadId !== null && cappedAway.has(routeThreadId)) || (openOwner() !== null && cappedAway.has(openOwner()))) {
      paintLists();
      return;
    }
    for (const [id, node] of rowNodes) {
      mark(node, id === routeThreadId);
    }
    markAgents();
    markOwners();
    const active = rowNodes.get(routeThreadId);
    if (active !== undefined && routeThreadId !== revealedThreadId) {
      revealedThreadId = routeThreadId;
      active.scrollIntoView({ block: "nearest" });
    }
  }

  // The page is in view when it is shown and its window has the focus: a window behind others shows nothing new.
  function inView() {
    return document.visibilityState === "visible" && document.hasFocus();
  }

  /** Mark the open chat seen when the page is in view and the chat is unread: its row loses the dot at once. */
  function seeOpenChat() {
    if (routeThreadId === null || routeThreadId === keptUnread || chats === null || !inView()) {
      return;
    }
    const open = chats.find((chat) => chat.id === routeThreadId);
    if (open === undefined) {
      seeOpenTask();
      return;
    }
    if (open.unread !== true) {
      return;
    }
    chats = chats.map((chat) => (chat.id === open.id ? { ...chat, unread: false } : chat));
    paintLists();
    // The agent whose conversation it is reads it as read too (item 1235).
    for (const [id, home] of homes) {
      if (home?.id === open.id) {
        homes.set(id, { ...home, unread: false });
      }
    }
    api.patch(`/threads/${open.id}`, { seen: true }).catch((error) => console.warn("the open chat could not be marked seen", error));
  }

  /** The open chat is a task of a listed chat whose end the owner has not seen (item 2756): it is marked seen, and its
   * chat's row loses the dot that stood for it. */
  function seeOpenTask() {
    const lane = routeThreadId;
    const parent = (chats ?? []).find((chat) => (chat.unread_tasks ?? []).includes(lane));
    if (parent === undefined) {
      return;
    }
    chats = (chats ?? []).map((chat) => (chat.id === parent.id ? { ...chat, unread_tasks: (chat.unread_tasks ?? []).filter((id) => id !== lane) } : chat));
    paintLists();
    api.patch(`/threads/${lane}`, { seen: true }).catch((error) => console.warn("the open task could not be marked seen", error));
  }

  function onBackInView() {
    keptUnread = null;
    seeOpenChat();
    if (document.visibilityState === "visible") {
      reloadFacesSoon();
    }
  }

  function paintBar() {
    const shown = shownChats();
    const allChosen = shown.length > 0 && shown.every((chat) => selected.has(chat.id));
    setText(count, selected.size === 0 ? t("sidebar.chooseToDelete") : tCount(selected.size, "sidebar.selectedOne", "sidebar.selectedMany"));
    setText(allButton, allChosen ? t("sidebar.clear") : t("sidebar.selectAll"));
    allButton.disabled = shown.length === 0;
    deleteButton.disabled = selected.size === 0;
  }

  // The list is cut when the daemon filled the whole page: older chats may be waiting, and the search only sees the ones
  // loaded.
  function olderNote() {
    if (chats === null || chats.length < listLimit) {
      return [];
    }
    if (listLimit >= LIST_CAP) {
      return [el("div", { class: "side-note" }, el("span", null, t("sidebar.onlyLatest", { count: listLimit })))];
    }
    return [
      el(
        "div",
        { class: "side-note" },
        el(
          "button",
          {
            class: "btn sm",
            type: "button",
            onclick: () => {
              listLimit = Math.min(listLimit + LIST_LIMIT, LIST_CAP);
              load();
            },
          },
          t("side.showOlder"),
        ),
      ),
    ];
  }

  // What the list says when it shows no chat: that there is none yet, or none that matches the search; nothing while
  // every chat stands under Working or in a channel's section, or while one there matches, or while the search found
  // messages, agents or files (searchfinds.js).
  function emptyNote(inChannels, hasActivity) {
    if (narrowed()) {
      const searching = needle !== "";
      const found = hasNarrowedResults({
        inChannels, hasActivity, searching,
        searchMatches: searching && (searchFinds.hasFinds() ||
          [...work.working, ...waits.waiting].some((entry) => entry.chat !== null && matches(entry.chat))),
      });
      if (found) {
        return [];
      }
      const empty = { all: t("sidebar.noChats"), waiting: t("side.noneWaiting"), working: t("side.noneWorking"), unread: t("side.noUnread") };
      return [el("div", { class: "side-note" }, needle === "" ? empty[shows] : t("sidebar.noMatch", { query: search.value.trim() }))];
    }
    return chats.length === 0 ? [el("div", { class: "side-note" }, t("sidebar.noChats"))] : [];
  }

  // The "…" button beside the link `node` of a chat; null beside a box.
  function moreOf(node) {
    return node.closest(".side-chat")?.querySelector(".side-more") ?? null;
  }

  // The sections and the list, painted together: a chat stands in one place or the other (item 202). The paint takes
  // the rows away, so the focus goes back to the chat whose link, "…" button or box had it (a chat reached by a key).
  function paintLists() {
    if (renaming !== null) {
      return;
    }
    const active = document.activeElement;
    const focused = active === null ? undefined : [...rowNodes].find(([, node]) => node.contains(active) || moreOf(node) === active);
    const onMore = focused !== undefined && moreOf(focused[1]) === active;
    rowNodes.clear();
    cappedAway = new Set();
    // The runs at work show those they delegated that have ended too (item 198). Until the chats come, what works waits
    // for them, so that a chat at work does not show first as its run's row; if they cannot come, the rows show.
    const loading = chats === null && failure === null;
    work = placeWork(activity === null || loading ? [] : [...activity.working, ...activity.ended_delegated], chats ?? []);
    waits = placeWaiting(activity === null || loading ? [] : activity.waiting, chats ?? []);
    // What waits for the owner while its run goes on (a step kept for them, item 482) stands once, with what waits,
    // wearing what it delegated (the pre-push review: it stood with what works too, twice).
    const families = new Map(work.working.filter((entry) => entry.chat !== null).map((entry) => [entry.chat.id, entry]));
    const waitingRuns = new Set(waits.waiting.filter((entry) => entry.chat === null).map((entry) => entry.row.run_id));
    work = {
      ...work,
      working: work.working.filter((entry) => (entry.chat === null ? !waitingRuns.has(entry.row.run_id) : !waits.byChat.has(entry.chat.id))),
    };
    waits = {
      ...waits,
      waiting: waits.waiting.map((entry) => (entry.chat === null ? entry : { ...entry, family: families.get(entry.chat.id) ?? null })),
    };
    above = new Set([...work.working, ...waits.waiting].flatMap((entry) => (entry.chat === null ? [] : [entry.chat.id])));
    // A chat chosen for deletion that comes to stand above the list leaves the choice: one at work cannot be deleted,
    // and one that waits for the owner (item 836) is not in the list, where the chats are chosen.
    for (const id of above) {
      selected.delete(id);
    }
    paintChats();
    paintBar();
    paintUnread();
    markCurrent();
    // A chat's menu acts on the row it was opened from: it goes with a row the paint made anew, and stays open on a row
    // the paint kept (what it shows is the same), so a run starting elsewhere does not close it under the owner's hand.
    closeMenuLeftBehind();
    if (focused !== undefined) {
      const node = rowNodes.get(focused[0]);
      const target = node === undefined ? null : onMore ? moreOf(node) : (node.querySelector("input.side-check") ?? node);
      target?.focus({ preventScroll: true });
    }
  }

  function paintChats() {
    // The list's empty note uses the activity rows of this paint, not a prior DOM visibility state.
    const hasActivity = paintActivity();
    bar.hidden = !selecting;
    list.hidden = false;
    if (failure !== null) {
      channelsNav.replaceChildren();
      list.replaceChildren(
        el(
          "div",
          { class: "side-note" },
          el("span", null, t("sidebar.loadFailed")),
          el(
            "button",
            {
              class: "btn sm",
              type: "button",
              onclick: () => {
                failure = null;
                paintLists();
                load();
              },
            },
            icon("refresh"),
            t("sidebar.tryAgain"),
          ),
        ),
      );
      return;
    }
    if (chats === null) {
      channelsNav.replaceChildren();
      list.replaceChildren(el("div", { class: "side-note" }, el("div", { class: "spinner" }), el("span", null, t("sidebar.loading"))));
      return;
    }
    const shown = shownChats();
    // The chats of the channels stand at the foot, in a section of their own each (item 619); the others in the list.
    const channelChats = shown.filter((chat) => channelOf(chat) !== null);
    const { pinned: pinnedChats, rest: restChats } = groupChats(shown.filter((chat) => channelOf(chat) === null));
    // The bots and the group chats stand in the list by the time of their newest chat, as the chats do (item 2780); the
    // pinned ones first, in the order they were pinned, as they were at the head of the list. A bot the owner hid stands
    // under Hidden, with the chats they hid.
    const pins = chatPins();
    // The projection is built once a paint, and the key is made from it (item 2842).
    const owners = ownerEntries();
    ownersShown = ownersKey(owners, pins);
    const shownBots = owners.bots.filter((bot) => !isHiddenOwner(bot));
    const ownerRows = ownerItems({ bots: shownBots, groups: owners.groups.filter((group) => !isHiddenOwner(group)) });
    // One row per chat (item 2921): a bot's own main chat has no row of its own where the bot's row stands for it.
    stoodFor = new Map();
    const mainChats = new Map(agentList.map(({ record, home }) => [record.id, typeof home?.id === "string" ? home.id : null]));
    const otherChats = restChats.filter((chat) => {
      const bot = botOfMainChat(chat, shownBots, mainChats);
      if (bot !== null) {
        stoodFor.set(chat.id, bot.id);
      }
      return bot === null;
    });
    const pinOrder = (item) => pins.indexOf(item.row.id);
    const pinned = [...ownerRows.filter((item) => pins.includes(item.row.id)).sort((a, b) => pinOrder(a) - pinOrder(b)), ...pinnedChats.map(chatItem)];
    const rest = [...ownerRows.filter((item) => !pins.includes(item.row.id)), ...otherChats.map(chatItem)].sort(byRecency);
    const hidden = hiddenItems({ bots: owners.bots.filter(isHiddenOwner), groups: owners.groups.filter(isHiddenOwner) });
    pruneSections(paintChannels(channelChats.map(chatItem), hidden));
    if (pinned.length === 0 && rest.length === 0) {
      keptGroups.clear();
      list.replaceChildren(activityNav, ...emptyNote(channelChats.length > 0 || hidden.length > 0, hasActivity), ...olderNote());
      pruneKept(shown);
      return;
    }
    // The pinned chats stand under their label; the others have none (item 2763). What waits and what works stand under
    // the pinned chats and over the others (DotNext's sections, item 1920).
    const groupSection = (key, label, members) => {
      if (members.length === 0) {
        keptGroups.delete(key);
        return [];
      }
      const section = keptGroups.get(key) ?? el("section", { class: "side-group" }, ...(label === null ? [] : [el("h3", { class: "side-label" }, label)]));
      keptGroups.set(key, section);
      keepChildren(section, [...(label === null ? [] : [section.firstChild]), ...cappedRows(key, members, sectionRow, itemId, itemIsOpen)]);
      return [section];
    };
    const pinnedSection = groupSection("pinned", t("side.pinned"), pinned);
    const restSection = groupSection("chats", null, rest);
    keepChildren(list, [...pinnedSection, activityNav, ...restSection, ...olderNote()]);
    pruneKept(shown);
  }

  // What is kept of the rows of chats that are no longer listed goes (item 328).
  function pruneKept(shown) {
    const listed = new Set(shown.map((chat) => chat.id));
    for (const id of keptRows.keys()) {
      if (!listed.has(id)) {
        keptRows.delete(id);
      }
    }
  }

  // A section's label (item 619): the button that folds it, its name, how many chats it holds and, folded over a chat
  // nobody has read, a dot. Made once, so that it keeps the focus.
  function sectionLabel(id) {
    let kept = keptLabels.get(id);
    if (kept === undefined) {
      const words = id === HIDDEN_KEY ? HIDDEN.label : CHANNEL_SECTIONS[id].label;
      const countNode = el("span", { class: "side-label-count" });
      const unread = el("span", { class: "side-label-dot", role: "img", "aria-label": t("sidebar.unread"), hidden: true });
      kept = { count: countNode, unread, label: foldLabel("h3", false, () => toggleFold(id), `${words} `, unread, countNode) };
      keptLabels.set(id, kept);
    }
    return kept;
  }

  // One section of chats under a label that folds (item 619), as any chat's row is drawn (a chat at work stands under
  // Working, as every chat does): its section, or null while it holds none. A search shows what it finds in a section
  // folded, as Working does; choosing chats to delete needs them in sight.
  function paintSection(id, members, foldedByChoice) {
    if (members.length === 0) {
      return null;
    }
    const folded = foldedByChoice && !selecting && !narrowed();
    const { count: countNode, unread, label } = sectionLabel(id);
    label.firstChild.setAttribute("aria-expanded", folded ? "false" : "true");
    setText(countNode, String(members.length));
    unread.hidden = !(folded && members.some((item) => hasUnread(item.row)));
    const section = keptSections.get(id) ?? el("section", { class: "side-group side-channel", "data-channel": id });
    keptSections.set(id, section);
    section.toggleAttribute("data-folded", folded);
    keepChildren(section, [label, ...(folded ? [] : cappedRows(id, members, sectionRow, itemId, itemIsOpen))]);
    return section;
  }

  // A chat's row in a section: its box while chats are being chosen, else its entry.
  function sectionRow(item) {
    if (item.kind !== "chat") {
      return ownerRow(item);
    }
    const chat = item.row;
    if (selecting) {
      const pick = chatPick(chat, selected.has(chat.id), toggle, agentOf(chat));
      rowNodes.set(chat.id, pick);
      return pick;
    }
    return keptEntry(chat);
  }

  // The sections of the channels' chats, at the foot of the list (item 619), then Hidden, the chats the owner hid (item
  // 2465): each has its label and its chats' rows. The ids of those painted are returned.
  function paintChannels(channelChats, hidden) {
    const sections = [];
    for (const id of Object.keys(CHANNEL_SECTIONS)) {
      const section = paintSection(
        id,
        channelChats.filter((item) => channelOf(item.row) === id),
        isFolded(id),
      );
      if (section !== null) {
        sections.push(section);
      }
    }
    const shelf = paintSection(HIDDEN_KEY, hidden, isFolded(HIDDEN_KEY));
    if (shelf !== null) {
      sections.push(shelf);
    }
    keepChildren(channelsNav, sections);
    return sections.map((section) => section.dataset.channel);
  }

  function pruneSections(ids) {
    for (const id of keptSections.keys()) {
      if (!ids.includes(id)) {
        keptSections.delete(id);
        keptLabels.delete(id);
      }
    }
  }

  // A chat's entry in the list as it was painted last, while what it shows is the same; else a new one (item 328).
  function keptEntry(chat) {
    const family = work.pinned.get(chat.id) ?? null;
    // What waits of it is in the key: a pinned chat whose step was answered, or that gained one, is drawn anew (the
    // pre-push review of item 836); so are the helpers its run waits on and what works for it in the background
    // (`GET /threads/view`, item 2010), which can come after the list was drawn (item 2446).
    const key = chatRowKey(
      chat,
      agentOf(chat),
      family?.children.length ?? 0,
      waits.byChat.get(chat.id) ?? null,
      waitsByChat.get(chat.id) ?? null,
    );
    const kept = keptRows.get(chat.id);
    if (kept !== undefined && sameChatRow(kept.key, key)) {
      rowNodes.set(chat.id, kept.link);
      return kept.node;
    }
    const node = chatEntry(chat, family);
    keptRows.set(chat.id, { key, node, link: rowNodes.get(chat.id) });
    return node;
  }

  // What waits and what works, at the top of the list under the pinned chats, as DotNext's chat list stands (item 1920):
  // Needs you, then Working, each a section with its label. What waits shows in every search, so that what the owner
  // must answer is never out of sight; what works as a search finds it. Working's label, with its count, folds what works.
  function paintActivity() {
    const matchesRow = (entry) => entry.chat === null ? needle === "" && shows !== "unread" : matches(entry.chat);
    const found = shows === "waiting" ? [] : work.working.filter(matchesRow);
    const entries = {
      waiting: shows === "working" ? [] : waits.waiting.map(waitingEntry),
      working: cappedRows(
        "working",
        found,
        workingEntry,
        (entry) => entry.chat?.id ?? null,
        (entry) => entry.chat !== null && entry.chat.id === routeThreadId,
      ),
    };
    const groups = activity === null ? [] : ACTIVITY_SECTIONS.filter(({ key }) => entries[key].length > 0);
    activityNav.hidden = groups.length === 0;
    const folded = isFolded(DOCK_KEY) && !narrowed();
    workingLabel.firstChild.setAttribute("aria-expanded", folded ? "false" : "true");
    setText(workingCount, String(found.length));
    activityNav.replaceChildren(
      ...groups.map(({ key, label }) =>
        el(
          "section",
          { class: "side-group", "data-section": key, "aria-label": label },
          key === "working" ? workingLabel : el("h3", { class: "side-label" }, label),
          ...(folded && key === "working" ? [] : entries[key]),
        ),
      ),
    );
    return groups.length > 0;
  }

  // An entry of what waits: the chat it is of, or a row that is no listed chat's (item 836). A chat a search finds is
  // marked, so that the search's Enter and the arrows reach it while what waits stands in every search.
  function waitingEntry(entry) {
    if (entry.chat === null) {
      return waitingRow(entry.row, onNavigate, agentOfRow(entry.row));
    }
    const node = chatEntry(entry.chat, entry.family ?? null);
    node.toggleAttribute("data-found", narrowed() && matches(entry.chat));
    return node;
  }

  // An entry of Working: a chat at work, or a row that is no chat's, each wearing the faces of the runs it delegated.
  function workingEntry(entry) {
    return entry.chat === null ? workRow(entry.row, onNavigate, entry.children, agentOfRow(entry.row)) : chatEntry(entry.chat, entry);
  }

  // The agents' names by id, as `GET /agents` last gave them (`paintFaces`): each row's first line names the agent whose
  // chat it is, the badge its two letters; Dot's own name is the owner's for it (item 420).
  const agentNames = new Map();
  /** Whose a chat is, for its row's first line: the team it leads, the agent of its latest run, else Dot. */
  function agentOf(chat) {
    if (chat.team !== null && chat.team !== undefined && chat.actor_id === chat.team.id) {
      return agentLabel(chat.team.name, chat.team.id);
    }
    return agentOfId(chat.actor_id ?? null);
  }
  // The rows already drawn take a name that came or changed in place: painting the lists again closes a menu a row opened.
  function relabel() {
    const say = (link, agent) => {
      setText(link.querySelector(".side-agent"), agent.name);
    };
    for (const chat of chats ?? []) {
      const link = rowNodes.get(chat.id);
      if (link !== undefined) {
        say(link, agentOf(chat));
      }
    }
    // The rows of the activity list (`.side-chat`), not the faces in them, which carry `data-actor` too (item 2256)
    // and have no name to relabel.
    for (const node of activityNav.querySelectorAll(".side-chat[data-actor]")) {
      say(node, agentOfId(node.dataset.actor === "" ? null : node.dataset.actor));
    }
  }
  function agentOfRow(row) {
    return agentOfId(row.actor_id ?? null);
  }
  function agentOfId(id) {
    return agentLabel(id === null || id === DOT_ID ? dotName() : (agentNames.get(id) ?? t("side.agent")), id ?? DOT_ID);
  }

  // A chat's entry: its row, wearing while its latest run works (`family`, that run's row and the runs it delegated;
  // null at rest) the faces of those runs (items 202 and 507).
  function chatEntry(chat, family) {
    const shown = { ...chat, ...(waitsByChat.get(chat.id) ?? {}) };
    const link = chatLink(shown, onNavigate, agentOf(chat), family === null ? [] : family.children, waits.byChat.get(chat.id) ?? null);
    rowNodes.set(chat.id, link);
    return chatRow(chat, link);
  }

  // A chat's row: its link and the button of its menu, which a right-click on the row and the context-menu key open
  // too (item 130).
  function chatRow(chat, link) {
    const more = el(
      "button",
      {
        class: "side-more",
        type: "button",
        title: t("sidebar.more"),
        "aria-label": t("sidebar.moreFor", { title: clip(chat.title, 120) }),
        "aria-haspopup": "menu",
        "aria-expanded": "false",
      },
      icon("ellipsis"),
    );
    more.addEventListener("click", () => {
      if (menuOpenedBy(more)) {
        closeMenu();
        return;
      }
      const box = more.getBoundingClientRect();
      openMenu({ label: chat.title, items: chatActions(chat), at: { x: box.left, y: box.bottom + 4 }, back: more, button: more });
    });
    link.addEventListener("keydown", (event) => {
      if (event.key === "ContextMenu" || (event.key === "F10" && event.shiftKey)) {
        event.preventDefault();
        const box = link.getBoundingClientRect();
        openMenu({ label: chat.title, items: chatActions(chat), at: { x: box.left + 16, y: box.bottom }, back: link });
      }
    });
    const row = el("div", { class: "side-chat", "data-chat": chat.id }, link, more);
    // On a phone a swipe to the left hides the chat, or under Hidden brings it back (item 2465): Delete is in its menu.
    swipeToAct(row, isHiddenChat(chat) ? t("sidebar.unhideRow") : t("sidebar.hideRow"), () => attempt(() => hideChat(chat, !isHiddenChat(chat))));
    // On a phone a finger's hold opens the row's menu (item 1079), as a right-click does with a mouse.
    openOnHold(row, () => ({ label: chat.title, items: renaming === null ? chatActions(chat) : [], back: link }));
    // While the row holds the name's field, a right-click is the field's own.
    row.addEventListener("contextmenu", (event) => {
      if (renaming !== null) {
        return;
      }
      event.preventDefault();
      openMenu({ label: chat.title, items: chatActions(chat), at: { x: event.clientX, y: event.clientY }, back: link });
    });
    return row;
  }

  /** @returns {Array<import("./menu.js").MenuEntry>} */
  function chatActions(chat) {
    /** @type {Array<import("./menu.js").MenuEntry | null>} */
    const actions = [
      chat.pinned_at === null
        ? { label: t("sidebar.pin"), icon: "pin", run: () => attempt(() => pinChat(chat, true)) }
        : { label: t("sidebar.unpin"), icon: "pinOff", run: () => attempt(() => pinChat(chat, false)) },
      readAction(chat),
      { label: t("sidebar.rename"), icon: "pencil", run: () => renameChat(chat) },
      { label: t("sidebar.copyLink"), icon: "link", run: () => attempt(() => copyLink(chat)) },
      // A bot's main chat (item 2609): Start fresh leaves it for an empty one, and it stays here as it is. It wears the
      // phone's mark and sits where the phone's does (item 2667): the last action of the menu, above Delete's group.
      typeof chat.main_of === "string"
        ? { label: t("fresh.startFresh"), icon: "squarePen", title: t("fresh.startFreshTitle"), run: () => attempt(() => startFresh(chat, chat.main_of)) }
        : null,
      "separator",
      // A chat above the list, with what waits or what works, is not in it, where the chats are chosen.
      aboveTheList(chat) ? null : { label: t("sidebar.select"), icon: "squareCheck", run: () => enterSelectMode(chat.id) },
      isHiddenChat(chat)
        ? { label: t("sidebar.unhideRow"), icon: "eye", run: () => attempt(() => hideChat(chat, false)) }
        : { label: t("sidebar.hideRow"), icon: "eyeOff", run: () => attempt(() => hideChat(chat, true)) },
      { label: t("sidebar.delete"), icon: "trash", danger: true, run: () => attempt(() => deleteChats([chat.id])) },
    ];
    return actions.filter((item) => item !== null);
  }

  // Mark read on an unread chat, Mark unread on a read one whose latest run is over (item 131); a daemon from before
  // item 131 sends no `unread`, and neither is offered.
  function readAction(chat) {
    if (hasUnread(chat)) {
      return { label: t("sidebar.markRead"), icon: "eye", run: () => attempt(() => markChat(chat, true)) };
    }
    if (chat.unread === false && ENDED.has(chat.latest_status)) {
      return { label: t("sidebar.markUnread"), icon: "eyeOff", run: () => attempt(() => markChat(chat, false)) };
    }
    return null;
  }

  // The focus follows the chat to its new place, and the list stays where the owner scrolled it (item 204): a pinned
  // chat goes to the top of the list, and an unpinned one in the list by its activity.
  async function markChat(chat, seen) {
    if (chat.id === routeThreadId) {
      keptUnread = seen ? null : chat.id;
    }
    if (seen) {
      await seeWithTasks(chat);
    } else {
      await api.patch(`/threads/${chat.id}`, { seen });
    }
    await load();
    rowNodes.get(chat.id)?.focus({ preventScroll: true });
  }

  async function startFreshTeam(entry) {
    await startFreshWithTeam(entry.id);
    await Promise.all([load(), loadFaces()]);
    toast("ok", t("fresh.yourNextMessageStartsA", { name: entry.name }));
  }

  // Start fresh with the bot whose main chat this is (item 2609): the chat stays in the list as it is, and the bot's
  // next message starts its new main chat. The chat open, the bot's empty chat opens in its place: the home for Dot,
  // with the cursor in its box, the bot's page for an agent.
  async function startFresh(chat, botId) {
    await startFreshWith(botId);
    await load();
    toast("ok", t("fresh.yourNextMessageStartsA", { name: botId === DOT_ID ? dotName() : (agentNames.get(botId) ?? botId) }));
    if (chat.id === routeThreadId) {
      location.hash = botId === DOT_ID ? homeHref : `#/agents/${botId}`;
      onNavigate();
      if (botId === DOT_ID) {
        requestCompose();
      }
    }
  }

  // Hide the chat from the list, or bring it back (item 2465): a flag, nothing of it goes; hidden, it can be had back at
  // once from the toast.
  async function hideChat(chat, hidden) {
    await api.patch(`/threads/${chat.id}`, { hidden });
    await load();
    if (hidden) {
      toast("ok", t("sidebar.chatHidden"), { label: t("run.undo"), run: () => attempt(() => hideChat(chat, false)) });
    } else {
      toast("ok", t("sidebar.chatShown"));
    }
  }

  async function pinChat(chat, pinned) {
    await api.patch(`/threads/${chat.id}`, { pinned });
    await load();
    rowNodes.get(chat.id)?.focus({ preventScroll: true });
  }

  // The chat's name becomes a field in its row: Enter or leaving it keeps a name that changed, Escape leaves the old
  // one, and an empty name is not kept. A key gives the focus back to the row; leaving the field leaves it where it went.
  function renameChat(chat) {
    const link = rowNodes.get(chat.id);
    if (link === undefined) {
      return;
    }
    const field = el("input", {
      class: "input side-rename",
      type: "text",
      value: chat.title,
      maxlength: "120",
      spellcheck: "false",
      autocomplete: "off",
      "aria-label": t("sidebar.chatName"),
    });
    let ended = false;
    // The row comes back at once, under the new name while the daemon keeps it.
    async function end(keep) {
      if (ended) {
        return;
      }
      ended = true;
      renaming = null;
      const title = field.value.trim();
      if (!keep || title === "" || title === chat.title) {
        paintLists();
        return;
      }
      chats = chats.map((one) => (one.id === chat.id ? { ...one, title } : one));
      paintLists();
      await attempt(() => api.patch(`/threads/${chat.id}`, { title }));
      await load();
    }
    field.addEventListener("keydown", (event) => {
      // WebKit ends the composition before the key that commits it, so that key shows only as keyCode 229 (item 116).
      if (event.isComposing || event.keyCode === 229) {
        return;
      }
      if (event.key === "Enter" || event.key === "Escape") {
        event.preventDefault();
        end(event.key === "Enter").then(() => rowNodes.get(chat.id)?.focus());
      }
    });
    field.addEventListener("blur", () => end(true));
    renaming = chat.id;
    keptRows.delete(chat.id);
    link.parentElement.replaceChildren(field);
    field.focus();
    field.select();
  }

  // The chat's address, which opens it in this browser or another one signed in to this Dot.
  async function copyLink(chat) {
    await copyText(`${location.origin}${location.pathname}#/runs/${chat.latest_run_id}`);
    toast("ok", t("sidebar.linkCopied"));
  }

  function toggle(id, checked) {
    if (checked) {
      selected.add(id);
    } else {
      selected.delete(id);
    }
    paintBar();
  }

  function toggleAll() {
    const shown = shownChats();
    if (shown.every((chat) => selected.has(chat.id))) {
      for (const chat of shown) {
        selected.delete(chat.id);
      }
    } else {
      for (const chat of shown) {
        selected.add(chat.id);
      }
    }
    paintLists();
  }

  // `chosen` is the chat whose menu began the choosing: it is ticked at the start, and the focus goes to its box.
  function enterSelectMode(chosen) {
    selecting = true;
    selected.clear();
    selected.add(chosen);
    paintLists();
    (rowNodes.get(chosen)?.querySelector("input.side-check") ?? cancelButton).focus();
  }

  // The list stays where it was scrolled to tick the chats (item 204): a box that had the focus hands it to its chat's
  // link.
  function leaveSelectMode() {
    selecting = false;
    selected.clear();
    paintLists();
  }

  async function deleteSelected() {
    await deleteChats([...selected]);
  }

  // Delete the chats `ids`, asked first: the ones chosen under Select, or the one of a chat's menu.
  async function deleteChats(ids) {
    if (ids.length === 0) {
      return;
    }
    const confirmed = await confirmDialog({
      title: ids.length === 1 && !selecting ? t("sidebar.deleteThis") : tCount(ids.length, "sidebar.deleteOne", "sidebar.deleteMany"),
      message:
        ids.length === 1
          ? t("sidebar.itsTasksGo")
          : t("sidebar.theirTasksGo"),
      confirmLabel: t("sidebar.delete"),
      danger: true,
      focusCancel: true,
    });
    if (!confirmed) {
      return;
    }
    // The chats leave the list at the yes (the owner's ask of 2026-11-19: many chats took seconds to delete and the
    // page showed nothing meanwhile); a delete that fails brings them back with why.
    const leaving = new Set(ids);
    for (const id of ids) {
      deleting.add(id);
    }
    chats = chats.filter((chat) => !leaving.has(chat.id));
    if (selecting) {
      leaveSelectMode();
    } else {
      paintLists();
    }
    if (routeThreadId !== null && leaving.has(routeThreadId)) {
      goTo(homeHref);
    }
    let outcome;
    try {
      outcome = await request("DELETE", "/threads", { ids });
    } catch (error) {
      for (const id of ids) {
        deleting.delete(id);
      }
      if (!disposed) {
        await load();
      }
      if (error instanceof ApiError && error.status === 409) {
        toast("error", BUSY_MESSAGE);
        return;
      }
      throw error;
    }
    if (disposed) {
      return;
    }
    for (const id of ids) {
      deleting.delete(id);
    }
    toast("ok", tCount(outcome.deleted.length, "sidebar.deletedOne", "sidebar.deletedMany"));
    await load();
  }

  // The run's page owns the run read; a sidebar list may arrive after that read has already settled.
  function setRunThread(runId, threadId) {
    if (disposed || routeRunId !== runId || routeThreadId === threadId) {
      return;
    }
    routeThreadId = threadId;
    markCurrent();
    seeOpenChat();
  }

  /** Find the chat of the latest run in the list; for an earlier run its page tells us the thread. */
  function locateRoute() {
    if (routeRunId === null || routeThreadId !== null || chats === null) {
      return;
    }
    const owner = chats.find((chat) => chat.latest_run_id === routeRunId);
    if (owner !== undefined) {
      setRunThread(routeRunId, owner.id);
    }
  }

  // The chats whose delete was asked and has not answered yet (deleteChats).
  const deleting = new Set();
  // The newest load answers for what is shown: an older answer that comes after it is dropped, not painted over it.
  let activityTicket = 0;
  let chatsTicket = 0;

  async function loadActivity() {
    const mine = ++activityTicket;
    try {
      const view = await sharedGet("/activity");
      if (disposed || mine !== activityTicket) {
        return;
      }
      activity = view;
    } catch (error) {
      if (activity === null) {
        console.warn("the activity of the sidebar could not be loaded", error);
      } else {
        readFailed("readFailed.sidebar", error);
      }
      return;
    }
    paintLists();
  }

  // The list and the helpers/background work shown beside its chats come from one view. The phone's
  // offline copy keeps the summaries only, as before; it does not claim that a helper is still working.
  async function showChats(view, mine) {
    if (disposed || mine !== chatsTicket) {
      return;
    }
    const all = view.threads.map((row) => row.summary);
    waitsByChat = new Map(view.threads.map((row) => [row.summary.id, { helpers: row.helpers, background: row.background }]));
    // A chat being deleted stays out of the list while its delete is under way, whatever a reload in between reads.
    chats = all.filter((chat) => !deleting.has(chat.id));
    failure = null;
    const known = new Set(all.map((chat) => chat.id));
    for (const id of [...selected]) {
      if (!known.has(id)) {
        selected.delete(id);
      }
    }
    await paintLoadedChats(mine);
  }

  async function loadChats() {
    const mine = ++chatsTicket;
    let tookLive = false;
    try {
      const view = await sharedGet(`/threads/view?limit=${listLimit}`, undefined, (fresh) => {
        tookLive = true;
        // The offline summaries do not tell us what the chats wait on. Draw the late answer directly even
        // when the summaries themselves did not change.
        void showChats(fresh, mine).catch((error) => readFailed("readFailed.chatList", error));
      });
      if (!tookLive) {
        await showChats(view, mine);
      }
    } catch (error) {
      if (disposed || mine !== chatsTicket) {
        return;
      }
      if (chats !== null) {
        readFailed("readFailed.chatList", error);
        return;
      }
      failure = error;
      await paintLoadedChats(mine);
    }
  }

  async function paintLoadedChats(mine) {
    // The bots stand over the chats (item 2256): the list is drawn once they are read, so that it does not jump down
    // under a pointer that was on a row when they came.
    await agentsRead;
    if (disposed || mine !== chatsTicket) {
      return;
    }
    paintLists();
    locateRoute();
    seeOpenChat();
  }

  function load() {
    void loadActivity();
    return loadChats();
  }

  const reloadSoon = debounce(load, 250);
  // The agents are read when the page may not know them as they are: as it opens, once a run ended (a run can make
  // one), when a page of it changed one, when the stream comes back and when the page comes back into view.
  const reloadFacesSoon = debounce(() => {
    loadFaces();
  }, 250);
  // What the rows say they wait on moves with a helper let go and with a command in the background (item 2010).
  const reloadWaitsSoon = debounce(loadChats, 250);
  const stopLifecycle = onLifecycle((event) => {
    if (RELOAD_KINDS.has(event.kind)) {
      reloadSoon();
    } else if (WAIT_KINDS.has(event.kind)) {
      reloadWaitsSoon();
    }
    // A run that starts may begin an agent's conversation (item 1233), and one that ends moves its face.
    if (event.kind === "run_started" || event.kind === "run_finished") {
      reloadFacesSoon();
    }
  });
  // A fast stream and the shell share one opening read. A late stream still catches up what it could not replay.
  const stopList = readOnOpen(load);
  // Faces have their own opening read. An initial list drawn before the stream is live does not count as a
  // reconnect for the faces: the first live only retries their read if it did not give the agents.
  let firstFacesLive = true;
  const stopLive = onLiveRead(() => {
    const first = firstFacesLive;
    firstFacesLive = false;
    const rereadFaces = () => {
      if (!disposed && agentsReadOnLive({ first, opened: facesGiven })) {
        reloadFacesSoon();
      }
    };
    void agentsRead.then(rereadFaces);
  });
  // The daemon tells of no change of a schedule: a page that made one says so, and the marks of the loops follow.
  window.addEventListener(SCHEDULES_CHANGED_EVENT, reloadSoon);
  // Nor of a team's (item 610): the chats with it are named and drawn as the team is now, and the group chats' rows at
  // the head of the list are the teams as they are now (item 2326: a team removed kept its row).
  window.addEventListener(TEAMS_CHANGED_EVENT, reloadSoon);
  window.addEventListener(TEAMS_CHANGED_EVENT, reloadFacesSoon);
  // Nor of an agent's (item 835): the faces at the top are the agents as they are now.
  window.addEventListener(AGENTS_CHANGED_EVENT, reloadFacesSoon);
  document.addEventListener("visibilitychange", onBackInView);
  window.addEventListener("focus", onBackInView);

  // Escape drops the selection, unless the search field or an open dialog took the key first.
  function onEscape(event) {
    if (event.key !== "Escape" || event.defaultPrevented || !selecting) {
      return;
    }
    if (event.target instanceof Element && event.target.closest("dialog") !== null) {
      return;
    }
    event.preventDefault();
    leaveSelectMode();
  }
  window.addEventListener("keydown", onEscape);

  search.addEventListener("input", () => {
    needle = foldSearch(search.value);
    searchFinds.setQuery(search.value);
    paintLists();
  });
  search.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      if (search.value !== "") {
        event.preventDefault();
        search.value = "";
        needle = "";
        searchFinds.setQuery("");
        paintLists();
      } else {
        search.blur();
      }
    } else if (event.key === "ArrowDown") {
      const first = rows()[0];
      if (first !== undefined) {
        event.preventDefault();
        first.focus();
      }
    } else if (event.key === "Enter") {
      const first = rows()[0];
      if (first !== undefined) {
        event.preventDefault();
        first.click();
      }
    }
  });
  // The arrows walk the rows of `rows()`, from Working into the list and back; up from the first, the search.
  function walkRows(event) {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") {
      return;
    }
    const nodes = rows();
    const index = nodes.indexOf(document.activeElement);
    if (index === -1) {
      return;
    }
    event.preventDefault();
    const next = nodes[index + (event.key === "ArrowDown" ? 1 : -1)];
    if (next !== undefined) {
      next.focus();
    } else if (event.key === "ArrowUp") {
      search.focus();
    }
  }
  list.addEventListener("keydown", walkRows);
  channelsNav.addEventListener("keydown", walkRows);

  paintLists();
  const agentsRead = loadFaces();

  // The sidebar is one component, in the window beside the page and as the drawer over it on a phone (item 294): a head
  // with the title, the search row, the list, and the foot's four tools, the same on both.
  const body = el("div", { class: "side-body" }, searchFinds.finds, el("nav", { class: "side-recent", "aria-label": t("sidebar.chats") }, bar, list, channelsNav));
  // Settings has the owner's name for a screen reader, which it does not show (WCAG 2.5.3: the name holds what is shown).
  function paintOwner() {
    const owner = shownOwner().trim();
    settingsLink.setAttribute("aria-label", owner === "" ? t("sidebar.settings") : t("sidebar.settingsOf", { owner }));
  }
  paintOwner();
  const sideHead = el(
    "div",
    { class: "side-head", "data-tauri-drag-region": "" },
    close,
    el("span", { class: "side-title" }, dotName()),
  );
  function placeForWidth() {
    close.replaceChildren(icon(PHONE.matches ? "x" : "panelLeft"));
  }
  placeForWidth();
  PHONE.addEventListener("change", placeForWidth);
  // While the settings are open the sidebar is their nav in place of the chats and the pages (item 562); a phone keeps the
  // sidebar as it is, its settings being a list of tabs on a page of their own.
  const settingsNav = buildSettingsNav({ homeHref, onCollapse, onNavigate });
  const element = el(
    "aside",
    { class: "sidebar", id: "sidebar", "aria-label": t("sidebar.sidebar") },
    sideHead,
    top,
    searchFinds.chips,
    unreadBar,
    body,
    foot,
    settingsNav.element,
  );
  closesOnSwipe(element, onCollapse);
  function paintMode() {
    if (routeTab === "settings" && !PHONE.matches) {
      element.dataset.mode = "settings";
      settingsNav.setRoute();
    } else {
      delete element.dataset.mode;
    }
  }
  PHONE.addEventListener("change", paintMode);
  // The name the owner calls Dot by, as it changes (item 420).
  onAssistant((names) => {
    setText(element.querySelector(".side-title"), names.name);
    composeButton.title = t("sidebar.writeTo", { name: dotName() });
    composeButton.setAttribute("aria-label", t("sidebar.writeTo", { name: dotName() }));
    paintOwner();
    // Dot's own rows and its entry read the name again (item 1265): a rename shows at once.
    void loadFaces();
  });
  return {
    element,
    focusSearch() {
      search.focus();
      search.select();
    },
    /** Open the one unread chat (item 2756), else narrow the list to the unread chats (item 2731), which the shell
     * opens the drawer on: true when it narrowed the list. */
    showUnread() {
      if (openTheOneUnread()) {
        return false;
      }
      search.value = "";
      needle = "";
      searchFinds.setQuery("");
      setShows("unread");
      return true;
    },
    /** `listener(count)` now and each time the number of unread chats changes; returns what stops it. */
    onUnreadCount(listener) {
      unreadListeners.add(listener);
      listener(unreadCount);
      return () => unreadListeners.delete(listener);
    },
    focusClose() {
      if (element.dataset.mode === "settings") {
        settingsNav.focusClose();
      } else {
        close.focus();
      }
    },
    setRunThread,
    setRoute({ tab, runId }) {
      // On a phone the list of unread chats is left once a chat is opened: the way back shows every chat again.
      if (PHONE.matches && shows !== "all") {
        shows = "all";
        paintLists();
      }
      routeTab = tab;
      paintMode();
      markAgents();
      mark(watchLink, tab === "watch");
      mark(savedLink, tab === "saved");
      mark(settingsLink, tab === "settings");
      // Settings › Connect apps is reached from Connect apps (item 545), which stands for it while it is open. The address
      // says it: Connectors is a page of the settings route since item 1336, no route of its own.
      const onConnectors = tab === "settings" && tabAt(location.hash) === "connectors";
      connectButton.toggleAttribute("data-current", onConnectors);
      // The styles read data-current; a screen reader reads aria-current, as the links of the pages give it (item 559).
      mark(connectButton, onConnectors);
      routeRunId = runId;
      routeThreadId = null;
      keptUnread = null;
      markCurrent();
      locateRoute();
    },
    dispose() {
      disposed = true;
      settingsNav.dispose();
      closeMenu();
      ageTicker.dispose();
      stopLifecycle();
      stopList();
      stopLive();
      window.removeEventListener(SCHEDULES_CHANGED_EVENT, reloadSoon);
      window.removeEventListener(TEAMS_CHANGED_EVENT, reloadSoon);
      window.removeEventListener(TEAMS_CHANGED_EVENT, reloadFacesSoon);
      window.removeEventListener(AGENTS_CHANGED_EVENT, reloadFacesSoon);
      document.removeEventListener("visibilitychange", onBackInView);
      window.removeEventListener("focus", onBackInView);
      window.removeEventListener("keydown", onEscape);
      PHONE.removeEventListener("change", placeForWidth);
      PHONE.removeEventListener("change", paintMode);
    },
  };
}
