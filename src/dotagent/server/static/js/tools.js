// One tool call of a run: a collapsed row that shows what ran and how it went, and opens to the arguments and output.

import { bubbleSave } from "./gallery.js";
import { experimentalBadge, isExperimentalTool } from "./experimental.js";
import { api, imageUrl } from "./api.js";
import { codeBlock } from "./codeblock.js";
import { clip, el, requestFile } from "./dom.js";
import { stepFiles } from "./filenames.js";
import { t, tCount, uiLocale } from "./i18n.js";
import { icon } from "./icons.js";
import { attempt, showImage } from "./ui.js";
import { showsWhy, whyText } from "./why.js";

// Dot Next's ToolKind.of and StepGroup.of: only adjacent successful calls share a disclosure.
/** @param {string} tool @returns {Exclude<keyof typeof WORDS, "webSearch">} */
export function stepKind(tool) {
  const name = tool.toLowerCase();
  if (name === "delegate" || name === "task" || name.startsWith("agent")) return "helper";
  if (/^(browser|web)|fetch|url/.test(name)) return "web";
  if (/^(screen|computer|desktop)|mouse|keyboard/.test(name)) return "screen";
  if (name.includes("wait") || name === "sleep") return "wait";
  if (/^find|search|grep|glob/.test(name)) return "search";
  if (/write|edit|patch|replace/.test(name)) return "edit";
  if (/^list_|read|^(cat|ls|view)$/.test(name)) return "read";
  if (/shell|bash|terminal|command|^run$/.test(name)) return "command";
  return "other";
}

const STEP_ICONS = {
  command: "terminal",
  read: "eye",
  edit: "pencil",
  search: "search",
  wait: "hourglass",
  web: "globe",
  screen: "pointer",
  helper: "hammer",
  other: "hammer",
};

const WORDS = {
  command: (count) => tCount(count, "steps.commandOne", "steps.commandMany"),
  read: (count) => tCount(count, "tools.flowReadOne", "tools.flowReadMany"),
  edit: (count) => tCount(count, "steps.editOne", "steps.editMany"),
  search: (count) => tCount(count, "steps.searchOne", "steps.searchMany"),
  webSearch: (count) => tCount(count, "steps.webSearchOne", "steps.webSearchMany"),
  web: (count) => tCount(count, "steps.webOne", "steps.webMany"),
  screen: (count) => tCount(count, "steps.screenOne", "steps.screenMany"),
  wait: (count) => tCount(count, "steps.waitOne", "steps.waitMany"),
  helper: (count) => tCount(count, "steps.helperOne", "steps.helperMany"),
  other: (count) => tCount(count, "steps.otherOne", "steps.otherMany"),
};

/** @param {Map<keyof typeof WORDS, number>} counts */
export function stepGroupWords(counts) {
  const parts = [...counts].map(([kind, count]) => WORDS[kind](count));
  const words =
    parts.length === 1 ? parts[0] : t("tools.flowAnd", { first: parts.slice(0, -1).join(", "), last: parts.at(-1) });
  return words.charAt(0).toLocaleUpperCase(uiLocale()) + words.slice(1);
}

/** @param {Map<keyof typeof WORDS, number>} before @param {Map<keyof typeof WORDS, number>} after */
function joinCounts(before, after) {
  const counts = new Map(before);
  for (const [kind, count] of after) counts.set(kind, (counts.get(kind) ?? 0) + count);
  return counts;
}

/** Incremental projection of successful rows onto disclosures, ordered by call position even when results arrive out of order.
 * @param {boolean} initiallyOpen
 */
