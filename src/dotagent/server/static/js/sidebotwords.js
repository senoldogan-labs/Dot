// What the rows of the sidebar's bots and group chats say (item 2256), from what the page reads: pure, so the node tests
// read it (sidebots.js draws the rows).

import { isHiddenChat } from "./hiding.js";

// Dot's id among the agents (actors.js `DOT_ID`, which the page's faces read; that module needs the page).
const DOT_ID = "dot";
// The run states of a chat whose latest run works (`queued` is about to), as the list's own rows read them.
export const WORKING = new Set(["queued", "running", "ending"]);
// Bot-owned background work does not give the bot an unread conversation or make it look busy (DotEngine/Bots.swift).
const WORK_SOURCES = new Set(["initiative", "schedule", "team", "review"]);

/**
 * Whether a chat holds anything the owner has not seen (item 2756, pure): its own newest run's end, or one of its tasks'
 * (`unread_tasks`, the lanes no list holds; a daemon before it sends none). The phone's `ThreadSummary.hasUnread` says
 * the same.
 * @param {{ unread?: boolean, unread_tasks?: string[] }} chat
 * @returns {boolean}
 */
export function hasUnread(chat) {
  return chat.unread === true || (chat.unread_tasks ?? []).length > 0;
}

// One rule for what needs the owner and what counts as unread (item 2843), the phone's too (DotEngine/Bots.swift):
//
// - A chat needs the owner (`needsOwner`) when an ask waits in it (its own, a helper's or a task's) or its newest run is
//   blocked on one. It always shows, whatever the chat is: hidden, muted, one of Dot's own work. On the web it stands in
//   Needs you, a section that is always in sight and never a filter; on the phone it is in the list of unread chats.
// - A chat is ordinarily unread (`ordinaryUnread`) when its newest run, or one of its tasks', ended unseen (`hasUnread`),
//   unless the owner hid it; a bot's own work (a schedule's, an initiative's) is not the owner's conversation, but all of
//   a group's chats are. Muting a bot or a group (the phone's) drops its unread, never its asks.
//
// tests/fixtures/needs_owner.json holds the cases; tests/js/needsowner.test.js and DotEngine's NeedsOwnerTests read it.

/**
 * Whether a chat needs the owner (pure).
 * @param {{ id: string, latest_status: string }} chat
 * @param {Set<string>} asked the chats an ask waits in: the page's waiting rows, those of the chat's later runs, its
 *   helpers' and its tasks' included (`askedChats`)
 * @returns {boolean}
 */
export function needsOwner(chat, asked) {
  return asked.has(chat.id) || chat.latest_status === "blocked";
}

/**
 * Whether a chat is ordinarily unread (pure): see above.
 * @param {{ source?: string, unread?: boolean, unread_tasks?: string[], hidden_at?: number | null }} chat
 * @param {boolean} group whether it is a group chat's (every source counts)
 * @returns {boolean}
 */
export function ordinaryUnread(chat, group) {
  return hasUnread(chat) && !isHiddenChat(chat) && (group || !WORK_SOURCES.has(chat.source ?? ""));
}

/**
 * The chats an ask waits in (pure): those whose newest run, or whose chat, or the chat at the top of whose helpers'
 * delegations, a waiting row names (`run_id`, `thread_id`, `root_thread_id`). A chat whose newest run is not the one
 * that waits (an older run's ask, a helper's) is in it too, so a hidden one stays in sight.
 * @param {Array<{ run_id: string | null, thread_id?: string | null, root_thread_id?: string | null }>} rows
 * @param {Array<{ id: string, latest_run_id: string }>} chats
 * @returns {Set<string>}
 */
export function askedChats(rows, chats) {
  const byRun = new Map(chats.map((chat) => [chat.latest_run_id, chat.id]));
  const listed = new Set(chats.map((chat) => chat.id));
  const asked = new Set();
  for (const row of rows) {
    const newest = byRun.get(row.run_id);
    if (newest !== undefined) {
      asked.add(newest);
    }
    for (const id of [row.thread_id, row.root_thread_id]) {
      if (id !== undefined && id !== null && listed.has(id)) {
        asked.add(id);
      }
    }
  }
  return asked;
}

/**
 * The owners' chats that need the owner (pure), `except` aside, the one that moved last first (the larger id on a tie).
 * @param {Array<{ id: string, group: boolean, chats: Array<{ id: string, latest_status: string, updated_at: number }> }>} owners
 * @param {Set<string>} asked
 * @param {string | null} except the chat on screen
 * @returns {string[]}
 */
export function needsOwnerChats(owners, asked, except) {
  return newestFirst(owners.flatMap((owner) => owner.chats).filter((chat) => needsOwner(chat, asked) && chat.id !== except));
}

