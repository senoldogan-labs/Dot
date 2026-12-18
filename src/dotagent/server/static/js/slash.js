// The words of the composer's pickers, without the page, as the phone has them (DotNext's Sync/Pickers.swift and
// Words.swift, PLAN §22; the owner's word of 2026-11-28 that the desktop's `#`, `/` and `@` work as the phone's do): `/`
// offers Dot's commands, then the skills; `@` the agents and the teams, then the chats, then the accounts signed in; `#`
// the files this chat's runs changed. One panel, filtered as the owner types; a pick puts the item's token in the text,
// and at the send a `/skill` or an `@account` token becomes a pick of the message and leaves the words (`messagePicks`),
// `/plan` first asks for a plan first, and `/stop`, `/model` and `/side` act (`composerCommand`). composer.js draws the
// panel and listens to the keys. The web adds what only it has, after the phone's rows: the message modes and /teach
// among the commands (the run's dock names a mode by its command alone, item 495; teaching records the Mac's screen),
// and the connected apps after the accounts (a pick of an MCP server's tools, item 367, which the phone has not).

import { t } from "./i18n.js";
import { splitQuote } from "./quotebutton.js";

/** Rows per section, as the phone shows them. */
export const PICKER_LIMIT = 8;
/** How many chats the `@` panel reads, newest first, as the phone reads them (item 2755): it shows `PICKER_LIMIT` of
 * them, and typing narrows them by title, so an older chat is reached by its words. */
export const PICKER_CHATS = 200;
// Dot's own agent and the role it comes with, which the panel says in the owner's language.
const DOT_ID = "dot";
const DOT_ROLE = "Your assistant";

/**
 * @typedef {"command" | "skill" | "prompt" | "agent" | "team" | "chat" | "account" | "app" | "file"} PickerKind
 * @typedef {{ kind: "agent", id: string } | { kind: "team", id: string, agents: string[] }} PickerOwner
 *   Whose a chat's row is (item 2755): a bot's (Dot's own among them, id `dot`) or a group's, whose face the row wears.
 * @typedef {{ kind: PickerKind, token: string, name: string, detail: string, run?: () => void, owner?: PickerOwner, starter?: { server: string, prompt: { name: string, description?: string | null, arguments: { name: string, description?: string | null, required: boolean }[] } } }} PickerItem
 *   A row: the token a pick puts in the text, its name, a quiet description; `run`, for a command the web acts on at
 *   once (a mode, /teach), puts nothing in the text and acts; `owner`, for a chat, whose it is; `starter`, for an MCP
 *   server's prompt (item 2029), has no token: a pick asks for its arguments and puts the text the server expands it to
 *   in the box as a draft.
 * @typedef {{ kind: PickerKind, title: string, items: PickerItem[] }} PickerSection
 * @typedef {{ skills: PickerItem[], prompts: PickerItem[], agents: PickerItem[], teams: PickerItem[], chats: PickerItem[], accounts: PickerItem[], apps: PickerItem[], files: PickerItem[] }} PickerCatalog
 * @typedef {{ trigger: "/" | "@" | "#", word: string, start: number }} PickerWord
 * @typedef {{ id: string, title: string, latest_at: number, agent_id: string, team_id: string | null }} MentionChat
 *   A chat the `@` panel offers (`GET /api/threads/mentions`, item 2755), the newest first: whose it is, the group's
 *   when `team_id` names one, else the bot's of `agent_id` (`dot` for Dot's own).
 * @typedef {{ palette: { skills: { name: string, description: string }[], prompts?: { server: string, prompt: { name: string, description?: string | null, arguments: { name: string, description?: string | null, required: boolean }[] } }[], accounts: { address: string, provider_name: string, reads: string }[], servers: { name: string, tools: unknown[] }[] } | null, agents: { record: { id: string, name: string, role: string } }[] | null, teams: { record: { id: string, name: string, agents: string[], purpose: string } }[] | null, chats: MentionChat[] | null, changes: { files: { path: string, added: number, removed: number }[] } | null }} PickerSources
 */

/**
 * The word the caret ends that opens the panel: a word that starts with `/`, `@` or `#` and runs to the caret with no
 * space or line break, so that an address ("me@example.com") or a path ("a/b") opens nothing while an account's token
 * ("@me@example.com") stays open as it is typed. `start` is where the mark stands. Null when no such word ends there.
 * @param {string} text
 * @param {number} caret
 * @returns {PickerWord | null}
 */