export function stepGroups(initiallyOpen) {
  /** @type {WeakMap<Element, {counts: Map<keyof typeof WORDS, number>, body: HTMLElement | null, title: HTMLElement | null, mark: HTMLElement | null}>} */
  const finished = new WeakMap();

  return {
    /** @param {HTMLElement} row @param {string} tool */
    finish(row, tool) {
      if (finished.has(row) || row.parentElement === null) return;
      const kind = tool === "web_search" ? "webSearch" : stepKind(tool);
      /** @type {Map<keyof typeof WORDS, number>} */
      const counts = new Map([[kind, 1]]);
      finished.set(row, { counts, body: null, title: null, mark: null });
      const left = row.previousElementSibling;
      const right = row.nextElementSibling;
      const before = finished.get(left);
      const after = finished.get(right);
      if (before === undefined && after === undefined) return;

      const openRow = row.firstElementChild?.matches("details[open]");
      const openNeighbor =
        (before?.body === null && left.firstElementChild?.matches("details[open]")) ||
        (after?.body === null && right.firstElementChild?.matches("details[open]"));
      // Prefer the earlier disclosure so an unfolding reader keeps its control and its focus.
      let group = before?.body ? left : after?.body ? right : null;
      let view = finished.get(group);
      if (view === undefined) {
        const body = el("div", { class: "steps-body" });
        const title = el("span", { class: "steps-title" });
        const mark = el("span", { class: "steps-state" });
        group = el(
          "details",
          { class: "steps", open: initiallyOpen },
          el(
            "summary",
            { class: "steps-head" },
            mark,
            title,
            el("span", { class: "chev step-chevron" }, icon("chevronDown")),
          ),
          body,
        );
        (before === undefined ? row : left).before(group);
        view = { counts, body, title, mark };
        finished.set(group, view);
      }
      const { body, title, mark } = view;
      if (after?.body && right === group) body.prepend(row);
      else body.append(row);
      if (before !== undefined && left !== group) body.prepend(left);
      if (after !== undefined && right !== group) {
        if (after.body === null) body.append(right);
        else {
          if (right instanceof HTMLDetailsElement && right.open && group instanceof HTMLDetailsElement)
            group.open = true;
          body.append(...after.body.children);
          right.remove();
        }
      }
      if ((openRow || openNeighbor) && group instanceof HTMLDetailsElement) group.open = true;
      view.counts = joinCounts(joinCounts(before?.counts ?? new Map(), counts), after?.counts ?? new Map());
      title.textContent = stepGroupWords(view.counts);
      const glyph = view.counts.size === 1 && view.counts.has("command") ? "terminal" : "hammer";
      if (mark.firstElementChild?.getAttribute("data-icon") !== glyph) mark.replaceChildren(icon(glyph));
    },
  };
}

/** @param {string} words */
export function thoughtRow(words) {
  const label = el("span", { class: "thought-label" }, words);
  const text = el("div", { class: "thought-text" });
  const head = el(
    "summary",
    { class: "tool-head" },
    el("span", { class: "tool-state" }, icon("brain")),
    label,
    el("span", { class: "chev step-chevron" }, icon("chevronDown")),
  );
  const node = el("details", { class: "thought" }, head, el("div", { class: "tool-body" }, text));
  return { node, label, text };
}

/** The tool whose pictures stand as cards in the conversation (item 1969). */
export const GENERATED_PICTURE_TOOL = "generate_image";

const PRIMARY_KEYS = ["command", "url", "path", "query", "goal", "text", "name", "app", "ref", "title", "script", "key"];
const SUMMARY_CHARS = 200;
const TEXT_PREVIEW_CHARS = 6000;

// What kind of work the one-line status shows while this tool runs.
const KIND_OF_TOOL = {
  shell: "command",
  // A terminal is opened on a command and typed into; reading it and closing it say nothing a count of them would.
  terminal_open: "command",
  terminal_send: "command",
  web_extract: "page",
  memory: "memory",
  // The names an older run's steps carry (item 2775 made them the actions of `memory`).
  memory_save: "memory",
  memory_update: "memory",
  schedule_delete: "schedule",
  schedule_watch: "schedule",
  read_file: "read",
  write_file: "write",
  edit_file: "write",
  web_search: "search",
  web_fetch: "page",
  schedule_create: "schedule",
  schedule_list: "schedule",
};

/** The live status category of a tool. */
export function callKind(tool) {
  if (Object.hasOwn(KIND_OF_TOOL, tool)) {
    return KIND_OF_TOOL[tool];
  }
  if (tool.startsWith("browser_")) {
    return "browser";
  }
  if (tool.startsWith("desktop_")) {
    return "desktop";
  }
  return "other";
}

/** A short line for what the model asked the tool to do, taken from the most telling argument. */
export function describeArguments(args) {
  if (args === null || typeof args !== "object") {
    return "";
  }
  const action = typeof args.action === "string" ? args.action : "";
  for (const key of PRIMARY_KEYS) {
    const value = args[key];
    if (typeof value === "string" && value !== "") {
      return clip(`${action} ${value}`, SUMMARY_CHARS);
    }
  }
  return action;
}