/**
 * The owners' ordinarily unread chats (pure), those of `muted` owners and `except` aside, newest first.
 * @param {Array<{ id: string, group: boolean, chats: Array<{ id: string, updated_at: number, source?: string, unread?: boolean,
 *   unread_tasks?: string[], hidden_at?: number | null }> }>} owners
 * @param {Set<string>} muted
 * @param {string | null} except
 * @returns {string[]}
 */
export function ordinaryUnreadChats(owners, muted, except) {
  return newestFirst(
    owners.filter((owner) => !muted.has(owner.id)).flatMap((owner) => owner.chats.filter((chat) => ordinaryUnread(chat, owner.group))).filter((chat) => chat.id !== except),
  );
}

/** @param {Array<{ id: string, updated_at: number }>} chats @returns {string[]} */
function newestFirst(chats) {
  return [...chats].sort((one, other) => other.updated_at - one.updated_at || (other.id > one.id ? 1 : -1)).map((chat) => chat.id);
}

// How many of a group chat's bots its row shows the faces of: two, in the square a bot's face takes.
const TEAM_FACES = 2;
// Where the ready-made bots are (item 2327): the Bots page with its gallery of single bots open and in sight
// (views/agents.js reads `ready`). The sidebar's bots menu and the new bot's dialog lead there.
export const READY_BOTS_HREF = "#/settings/agents?ready=bots";

/**
 * @typedef {{ id: string, name: string, look: object | null, state: "needs" | "working" | "rest",
 *   orderAt: number, unread: boolean, home: { latest_run_id: string } | null, hidden: boolean }} BotEntry
 * @typedef {{ id: string, name: string, members: Array<{ id: string, look: object | null }>,
 *   state: "needs" | "working" | "rest", orderAt: number, unread: boolean, hidden: boolean }} TeamEntry
 */

/**
 * One list, as DotEngine's orderedChatIDs: Dot first, then pins in pin order, then rows needing attention,
 * then the rest. Latest activity first in each unpinned tier; stable by id when the times are equal.
 * @param {BotEntry[]} bots
 * @param {TeamEntry[]} groups
 * @param {string[]} pinned
 */
export function orderedChatEntries(bots, groups, pinned) {
  const ranks = new Map();
  pinned.forEach((id, index) => {
    if (!ranks.has(id)) {
      ranks.set(id, index);
    }
  });
  const entries = [
    ...bots.map((row) => ({ kind: /** @type {const} */ ("bot"), row })),
    ...groups.map((row) => ({ kind: /** @type {const} */ ("group"), row })),
  ];
  const attention = ({ state, unread }) => state !== "rest" || unread;
  return entries.sort(({ row: a }, { row: b }) => {
    const featured = Number(b.id === DOT_ID) - Number(a.id === DOT_ID);
    const pin = (ranks.get(a.id) ?? pinned.length) - (ranks.get(b.id) ?? pinned.length);
    if (featured !== 0 || pin !== 0 || ranks.has(a.id)) {
      return featured || pin;
    }
    return Number(attention(b)) - Number(attention(a)) || b.orderAt - a.orderAt || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
  });
}

/**
 * The key of the owner's row that is the open page's (pure, item 2879): a group chat's own page marks that group's row.
 * An open chat marks its own row only: its bot's or its group's row stands for the owner, not for the chat, so marking it
 * too showed two rows as selected.
 * @param {string} tab
 * @param {string} hash
 * @returns {string | null}
 */