export function pickerTrigger(text, caret) {
  const before = text.slice(0, caret);
  const start = Math.max(before.lastIndexOf(" "), before.lastIndexOf("\n")) + 1;
  const mark = before.charAt(start);
  if (mark !== "/" && mark !== "@" && mark !== "#") {
    return null;
  }
  return { trigger: mark, word: before.slice(start + 1), start };
}

// These are the words recognized by the composer. The picker supplies their descriptions, not another list of words.
const COMMANDS = {
  btw: { token: "/btw", describe: () => t("slash.btwHint") },
  side: { token: "/side", describe: () => t("slash.sideHint") },
  loop: { token: "/loop", describe: () => t("slash.loopHint") },
  plan: { token: "/plan", describe: () => t("slash.planHint") },
  model: { token: "/model", describe: () => t("slash.modelHint") },
  stop: { token: "/stop", describe: () => t("slash.stopHint") },
};

/** Dot's own commands in the `/` panel, the phone's six in its order, each with what it does.
 * @returns {PickerItem[]} */
export function dotCommands() {
  return Object.values(COMMANDS).map(({ token, describe }) => ({ kind: "command", token, name: token, detail: describe() }));
}

/** A name as an `@` token: its spaces as hyphens, as the phone writes it. */
function mention(name) {
  return `@${name.replaceAll(" ", "-")}`;
}

/**
 * The catalog of the panels from what the daemon answered, as the phone builds it (ChatScreen's `catalog`): the
 * palette's skills, accounts and MCP servers (`GET /api/palette`), the agents (`GET /api/agents`), the teams
 * (`GET /api/teams`), every chat but `threadId` by its title with whose it is (`GET /api/threads/mentions`, newest
 * first: `chatItems`), the files of this chat (`GET /api/runs/{id}/changes`, or null with no run). `when(ts)` says a
 * chat's last time as the chat list does.
 * Each source is null while it has not been read.
 * @param {PickerSources} sources
 * @param {string | null} threadId
 * @param {(ts: number) => string} when
 * @returns {PickerCatalog}
 */
export function pickerCatalog(sources, threadId, when) {
  const { palette, agents, teams, chats, changes } = sources;
  return {
    skills: (palette?.skills ?? []).map((skill) => ({ kind: "skill", token: `/${skill.name}`, name: skill.name, detail: skill.description })),
    prompts: (palette?.prompts ?? []).map(({ server, prompt }) => ({
      kind: "prompt",
      token: "",
      name: `${server} · ${prompt.name}`,
      detail: prompt.description ?? "",
      starter: { server, prompt },
    })),
    agents: (agents ?? []).map(({ record }) => ({
      kind: "agent",
      token: mention(record.name),
      name: record.name,
      detail: record.id === DOT_ID && record.role === DOT_ROLE ? t("agentpanel.yourAssistant") : record.role,
    })),
    teams: (teams ?? []).map(({ record }) => ({ kind: "team", token: mention(record.name), name: record.name, detail: record.purpose })),
    chats: chatItems(chats ?? [], agents ?? [], teams ?? [], threadId, when),
    accounts: (palette?.accounts ?? []).map((account) => ({
      kind: "account",
      token: `@${account.address}`,
      name: account.address,
      detail: [account.provider_name, account.reads].filter((part) => part !== "").join(" · "),
    })),
    apps: (palette?.servers ?? []).map((server) => ({
      kind: "app",
      token: mention(server.name),
      name: server.name,
      detail: t(server.tools.length === 1 ? "slash.oneAction" : "slash.actions", { count: server.tools.length }),
    })),
    files: (changes?.files ?? []).map((file) => ({ kind: "file", token: `#${file.path}`, name: file.path, detail: `+${file.added} −${file.removed}` })),
  };
}

/**
 * The `@` panel's chats (item 2755), as the phone's `chatPickerItems`: every chat of `chats` but `threadId`, in their
 * order (the newest first), each by its title, with the token the panel puts for a chat (`@"title"`, which a run finds
 * by its title with its `chats` tool), whose it is and its last time: a group's chat wears the group's faces and
 * says its name, any other the face and the name of its bot (Dot's own, `dot`). A chat of a group or a bot no longer
 * listed wears its bot's face and says only its time.
 * @param {MentionChat[]} chats
 * @param {{ record: { id: string, name: string } }[]} agents
 * @param {{ record: { id: string, name: string, agents: string[] } }[]} teams
 * @param {string | null} threadId
 * @param {(ts: number) => string} when
 * @returns {PickerItem[]}
 */