function firstLine(text) {
  const line = text.split("\n").find((candidate) => candidate.trim() !== "");
  return line === undefined ? "" : clip(line, SUMMARY_CHARS);
}

// What a step shows of its command, its arguments and its result is a box of code with its head (item 537): the
// words of the part at its left, the wrap switch (the lines wrap from the start) and the copy of the whole of it.
function stepBlock(label, text, failed, copyText = text) {
  return codeBlock({ text, label, copyText, tone: failed ? "bad" : null, wrapped: true, className: "code-out" });
}

function textBlock(text, failed) {
  const view = stepBlock(failed ? t("tools.error") : t("tools.result"), text.length > TEXT_PREVIEW_CHARS ? text.slice(0, TEXT_PREVIEW_CHARS) : text, failed, text);
  if (text.length <= TEXT_PREVIEW_CHARS) {
    return view;
  }
  const more = el(
    "button",
    {
      class: "btn sm",
      type: "button",
      onclick: () => {
        view.querySelector("code").textContent = text;
        more.remove();
      },
    },
    t("tools.showAll", { count: text.length.toLocaleString(uiLocale()) }),
  );
  return el("div", { class: "stack tight" }, view, more);
}

/** A picture a tool returned as a small button that opens it full size: `label` names it, `full` the press. */
function thumbnail(name, label, full) {
  const image = el("img", { alt: label, loading: "lazy", decoding: "async" });
  const holder = el("button", { class: "shot", type: "button", "aria-label": full }, image);
  imageUrl(name).then(
    (url) => {
      image.src = url;
      holder.addEventListener("click", () => showImage(url, label));
    },
    (error) => {
      holder.replaceChildren(el("span", { class: "small muted" }, t("tools.imageUnavailable", { problem: error.message })));
      holder.disabled = true;
    },
  );
  return holder;
}

/**
 * A picture a run made (`generate_image`, item 1969), part of the answer: the picture itself at the width of the
 * conversation, no box round it, which opens full size on a press.
 */
export function pictureCard(name) {
  const image = el("img", { class: "shown-picture-image", alt: t("tools.pictureMade"), loading: "lazy" });
  const holder = el("button", { class: "shown-picture-open", type: "button", "aria-label": t("tools.pictureFull") }, image);
  imageUrl(name).then(
    (url) => {
      image.src = url;
      holder.addEventListener("click", () => showImage(url, t("tools.pictureMade")));
    },
    (error) => {
      holder.replaceChildren(el("span", { class: "small muted" }, t("tools.imageUnavailable", { problem: error.message })));
      holder.disabled = true;
    },
  );
  return el("figure", { class: "shown-picture" }, holder, bubbleSave("path", name));
}

/** @typedef {{ run_id: string, ts: number, kind: string, data: Record<string, unknown> }} PictureEvent */

/**
 * The pictures the run `runId` made, for the strip under its answer (item 2432): the names `generate_image` gave back
 * in its results that succeeded, among `events` (the run's own and those of the runs it delegated to), in the order
 * they were made, each once; none until the run ended (its own `run_finished` is among them). A picture the run only
 * read (`read_file` of a PNG) or a screenshot is no picture it made. Pure.
 * @param {string} runId
 * @param {PictureEvent[]} events
 * @returns {string[]}
 */
export function madePictures(runId, events) {
  if (!events.some((event) => event.run_id === runId && event.kind === "run_finished")) {
    return [];
  }
  const made = events
    .filter((event) => event.kind === "tool_result" && event.data.tool === GENERATED_PICTURE_TOOL && event.data.ok === true)
    .sort((one, other) => one.ts - other.ts);
  const names = made.flatMap((event) => (Array.isArray(event.data.images) ? event.data.images : [])).filter((name) => typeof name === "string");
  return [...new Set(names)];
}

/**
 * The strip of the pictures a run made (`madePictures`), under its answer once it ended (item 2432): the thumbnails
 * the tool rows draw, side by side, scrolled sideways when they are more than the line holds; each opens full size on
 * a press. A picture is fetched once for the page (`imageUrl` keeps it by name, the card of it in the flow's fetch
 * too) and drawn only once it comes near what is seen (`loading: lazy`).
 * @param {string[]} names
 */