export function openOwnerKey(tab, hash) {
  const team = tab === "teams" ? (/^#\/teams\/([A-Za-z0-9_-]+)/.exec(hash)?.[1] ?? null) : null;
  return team === null ? null : `group:${team}`;
}

/** A title as the list compares it: no case, no accents, no outer space. */
const plainTitle = (text) => text.normalize("NFKD").replace(/\p{M}/gu, "").trim().toLowerCase();

/**
 * The bot whose own main chat `chat` is, or null (pure): its conversation with the owner (`mainChats` holds each bot's, by
 * the bot's id), with no title of its own or the bot's name for one. The bot's row stands for that chat (it opens it and is
 * marked while it is open), so the list draws one row for it, not the chat's too (item 2921, the owner's ask of
 * 2026-12-08: one row per chat). A chat with a title of its own, and any other chat of the bot, keeps its row.
 * @param {{ id: string, title?: string | null }} chat
 * @param {BotEntry[]} bots
 * @param {Map<string, string | null>} mainChats
 * @returns {BotEntry | null}
 */
export function botOfMainChat(chat, bots, mainChats) {
  const title = plainTitle(chat.title ?? "");
  return bots.find((bot) => mainChats.get(bot.id) === chat.id && (title === "" || title === plainTitle(bot.name))) ?? null;
}

/** A main chat outside the list's window still counts, unless it is already in the list. */
export function listedAndHome(own, home) {
  if (typeof home?.id !== "string" || own.some(({ id }) => id === home.id)) {
    return own;
  }
  return [...own, home].sort((a, b) => b.updated_at - a.updated_at);
}

/** Whether a team leads the chat: it is the group chat's then, not Dot's (item 2256). */
export function ledByTeam(chat) {
  return chat.team !== null && chat.team !== undefined && chat.team.id === chat.actor_id;
}

/**
 * A bot's chats among `chats` (pure), the one that moved last first: those of its latest run (`actor_id`, none for
 * Dot's) that no team leads. Its row and its menu's Mark read (item 2326) read the same ones.
 * @template {{ actor_id?: string | null, team?: { id: string } | null, updated_at: number }} Chat
 * @param {string} id
 * @param {Chat[]} chats
 * @returns {Chat[]}
 */
export function botChats(id, chats) {
  return chats.filter((chat) => (chat.actor_id ?? DOT_ID) === id && !ledByTeam(chat)).sort((one, other) => other.updated_at - one.updated_at);
}

/**
 * The chats of the bot or the team `open` is with, `open` among them (pure, item 2722): a chat a team leads goes with
 * the team's, any other with its bot's (Dot's for none), the one that moved last first.
 * @template {{ actor_id?: string | null, team?: { id: string } | null, updated_at: number }} Chat
 * @param {Chat} open
 * @param {Chat[]} chats
 * @returns {Chat[]}
 */
export function chatsAlike(open, chats) {
  return ledByTeam(open) ? teamChats(/** @type {string} */ (open.actor_id), chats) : botChats(open.actor_id ?? DOT_ID, chats);
}

/**
 * The chats a team leads among `chats` (pure), the one that moved last first.
 * @template {{ actor_id?: string | null, team?: { id: string } | null, updated_at: number }} Chat
 * @param {string} id
 * @param {Chat[]} chats
 * @returns {Chat[]}
 */
export function teamChats(id, chats) {
  return chats.filter((chat) => ledByTeam(chat) && chat.actor_id === id).sort((one, other) => other.updated_at - one.updated_at);
}

/**
 * Whether the lifecycle stream going live calls for a read of the agents (pure, item 2708). The stream replays nothing, so
 * the agents are read at every live but the first, when the read as Dot opened stands (item 2679). That read stands only
 * if it gave the agents: one that failed draws none, and the first live reads them again.
 * @param {{ first: boolean, opened: boolean }} live `first`: the first time the stream is live; `opened`: the newest read
 *   of the agents gave them
 */
export function agentsReadOnLive({ first, opened }) {
  return !first || !opened;
}

/**
 * The bots' rows (pure): one per agent of `agents` (the `GET /agents` summaries, Dot first, in their order), from the
 * chats the list holds (`chats`, a row each, `actor_id` the agent of its latest run, none for Dot's) and the chats that
 * wait for the owner (`waiting`, their ids). A chat a team leads is the group chat's, not its lead's.
 * A bot that exists only as a member of its team (items 2892 and 3808: a team has it, and it has no chat of its own with the
 * owner; the daemon says so with `team_only`) has no row while nothing of it waits for the owner: it is reached inside
 * its team.
 * @param {Array<{ record: { id: string, name: string, role: string, created_at?: number, look?: object | null, hidden_at?: number | null }, home?: { latest_run_id: string } | null, team_only?: boolean }>} agents
 * @param {Array<{ id: string, actor_id?: string | null, team?: { id: string } | null, latest_status: string,
 *   unread?: boolean, source?: string, updated_at: number, last_message?: string, title: string }>} chats
 * @param {Set<string>} waiting
 * @param {string} dotName what the owner calls Dot
 * @returns {BotEntry[]}
 */
export function botEntries(agents, chats, waiting, dotName) {
  return agents.flatMap(({ record, home, team_only: teamOnly }) => {
    const own = listedAndHome(botChats(record.id, chats), home);
    const conversations = own.filter((chat) => !WORK_SOURCES.has(chat.source));
    const needs = own.some((chat) => needsOwner(chat, waiting));
    const working = conversations.some((chat) => WORKING.has(chat.latest_status));
    if (teamOnly === true && !needs) {
      return [];
    }
    const newest = own[0];
    return {
      id: record.id,
      name: record.id === DOT_ID ? dotName : record.name,
      look: record.look ?? null,
      state: needs ? "needs" : working ? "working" : "rest",
      orderAt: newest?.updated_at ?? record.created_at ?? 0,
      unread: conversations.some((chat) => ordinaryUnread(chat, false)),
      home: home ?? null,
      // The owner hid it (item 2465): its row stands under Hidden while none of its chats waits for them. Dot never is.
      hidden: record.id !== DOT_ID && record.hidden_at !== null && record.hidden_at !== undefined,
    };
  });
}

/**
 * The group chats' rows (pure), from `GET /teams`: each team's name, the faces of its first bots, where it stands as a
 * bot's row does (item 2277: `needs` or `working` while one of the chats it leads does, `chats` being the list's rows and
 * `waiting` the ids of those that wait for the owner; the row shows it in its face and says it to a screen reader) and
 * whether one of its chats is unread. A team's row said nothing of its chats: a group chat at work showed nowhere at the
 * head of the sidebar (the owner's report of 2026-11-30).
 * @param {Array<{ record: { id: string, name: string, purpose?: string, created_at?: number, hidden_at?: number | null }, members?: Array<{ id: string, name: string,
 *   look?: object | null }>, latest?: { updated_at: number } | null, home?: object | null }>} teams
 * @param {Array<{ id: string, actor_id?: string | null, team?: { id: string } | null, latest_status: string,
 *   unread?: boolean, unread_tasks?: string[], source?: string, updated_at: number, last_message?: string }>} chats
 * @param {Set<string>} waiting
 * @returns {TeamEntry[]}
 */
export function teamEntries(teams, chats, waiting) {
  return teams.map(({ record, members, latest, home }) => {
    const bots = members ?? [];
    const own = listedAndHome(teamChats(record.id, chats), home);
    const needs = own.some((chat) => needsOwner(chat, waiting));
    const working = own.some((chat) => WORKING.has(chat.latest_status));
    return {
      id: record.id,
      name: record.name,
      members: bots.slice(0, TEAM_FACES).map((bot) => ({ id: bot.id, look: bot.look ?? null })),
      state: needs ? "needs" : working ? "working" : "rest",
      // A team with no chat yet stands where it was made, as a bot with none does.
      orderAt: Math.max(own[0]?.updated_at ?? 0, latest?.updated_at ?? 0, record.created_at ?? 0),
      unread: own.some((chat) => ordinaryUnread(chat, true)),
      // The owner hid it (item 2880): its row stands under Hidden while none of its chats waits for them, as a bot's does.
      hidden: record.hidden_at !== null && record.hidden_at !== undefined,
    };
  });
}

/**
 * What the owners' rows show, as one string, from the projection a paint already holds (`botEntries`, `teamEntries`) and
 * the pins: the rows are drawn again only when it changes. It is made from exactly what is rendered, and never builds the
 * projection itself (item 2842: the sidebar built it twice a paint, once to draw and once for this key).
 * @param {{ bots: BotEntry[], groups: TeamEntry[] }} owners
 * @param {readonly string[]} pins
 */
export function ownersKey({ bots, groups }, pins) {
  return JSON.stringify([bots.map(({ home, ...summary }) => ({ ...summary, home: home?.latest_run_id ?? null })), groups, pins]);
}

/**
 * The status on a bot's profile, with live connection first, then an ask (even in an older chat), then working.
 * @param {boolean} connected
 * @param {Array<{ summary: { latest_status: string, source?: string }, asks: number }>} rows the bot's own rows
 */
export function botProfileStatus(connected, rows) {
  if (!connected) return "offline";
  if (rows.some(({ summary, asks }) => asks > 0 || summary.latest_status === "blocked")) return "waiting";
  return rows.some(({ summary }) => WORKING.has(summary.latest_status) && !WORK_SOURCES.has(summary.source ?? "")) ? "working" : "connected";
}

/**
 * Show a connected service only if at least one of its tools is offered to this bot, not every service on the Mac.
 * @param {string[]} allowed
 * @param {{ servers: Array<{ name: string, tools: Array<{ name: string }> }>,
 *   accounts: Array<{ provider_name: string }>, skills: Array<{ name: string }> }} palette
 */
export function botProfileAbilities(allowed, palette) {
  const permits = (tool) => allowed.length === 0 || allowed.includes(tool);
  const apps = palette.servers.filter(({ tools }) => tools.some(({ name }) => permits(name))).map(({ name }) => name.replace(/[-_]+/g, " ").replace(/\b\p{L}/gu, (letter) => letter.toLocaleUpperCase()));
  if (["mail_search", "mail_read", "calendar_events"].some(permits)) apps.push(...palette.accounts.map(({ provider_name: name }) => name));
  return { apps: [...new Set(apps)], skills: permits("skill") ? palette.skills.map(({ name }) => name) : [] };
}