function chatItems(chats, agents, teams, threadId, when) {
  const bots = new Map(agents.map(({ record }) => [record.id, record.name]));
  const groups = new Map(teams.map(({ record }) => [record.id, record]));
  return chats
    .filter((chat) => chat.id !== threadId)
    .map((chat) => {
      const group = chat.team_id === null ? undefined : groups.get(chat.team_id);
      /** @type {PickerOwner} */
      const owner = group === undefined ? { kind: "agent", id: chat.agent_id } : { kind: "team", id: group.id, agents: [...group.agents] };
      const whose = group === undefined ? bots.get(chat.agent_id) : group.name;
      const time = when(chat.latest_at);
      return { kind: "chat", token: `@"${chat.title}"`, name: chat.title, detail: whose === undefined ? time : `${whose} · ${time}`, owner };
    });
}

/** The header of a section, the phone's words.
 * @param {PickerKind} kind */
function sectionTitle(kind) {
  return {
    command: t("slash.commands"),
    skill: t("slash.skills"),
    prompt: t("slash.mcpPrompts"),
    agent: t("slash.agents"),
    team: t("slash.teams"),
    chat: t("slash.chats"),
    account: t("slash.accounts"),
    app: t("slash.connectedApps"),
    file: t("slash.files"),
  }[kind];
}

/** `text` folded as the phone's `localizedStandardContains` folds it: no case, no accents. */
function folded(text) {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLocaleLowerCase();
}

/**
 * The panel's sections for `found`, as the phone's `pickerSections`: `/` the commands then the skills; `@` the agents,
 * the teams, the chats, the accounts (and the web's connected apps); `#` the files. A row shows when its name or token
 * holds what was typed, case and accents aside; empty sections are left out; each list read from the daemon shows at
 * most `limit` rows. The commands are a short list of the composer's own and show whole: the phone's six never reach
 * the limit, and the web's own after them (the modes, /teach) would be cut from sight by it.
 * @param {PickerWord} found
 * @param {PickerItem[]} commands
 * @param {PickerCatalog} catalog
 * @param {number} limit
 * @returns {PickerSection[]}
 */
export function pickerSections(found, commands, catalog, limit) {
  /** @type {[PickerKind, PickerItem[]][]} */
  const groups =
    found.trigger === "/"
      ? [
          ["command", commands],
          ["skill", catalog.skills],
          ["prompt", catalog.prompts],
        ]
      : found.trigger === "@"
        ? [
            ["agent", catalog.agents],
            ["team", catalog.teams],
            ["chat", catalog.chats],
            ["account", catalog.accounts],
            ["app", catalog.apps],
          ]
        : [["file", catalog.files]];
  const typed = folded(found.word);
  return groups
    .map(([kind, items]) => ({
      kind,
      title: sectionTitle(kind),
      items: items
        .filter((item) => typed === "" || folded(item.name).includes(typed) || folded(item.token).includes(typed))
        .slice(0, kind === "command" ? items.length : limit),
    }))
    .filter((section) => section.items.length > 0);
}

/** What a row says: the token of a command or a skill, the name of anything else, as the phone shows them.
 * @param {PickerItem} item */
export function rowName(item) {
  return item.kind === "command" || item.kind === "skill" ? item.token : item.name;
}

/**
 * The text with the panel's word (from `start` to `caret`) replaced by `token` and a space, as the phone's `completing`
 * does, and where the caret lands: after the space.
 * @param {string} text
 * @param {number} start
 * @param {number} caret
 * @param {string} token
 */
export function completing(text, start, caret, token) {
  const insert = `${token} `;
  return { text: `${text.slice(0, start)}${insert}${text.slice(caret)}`, caret: start + insert.length };
}

/**
 * The words of a message and what it picked, as the phone's `messagePicks`: `/plan` as the first word asks for a plan
 * first and leaves the words; a skill's, an account's or (the web's) a connected app's token of the catalog becomes a
 * pick and leaves the words, with the space or line break after it, so that a token the panel put at the start of a
 * line is a pick too. Other words stay as typed, agents', teams', chats' and files' tokens among them.
 * @param {string} words
 * @param {PickerCatalog} catalog
 * @returns {{ words: string, skills: string[], accounts: string[], apps: string[], planFirst: boolean }}
 */