function pictureStrip(names) {
  return el("div", { class: "answer-pictures", role: "list", "aria-label": t("tools.picturesMade") }, ...names.map((name) => el("div", { role: "listitem" }, thumbnail(name, t("tools.pictureMade"), t("tools.pictureFull")), bubbleSave("path", name))));
}

/** Put the strip of `names` under the answer `answer` (an `answerMessage`), over its foot,
 * in place of one drawn before; nothing when the run made no picture. */
export function showPictures(answer, names) {
  answer.querySelector(":scope > .answer-pictures")?.remove();
  if (names.length === 0) {
    return;
  }
  answer.querySelector(":scope > .answer-foot")?.before(pictureStrip(names));
}

/** Why the step ran (item 468), with the way to the rules when one of them decided it. */
function whyLine(decision, flags) {
  return el(
    "p",
    { class: "small why-line" },
    whyText(decision, flags),
    decision.source === "rule" ? " " : null,
    decision.source === "rule" ? el("a", { class: "why-rules", href: "#/settings/rules" }, t("tools.rules")) : null,
  );
}

function section(title, content) {
  return el("div", null, el("div", { class: "row" }, el("h4", null, title)), content);
}

// What a row calls each of Dot's own tools (item 513): what it does, in a few words, rather than the name a model calls.
/** @type {Record<string, import("./i18n.js").WordKey>} */
const TOOL_WORDS = {
  shell: "tools.shell",
  terminal_open: "tools.terminalOpen",
  terminal_send: "tools.terminalSend",
  terminal_read: "tools.terminalRead",
  terminal_close: "tools.terminalClose",
  read_file: "tools.readFile",
  write_file: "tools.writeFile",
  edit_file: "tools.editFile",
  list_dir: "tools.listDir",
  search_files: "tools.searchFiles",
  find_files: "tools.findFiles",
  web_search: "tools.webSearch",
  web_fetch: "tools.webFetch",
  web_extract: "tools.webExtract",
  web_crawl: "tools.webCrawl",
  browser_open: "tools.browserOpen",
  browser_new_tab: "tools.browserNewTab",
  browser_snapshot: "tools.browserSnapshot",
  browser_find: "tools.browserFind",
  browser_links: "tools.browserLinks",
  browser_act: "tools.browserAct",
  browser_eval: "tools.browserEval",
  browser_scroll: "tools.browserScroll",
  browser_read_text: "tools.browserReadText",
  browser_screenshot: "tools.browserScreenshot",
  browser_wait_text: "tools.browserWaitText",
  browser_back: "tools.browserBack",
  browser_switch_tab: "tools.browserSwitchTab",
  browser_close_tab: "tools.browserCloseTab",
  browser_upload: "tools.browserUpload",
  browser_fill_login: "tools.browserFillLogin",
  browser_create_login: "tools.browserCreateLogin",
  browser_logins: "tools.browserLogins",
  desktop_apps: "tools.desktopApps",
  desktop_open_app: "tools.desktopOpenApp",
  desktop_read: "tools.desktopRead",
  desktop_screenshot: "tools.desktopScreenshot",
  desktop_snapshot: "tools.desktopSnapshot",
  desktop_act: "tools.desktopAct",
  desktop_clipboard_read: "tools.desktopClipboardRead",
  desktop_clipboard_write: "tools.desktopClipboardWrite",
  apple_script: "tools.appleScript",
  mail_read: "tools.mailRead",
  mail_search: "tools.mailSearch",
  calendar_events: "tools.calendarEvents",
  phone_calendar_events: "tools.phoneCalendarEvents",
  phone_location: "tools.phoneLocation",
  phone_contacts_search: "tools.phoneContactsSearch",
  memory: "tools.memory",
  memory_search: "tools.memorySearch",
  // The names an older run's steps carry (item 2775 made them the actions of `memory`).
  memory_save: "tools.memorySave",
  memory_update: "tools.memoryUpdate",
  memory_forget: "tools.memoryForget",
  write_notes: "tools.writeNotes",
  update_plan: "tools.updatePlan",
  mark_plan_step: "tools.markPlanStep",
  skill: "tools.skill",
  delegate: "tools.delegate",
  message_agent: "tools.messageAgent",
  create_agent: "tools.createAgent",
  create_team: "tools.createTeam",
  consult: "tools.consult",
  notify: "tools.notify",
  show_page: "tools.showPage",
  show_cards: "tools.showCards",
  draft_message: "tools.draftMessage",
  ask_user: "tools.askUser",
  ask_secret: "tools.askSecret",
  close_question: "tools.closeQuestion",
  finish: "tools.finish",
  use_tools: "tools.useTools",
  schedule_create: "tools.scheduleCreate",
  schedule_list: "tools.scheduleList",
  schedule_delete: "tools.scheduleDelete",
  schedule_watch: "tools.scheduleWatch",
  find_help: "tools.findHelp",
  code_fetch: "tools.codeFetch",
  add_proof: "tools.addProof",
  agents_now: "tools.agentsNow",
  assign_work: "tools.assignWork",
  browser_captcha: "tools.browserCaptcha",
  browser_console: "tools.browserConsole",
  browser_extract: "tools.browserExtract",
  browser_requests: "tools.browserRequests",
  browser_viewport: "tools.browserViewport",
  browser_extension_load: "tools.browserExtensionLoad",
  browser_extension_list: "tools.browserExtensionList",
  browser_extension_remove: "tools.browserExtensionRemove",
  browser_action_save: "tools.browserActionSave",
  browser_action_run: "tools.browserActionRun",
  chats: "tools.chats",
  code_run: "tools.codeRun",
  generate_image: "tools.generateImage",
  judge_items: "tools.judgeItems",
  mail_draft: "tools.mailDraft",
  objective_add: "tools.objectiveAdd",
  objective_update: "tools.objectiveUpdate",
  objectives: "tools.objectives",
  pass_reply: "tools.passReply",
  react: "tools.react",
  read_agent_chat: "tools.readAgentChat",
  read_chat: "tools.readChat",
  recall: "tools.recall",
  recon: "tools.recon",
  review_work: "tools.reviewWork",
  safari_act: "tools.safariAct",
  safari_open: "tools.safariOpen",
  safari_read: "tools.safariRead",
  scope_add: "tools.scopeAdd",
  scope_list: "tools.scopeList",
  search_chats: "tools.searchChats",
  security_scan: "tools.securityScan",
  send_to_chat: "tools.sendToChat",
  skill_save: "tools.skillSave",
  todo_add: "tools.todoAdd",
  todo_drop: "tools.todoDrop",
  track_coding_work: "tools.trackCodingWork",
  vault_contacts: "tools.vaultContacts",
  wait_until: "tools.waitUntil",
  watch_video: "tools.watchVideo",
  work_orders: "tools.workOrders",
};

