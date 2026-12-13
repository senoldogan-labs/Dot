// What the Chats sheet over a phone's composer says (item 2722), from what the page reads of the chats (`GET
// /threads/view`): the chats of the bot (or the team) the open chat is with, how each stands, in which order, and how
// many of the others want a look. The phone's `botChatRows` (DotEngine) says the same. Pure, so that Node reads it; the
// controller that reads the chats is botchats.js.

import { t } from "./i18n.js";
import { chatsAlike, ordinaryUnread, WORKING } from "./sidebotwords.js";

// Dot's id among the agents (as sidebotwords.js has it).
const DOT_ID = "dot";

// What the owner holds no conversation in: the chats a bot's own work opens (as DotEngine's `isConversation`).
const WORK_SOURCES = new Set(["initiative", "schedule", "team", "review"]);
// The statuses of a run the daemon will not delete its chat under (`WORKING_STATUSES`; `DELETE /threads` answers 409): an
// ask left for the owner holds none, so a chat that only "needs" the owner goes with its asks (the phone's `chatHoldsWork`).
const HOLDS_WORK = new Set(["queued", "running", "blocked", "ending"]);
// The order the stands are listed in: what waits on the owner, what works, what is unread, the rest.
const RANK = { needs: 0, working: 1, unread: 2, rest: 3 };

/**
 * @typedef {"needs" | "working" | "unread" | "rest"} ChatStand
 * @typedef {{ id: string, latest_run_id: string, title: string, source: string, latest_status: string, unread: boolean,
 *   unread_tasks?: string[], updated_at: number, hidden_at?: number | null, actor_id?: string | null, team?: { id: string } | null }} ChatSummary
 * @typedef {{ summary: ChatSummary, asks: number }} ChatRow a row of `GET /threads/view`
 * @typedef {{ id: string, runId: string, title: string, stand: ChatStand, current: boolean, holdsWork: boolean }} BotChatRow
 */

/**
 * How a chat stands (pure): what waits on the owner, what works, else whether it is unread. Unread is the one rule of
 * item 2843 (`ordinaryUnread`): a muted bot's or group's unread does not count, an ask always does, and a group's chats
 * all count where a bot's own work does not (item 3084, as the phone's sheet since item 3080).
 * @param {ChatRow} row
 * @param {boolean} group whether it is a group chat's (every source counts)
 * @param {boolean} muted whether the bot or group is muted
 * @returns {ChatStand}
 */
export function chatStand(row, group, muted) {
  if (row.asks > 0 || row.summary.latest_status === "blocked") {
    return "needs";
  }
  if (WORKING.has(row.summary.latest_status)) {
    return "working";
  }
  // A task's unread is its chat's (item 2756): no list holds a lane.
  return !muted && ordinaryUnread(row.summary, group) ? "unread" : "rest";
}

/**
 * The chats the sheet lists while the chat `open` is on screen (pure): every conversation of the bot (or the team) it is
 * with that is not hidden, a chat of its own work while it waits on the owner (item 2756; a blocked run waits too, item
 * 3084), and the open one whatever it is; those that wait on the owner or work first, then the unread, then the rest,
 * each part by its latest move first. A group's chats all count, as its unread does (`ordinaryUnread` with `group`): a
 * group chat of a work source is listed and counted here, where a bot's own work is not. `muted` is the bot's or the
 * group's, as the phone's home counts it. Empty when `open` is not among the rows.
 * @param {ChatRow[]} rows
 * @param {string} open
 * @param {boolean} muted whether the bot or group is muted
 * @returns {BotChatRow[]}
 */