export function messagePicks(words, catalog) {
  // The words and the white space between them, each a part of its own, so that a line break stays where it was.
  const parts = words.match(/\s+|\S+/g) ?? [];
  const blank = (part) => /^\s+$/.test(part);
  let planFirst = false;
  const first = parts.findIndex((part) => !blank(part));
  if (first !== -1 && parts[first].toLowerCase() === COMMANDS.plan.token) {
    planFirst = true;
    parts.splice(first, first + 1 < parts.length && blank(parts[first + 1]) ? 2 : 1);
  }
  const byToken = (items) => new Map(items.map((item) => [item.token, item.name]));
  const kinds = [
    { names: byToken(catalog.skills), picked: /** @type {string[]} */ ([]) },
    { names: byToken(catalog.accounts), picked: /** @type {string[]} */ ([]) },
    { names: byToken(catalog.apps), picked: /** @type {string[]} */ ([]) },
  ];
  const kept = [];
  let dropSpace = false;
  for (const part of parts) {
    if (blank(part)) {
      if (!dropSpace) {
        kept.push(part);
      }
      dropSpace = false;
      continue;
    }
    dropSpace = false;
    const kind = kinds.find((one) => one.names.has(part));
    if (kind === undefined) {
      kept.push(part);
      continue;
    }
    const name = kind.names.get(part);
    if (!kind.picked.includes(name)) {
      kind.picked.push(name);
    }
    dropSpace = true;
  }
  const [skills, accounts, apps] = kinds.map((kind) => kind.picked);
  return { words: kept.join("").trim(), skills, accounts, apps, planFirst };
}

/**
 * A command the composer does itself rather than send as words, as the phone's `composerCommand`: `/btw` or `/side`
 * with a question (an aside), `/loop` with a rhythm and a message, `/loop` without them (how to write it), `/stop`,
 * `/model`; anything else is a message.
 * @param {string} text
 * @returns {{ kind: "aside", question: string } | { kind: "loop", every: string, message: string } | { kind: "loopHow" } | { kind: "stop" } | { kind: "model" } | { kind: "message" }}
 */
export function composerCommand(text) {
  const trimmed = text.trim();
  const lower = trimmed.toLowerCase();
  for (const prefix of [COMMANDS.btw.token, COMMANDS.side.token]) {
    if (lower === prefix || lower.startsWith(`${prefix} `) || lower.startsWith(`${prefix}\n`)) {
      const question = trimmed.slice(prefix.length).trim();
      return question === "" ? { kind: "message" } : { kind: "aside", question };
    }
  }
  if (lower === COMMANDS.loop.token || lower.startsWith(`${COMMANDS.loop.token} `)) {
    const found = /^\s+(\d+\s*[mhMH])\s+([\s\S]+)$/.exec(trimmed.slice(COMMANDS.loop.token.length));
    return found === null ? { kind: "loopHow" } : { kind: "loop", every: found[1].replaceAll(" ", "").toLowerCase(), message: found[2].trim() };
  }
  if (lower === COMMANDS.stop.token) {
    return { kind: "stop" };
  }
  if (lower === COMMANDS.model.token) {
    return { kind: "model" };
  }
  return { kind: "message" };
}

/** The text with the panel's word (from `start` to `caret`) taken away, for a command the web acts on at once, and
 * where the caret lands.
 * @param {string} text
 * @param {number} start
 * @param {number} caret */
export function withoutWord(text, start, caret) {
  return { text: `${text.slice(0, start)}${text.slice(caret)}`, caret: start };
}

/**
 * What a send reads of the box (item 2708): the commands and the picks come from the words after a quote the box starts
 * with, as they do once a reopened draft has split that quote into the chip. A quote pasted in front of the words
 * (a Markdown quote) is `lead`, the text it stands as, which the send leaves where it is; `words` and what is read from
 * them start after it.
 * @param {string} text
 * @param {PickerCatalog} catalog
 */
export function readBox(text, catalog) {
  const { words } = splitQuote(text);
  return { lead: text.slice(0, text.length - words.length), words, command: composerCommand(words), read: messagePicks(words, catalog) };
}