/** A name in words, its first letter capital: `draft_reply` reads "Draft reply". */
function sentence(name) {
  const words = name.replace(/[_-]+/g, " ").trim();
  return words === "" ? name : `${words[0].toUpperCase()}${words.slice(1)}`;
}

/** A server's name as a title: `microsoft-learn` reads "Microsoft Learn". */
function titled(name) {
  return name
    .split(/[_-]+/)
    .filter((word) => word !== "")
    .map((word) => `${word[0].toUpperCase()}${word.slice(1)}`)
    .join(" ");
}

/**
 * A task's words with the paths in it cut to their last two parts (item 669): a helper's row names what it is for, and
 * "/Users/dogan/Library/Application Support/Dot/workspace/housestory/brief.md" filled the row before the words that
 * said it. A path in backticks is cut whole, spaces and all; a bare one ends at a space. A path of two parts or fewer
 * stays as it is.
 */
export function shortPaths(text) {
  const cut = (path) => {
    const parts = path.split("/").filter((part) => part !== "");
    return parts.length <= 2 ? path : `…/${parts.slice(-2).join("/")}`;
  };
  return text.replace(/`(\/[^`\n]+)`/g, (_match, path) => `\`${cut(path)}\``).replace(/(^|\s)(\/(?:[^\s/]+\/){2,}[^\s/]*)/g, (_match, space, path) => `${space}${cut(path)}`);
}

/** What a tool's row calls it (item 513): one of Dot's in its own words ("Edit file"), an MCP tool by its server and
 * what it does, the server's name taken off the tool's own ("mcp__tavily__tavily_search" reads "Tavily · Search"), and
 * any other in words of its name. The name itself is the words' title. */