export function botChatRows(rows, open, muted) {
  const here = rows.find((row) => row.summary.id === open);
  if (here === undefined) {
    return [];
  }
  const group = here.summary.team != null && here.summary.team.id === here.summary.actor_id;
  const own = new Map(rows.map((row) => [row.summary.id, row]));
  return chatsAlike(
    here.summary,
    rows.map((row) => row.summary),
  )
    // A chat that waits on the owner stands among them whatever it is (items 2756 and 3084), as the phone's sheet lists it.
    .filter(
      (summary) =>
        summary.id === open ||
        (own.get(summary.id)?.asks ?? 0) > 0 ||
        summary.latest_status === "blocked" ||
        ((group || !WORK_SOURCES.has(summary.source)) && (summary.hidden_at ?? null) === null),
    )
    .map((summary) => ({ summary, stand: chatStand(/** @type {ChatRow} */ (own.get(summary.id)), group, muted) }))
    .sort((one, other) => RANK[one.stand] - RANK[other.stand] || other.summary.updated_at - one.summary.updated_at || (one.summary.id < other.summary.id ? 1 : -1))
    .map(({ summary, stand }) => ({ id: summary.id, runId: summary.latest_run_id, title: summary.title, stand, current: summary.id === open, holdsWork: HOLDS_WORK.has(summary.latest_status) }));
}

/**
 * How many of the other chats work, wait on the owner or are unread (pure): what the Chats segment counts.
 * @param {BotChatRow[]} chats
 * @returns {number}
 */
export function otherChatsAttention(chats) {
  return chats.filter((chat) => !chat.current && chat.stand !== "rest").length;
}

/**
 * The words of how a chat stands; null for one at rest.
 * @param {ChatStand} stand
 * @returns {string | null}
 */
export function standWords(stand) {
  switch (stand) {
    case "needs":
      return t("tasks.waits");
    case "working":
      return t("tasks.working");
    case "unread":
      return t("dock.chatUnread");
    case "rest":
      return null;
  }
}

/** The chats read at first: as many as the sidebar reads (sidebar.js LIST_LIMIT). */
export const READ_LIMIT = 200;
// The most chats `GET /threads/view` answers.
const READ_CAP = 500;

/**
 * How many chats the next "Show more" reads (pure): another page, up to what the daemon answers.
 * @param {number} limit
 */
export function nextLimit(limit) {
  return Math.min(limit + READ_LIMIT, READ_CAP);
}

/**
 * Whether older chats may wait (pure): the read came back full at its limit and the limit can still grow.
 * @param {number} read how many chats the read answered
 * @param {number} limit
 */
export function mayHaveMore(read, limit) {
  return read >= limit && limit < READ_CAP;
}

/**
 * The chats Select all ticks and Delete can take (pure), as the phone's list does: those with no run under way (the
 * daemon refuses the whole delete while one has) and not the main chat of the bot or the team, `mainId` (null when not
 * known), which a bulk Select leaves where it is.
 * @param {BotChatRow[]} chats
 * @param {string | null} mainId
 * @returns {BotChatRow[]}
 */
export function selectableChats(chats, mainId) {
  return chats.filter((chat) => !chat.holdsWork && chat.id !== mainId);
}

/**
 * The chats ticked after Select all (pure): every chat that may be ticked (`selectableChats`), or none when every one of
 * them was ticked already.
 * @param {BotChatRow[]} selectable
 * @param {Set<string>} selected
 * @returns {string[]}
 */
export function selectAllChats(selectable, selected) {
  return selectable.length > 0 && selectable.every((chat) => selected.has(chat.id)) ? [] : selectable.map((chat) => chat.id);
}

/**
 * The id of the main chat of the bot or the team the chat `open` is with (pure): the `home` of its entry among `agents`
 * (Dot's among them, for a chat of no bot) or of the team that leads it among `teams`; null when none is known.
 * @param {{ actor_id?: string | null, team?: { id: string } | null }} open
 * @param {{ record: { id: string }, home?: { id?: string } | null }[]} agents
 * @param {{ record: { id: string }, home?: { id?: string } | null }[]} teams
 * @returns {string | null}
 */
export function mainChatId(open, agents, teams) {
  const byTeam = open.team != null && open.team.id === open.actor_id;
  const id = byTeam ? open.actor_id : (open.actor_id ?? DOT_ID);
  const home = (byTeam ? teams : agents).find((entry) => entry.record.id === id)?.home;
  return typeof home?.id === "string" ? home.id : null;
}