export function toolWords(tool) {
  if (Object.hasOwn(TOOL_WORDS, tool)) {
    return t(TOOL_WORDS[tool]);
  }
  const twin = opencodeTwin(tool);
  if (twin !== null && Object.hasOwn(TOOL_WORDS, twin)) {
    return t(TOOL_WORDS[twin]);
  }
  const mcp = /^mcp__(.+?)__(.+)$/.exec(tool);
  if (mcp === null) {
    return sentence(tool);
  }
  const [, server, name] = mcp;
  const own = server.replace(/-/g, "_").toLowerCase();
  const rest = name.toLowerCase().startsWith(`${own}_`) && name.length > own.length + 1 ? name.slice(own.length + 1) : name;
  return `${titled(server)} · ${sentence(rest)}`;
}

/**
 * The Dot tool that does what one of OpenCode's own tools does (item 2586), as `opencode_call` tells it on the Mac
 * (`agent/narration.py`): a run on a Zen free model calls "opencode_bash", which reads as Dot's "Command", not
 * "Opencode bash"; `null` for any other tool, or one of OpenCode's with no such twin.
 * @param {string} tool
 * @returns {string | null}
 */
function opencodeTwin(tool) {
  if (!tool.startsWith("opencode_")) {
    return null;
  }
  return OPENCODE_TWINS.get(tool.slice("opencode_".length)) ?? null;
}

/** @type {Map<string, string>} */
const OPENCODE_TWINS = new Map([
  ["bash", "shell"],
  ["read", "read_file"],
  ["edit", "edit_file"],
  ["write", "edit_file"],
  ["patch", "edit_file"],
  ["multiedit", "edit_file"],
  ["list", "list_dir"],
  ["glob", "search_files"],
  ["grep", "search_files"],
  ["webfetch", "web_fetch"],
  ["websearch", "web_search"],
  ["codesearch", "web_search"],
]);

/**
 * What a call a rule sent another way says it became (item 2452): a `delegate` the team's agents should take was sent to
 * the team instead, as the phone's row says; another call was sent another way.
 * @param {string} tool
 */
function steeredWord(tool) {
  return tool === "delegate" ? t("tools.steeredToTeam") : t("tools.steered");
}

// The order and middle cut match DotEngine's helperStep(of:).
function stepTarget(args) {
  if (args === null || typeof args !== "object") return "";
  for (const key of ["command", "url", "path", "file", "query", "goal", "name"]) {
    if (typeof args[key] !== "string") continue;
    const value = args[key].trim().replace(/\s+/gu, " ");
    if (value === "") continue;
    const characters = [...value];
    return characters.length <= 80 ? value : `${characters.slice(0, 40).join("")}…${characters.slice(-39).join("")}`;
  }
  return "";
}

const DOT_STEPS = new Set([
  "finish", "use_tools", "work_orders", "message_agent", "consult", "create_agent", "create_team", "agents_now",
  "notify", "show_page", "show_cards", "draft_message", "send_to_chat", "read_chat", "read_agent_chat", "search_chats",
  "chats", "ask_user", "ask_secret", "close_question", "memory", "memory_search", "recall",
  "memory_save", "memory_update", "memory_forget",
  "write_notes", "skill", "find_help", "schedule_create", "schedule_list", "schedule_delete", "schedule_watch",
  "update_plan", "mark_plan_step", "todo_add", "todo_drop", "react", "wait_until",
]);

/**
 * The words of one call's step row: what it did to its target, else the tool's name in the interface's language.
 * @param {string} tool
 * @param {string} kind
 * @param {string} target
 * @param {string} status
 * @returns {string}
 */
export function stepWords(tool, kind, target, status) {
  if (kind === "wait") return t(status === "running" ? "steps.waiting" : "steps.waited");
  if (kind === "helper" && target !== "") {
    const key = status === "running" ? "steps.helperRunning" : status === "done" ? "steps.helperDone" :
      status === "steered" ? "steps.helperSteered" : status === "refused" ? "steps.helperRefused" : "steps.helperFailed";
    return t(key, { target });
  }
  const own = DOT_STEPS.has(tool) || tool.startsWith("objective");
  if (!own && target !== "") {
    const words = {
      read: "steps.read", edit: "steps.edited", search: "steps.searched", web: "steps.browsed",
      command: status === "running" ? "steps.running" : "steps.ran",
    };
    if (Object.hasOwn(words, kind)) return t(words[kind], { target });
  }
  // Every tool reads by its name in the interface's language (item 2276), an OpenCode tool by its Dot twin's.
  const name = toolWords(opencodeTwin(tool) ?? tool);
  if (kind === "screen" && tool === "desktop_act") return target === "" ? t("steps.desktopAct") : `${t("steps.desktopAct")} · ${target}`;
  return target === "" ? name : `${name} · ${target}`;
}

/**
 * The X that ends a wait at work (item 2754): `wait_until` of the run `runId` comes back as held, and the run goes on.
 * @param {string} runId
 */
export function endWaitButton(runId) {
  const label = t("tools.endWait");
  const button = el("button", { type: "button", class: "btn ghost sm icon-only tool-end-wait", title: label, "aria-label": label }, icon("x"));
  button.addEventListener("click", (event) => {
    // The button sits in the row's summary: a press ends the wait, it does not open the row.
    event.preventDefault();
    event.stopPropagation();
    button.disabled = true;
    void attempt(async () => {
      await api.post(`/runs/${runId}/wait/end`, null);
    }).finally(() => {
      button.disabled = false;
    });
  });
  return button;
}

// The tools that write or read one file, by the `path` they are given (OpenCode's twins of them too): the file they
// name opens from the row (item 2781), whatever the result says.
const FILE_TOOLS = new Set(["write_file", "edit_file", "read_file", "opencode_write", "opencode_edit", "opencode_patch", "opencode_multiedit", "opencode_read"]);
// How many files a row names under it: more is a listing, not a result.
const MOST_STEP_FILES = 4;

/** The path a file tool was given, null for any other call.
 * @param {string} tool @param {unknown} args */
function filePathOf(tool, args) {
  if (!FILE_TOOLS.has(tool) || args === null || typeof args !== "object") {
    return null;
  }
  const asked = /** @type {Record<string, unknown>} */ (args);
  const given = asked.path ?? asked.file ?? asked.filePath;
  return typeof given === "string" ? given : null;
}

/** A file a step wrote, read or says it made, as a chip of its name that shows it beside the conversation: a note, a
 * recording, a download, a screenshot or an export opens where it is named. */
function stepFile(path) {
  const name = path.slice(path.lastIndexOf("/") + 1);
  return el(
    "button",
    { class: "step-file", type: "button", title: t("prose.showTheFileValue", { value: path }), dataset: { path }, onclick: (event) => requestFile(event.currentTarget) },
    icon("file"),
    el("span", null, name),
  );
}

/**
 * One call, with its quiet step line and a disclosure for the arguments and result. `runId` is the run at work whose
 * call it is, `null` for a call of a run that ended: a wait of a run at work has an X that ends it (item 2754).
 */
export function toolRow({ tool, args, runId }) {
  const kind = stepKind(tool);
  const target = stepTarget(args);
  const glyph = kind !== "helper" && (DOT_STEPS.has(tool) || tool.startsWith("objective")) ? "dotStep" : STEP_ICONS[kind];
  const state = el("span", { class: "tool-state" }, icon(glyph));
  const asked = typeof args === "object" && args !== null ? Object.entries(args) : [];
  const aside = asked.filter(([key, value]) => key !== "command" && value !== null && value !== undefined && value !== "");
  const plain = typeof args === "object" && args !== null && typeof args.command === "string" && aside.length === 0 ? args.command : null;
  const summary = el("span", { class: "tool-sum" }, stepWords(tool, kind, target, "running"));
  const badges = el("span", { class: "cluster" });
  const endWait = tool === "wait_until" && runId !== null ? endWaitButton(runId) : null;
  const head = el(
    "summary",
    { class: "tool-head", title: tool },
    state,
    summary,
    isExperimentalTool(tool) ? experimentalBadge() : null,
    badges,
    endWait,
    el("span", { class: "chev step-chevron" }, icon("chevronDown")),
  );
  const body = el("div", { class: "tool-body" });
  const details = el("details", { class: "tool running" }, head, body);
  const shots = el("div", { class: "shots" });
  // The files the call wrote or says it made (item 2781), under its row.
  const files = el("div", { class: "step-files", hidden: true });
  // Why a call at work has not come back, when it waits on the owner (item 2659: a desktop step waits for them to
  // step away from the Mac), said under its row while it waits.
  const why = el("div", { class: "tool-wait", hidden: true });
  const node = el("div", { class: "stack tight" }, details, why, shots, files);
  let result = null;
  let cut = false;
  let built = false;

  function buildBody() {
    built = true;
    const argsText = JSON.stringify(args, null, 2);
    // A call the policy or the owner refused (item 2245), or one a rule sent another way (item 2452), is not a tool that
    // failed: its words are what the call was told, drawn as such and not as the red of an error.
    const refused = result !== null && result.refused === true && !result.ok;
    const steered = result !== null && result.steered === true && !result.ok;
    // replaceChildren writes a null as the word "null": a section that is not there is left out before (item 472).
    const parts = [
      plain === null ? stepBlock(t("tools.sent"), argsText, false) : stepBlock(t("tools.commandLabel"), plain, false),
      result === null
        ? el("div", { class: "small muted" }, cut ? t("tools.cutOff") : t("tools.stillRunning"))
        : result.text === ""
          ? section(
              refused ? t("tools.refused") : steered ? steeredWord(tool) : result.ok ? t("tools.result") : t("tools.error"),
              el("div", { class: "small muted" }, t("tools.noText")),
            )
          : textBlock(result.text, !result.ok && !refused && !steered),
      result === null || !showsWhy(result.decision, result.kind) ? null : section(t("tools.whyItRan"), whyLine(result.decision, result.flags ?? [])),
    ];
    body.replaceChildren(...parts.filter((part) => part !== null));
  }

  details.addEventListener("toggle", () => {
    if (details.open && (!built || result !== null)) {
      buildBody();
    }
  });

  /** Say under the row why the call waits (`text`), or nothing once it no longer does (""). */
  function waiting(text) {
    why.textContent = text;
    why.hidden = text === "";
  }

  /** Whether the call is still at work: no result came back and the run did not cut it off. */
  function pending() {
    return result === null && !cut;
  }

  function finish(outcome) {
    result = outcome;
    endWait?.remove();
    waiting("");
    details.classList.remove("running");
    const refused = outcome.refused === true && !outcome.ok;
    const steered = outcome.steered === true && !outcome.ok;
    const status = outcome.ok ? "done" : refused ? "refused" : steered ? "steered" : "failed";
    summary.textContent = stepWords(tool, kind, target || (typeof outcome.target === "string" ? outcome.target : ""), status);
    if (!outcome.ok) {
      const label = steered ? steeredWord(tool) : t(refused ? "tools.refused" : "tools.failed");
      badges.replaceChildren(el("span", { class: steered || refused ? "muted" : "tool-problem", role: "img", "aria-label": label },
        icon(steered ? "cornerUpRight" : refused ? "shield" : "x")));
    }
    head.title = refused
      ? `${t("tools.refused")}: ${firstLine(outcome.text) || tool}`
      : steered
        ? `${steeredWord(tool)}: ${firstLine(outcome.text) || tool}`
        : outcome.ok
        ? outcome.summary || tool
        : firstLine(outcome.text) || t("tools.failed");
    // A picture the run made is an answer, drawn by its own card (`pictureCard`), not a thumbnail of the row.
    shots.replaceChildren(...(outcome.tool === GENERATED_PICTURE_TOOL ? [] : outcome.images.map((name) => thumbnail(name, t("tools.screenshot"), t("tools.screenshotFull")))));
    // What a file tool says back is the file's own text or a word of thanks: only the path it was given is its file.
    const resultText = FILE_TOOLS.has(tool) || typeof outcome.text !== "string" ? "" : outcome.text;
    const named = outcome.ok ? stepFiles(filePathOf(tool, args), resultText, MOST_STEP_FILES) : [];
    files.replaceChildren(...named.map(stepFile));
    files.hidden = named.length === 0;
    if (details.open) {
      buildBody();
    }
  }

  /** The run is over: a call that never reported back was cut off. Returns whether this one was. */
  function settle() {
    if (result !== null || cut) {
      return false;
    }
    cut = true;
    endWait?.remove();
    waiting("");
    details.classList.remove("running");
    badges.replaceChildren(el("span", { class: "badge b-warn" }, t("tools.cutBadge")));
    if (details.open) {
      buildBody();
    }
    return true;
  }

  return { node, finish, settle, waiting, pending };
}

/** Whether a step's message, with `calls` the names of the tools the step called, is said on the way to them (item
 * 1131): any call but the finish, which the answer says, and the reaction on your message. */
export function narrates(calls) {
  return calls.some((name) => name !== "finish" && name !== "react");
}
