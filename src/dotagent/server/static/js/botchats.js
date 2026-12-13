// The chats of the bot a chat is with (item 2722): a phone's Chats segment over the composer (dockbar.js) says how many
// of them work, wait for the owner or are unread, and opens them in a sheet (docksheet.js), each a row with the bot's
// face, the chat's title, the bot's name and how the chat stands; a tap shows that chat in place. The chats are
// `GET /threads/view`, read again when a run of any chat starts or ends, one asks the owner something or an answer comes
// back, and as the page comes back; a chat with no other chat of its bot has no segment. It is the one chats list of the
// bot (item 2983): Select ticks chats (Select all ticks the chats with no run under way, the main chat left out; Delete asks once and sends them to `DELETE /threads` together) and
// Show more reads the next older chats. The words are botchatwords.js.

import { botChatRows, mainChatId, mayHaveMore, nextLimit, otherChatsAttention, READ_LIMIT, selectableChats, selectAllChats, standWords } from "./botchatwords.js";
import { ApiError, request, sharedGet, unreachable } from "./api.js";
import { debounce, el, setText } from "./dom.js";
import { goTo } from "./hop.js";
import { t, tCount } from "./i18n.js";
import { onLifecycle, onLiveRead } from "./state.js";
import { icon } from "./icons.js";
import { confirmDialog, toast, toastError } from "./ui.js";

const READ_AGAIN_MS = 400;
const RELOAD_KINDS = new Set(["run_queued", "run_started", "run_finished", "approval_requested", "approval_decided", "takeover", "handback", "chat_rewound", "chat_titled"]);

/**
 * The chats of the bot the chat `threadId` is with. `face()` is a new face of that bot, `name` its name (a team's, for a
 * team's chat). Returns `rows()` (the chats listed now, `[]` before a read), `total()` and `attention()` (what the segment
 * says), `content()` (the sheet's rows), `refresh()` and `dispose()`. `onChange()` hears of every read that changed
 * what the chats say.
 * @param {{ threadId: string, name: string, face: () => Node, onChange: () => void }} options
 */
export function watchBotChats({ threadId, name, face, onChange }) {
  /** @type {import("./botchatwords.js").BotChatRow[]} */
  let rows = [];
  let told = false;
  let left = false;
  // How many of the newest chats are read, and whether the read came back full (older ones may wait).
  let limit = READ_LIMIT;
  let more = false;
  // Select mode: the chats ticked, by id.
  let selecting = false;
  /** @type {Set<string>} */
  const selected = new Set();
  // The summary of the open chat (it says whose chats these are) and the id of their main chat, read as Select begins.
  let openSummary = null;
  let mainId = null;
  let mainRead = Promise.resolve();
  // The newest read paints: the first live's read may answer before the one the page took as it opened.
  let reads = 0;

  async function load() {
    const mine = ++reads;
    try {
      const view = await sharedGet(`/threads/view?limit=${limit}`);
      if (left || mine !== reads) {
        return;
      }
      told = false;
      const next = botChatRows(view.threads, threadId, false);
      openSummary = view.threads.find((entry) => entry.summary.id === threadId)?.summary ?? openSummary;
      const wasMore = more;
      more = mayHaveMore(view.threads.length, limit);
      // A chat that left the list (deleted on another page or by the phone) is no longer ticked.
      const ids = new Set(next.map((chat) => chat.id));
      for (const id of [...selected]) {
        if (!ids.has(id)) {
          selected.delete(id);
        }
      }
      if (JSON.stringify(next) !== JSON.stringify(rows) || more !== wasMore) {
        rows = next;
        onChange();
      }
    } catch (error) {
      // A link that is down keeps the rows, which the stream's return reads again; anything else is told once.
      if (left || mine !== reads) {
        return;
      }
      if (!unreachable(error) && !told) {
        told = true;
        toastError(error);
      }
    }
  }

  /** What a row says: the bot's face, the chat's title, the bot's name and how the chat stands, and a check mark on the open one. */
  function rowBody(/** @type {import("./botchatwords.js").BotChatRow} */ chat, stand) {
    return [
      el("span", { class: "dock-chat-face", "aria-hidden": "true" }, face()),
      el(
        "span",
        { class: "dock-chat-text" },
        el("span", { class: "dock-chat-title" }, chat.title),
        el("span", { class: "dock-chat-line" }, name, stand === null ? null : el("span", { class: "dock-chat-stand" }, ` · ${stand}`)),
      ),
      chat.current && !selecting ? el("span", { class: "dock-chat-here", "aria-hidden": "true" }, icon("check")) : null,
    ];
  }

  /** @param {import("./botchatwords.js").BotChatRow} chat */
  function row(chat) {
    const stand = standWords(chat.stand);
    const words = [chat.title, name, stand].filter((part) => part !== null).join(", ");
    if (selecting) {
      const box = el("input", {
        class: "side-check",
        type: "checkbox",
        checked: selected.has(chat.id),
        // A chat with a run under way cannot be deleted: the daemon would refuse every chat with it.
        disabled: chat.holdsWork,
        "aria-label": words,
        onchange: () => {
          if (box.checked) {
            selected.add(chat.id);
          } else {
            selected.delete(chat.id);
          }
          label.classList.toggle("picked", box.checked);
          paintBar();
        },
      });
      const label = el(
        "label",
        { class: selected.has(chat.id) ? "dock-chat dock-chat-pick picked" : "dock-chat dock-chat-pick", "data-chat": chat.id, "data-stand": chat.stand },
        box,
        ...rowBody(chat, stand),
      );
      return el("li", { class: "dock-chat-item" }, label);
    }
    return el(
      "li",
      { class: "dock-chat-item" },
      el(
        "button",
        {
          class: "dock-chat",
          type: "button",
          "data-chat": chat.id,
          "data-stand": chat.stand,
          "aria-label": words,
          "aria-current": chat.current ? "true" : null,
          onclick: () => {
            if (!chat.current) {
              goTo(`#/runs/${chat.runId}`);
            }
          },
        },
        ...rowBody(chat, stand),
      ),
    );
  }

  // The bar over the list: Select while choosing has not begun; the count, Select all, Delete and Cancel while it has.
  const selectButton = el("button", { class: "btn sm", type: "button", onclick: () => choose(true) }, t("sidebar.select"));
  const count = el("span", { class: "grow side-count" });
  const allButton = el("button", { class: "btn sm", type: "button", onclick: () => toggleAll() }, t("sidebar.selectAll"));
  const deleteButton = el("button", { class: "btn danger solid sm", type: "button", onclick: () => deleteSelected() }, icon("trash"), t("sidebar.delete"));
  const cancelButton = el(
    "button",
    { class: "icon-btn", type: "button", title: t("sidebar.cancelSelection"), "aria-label": t("sidebar.cancelSelection"), onclick: () => choose(false) },
    icon("x"),
  );
  const bar = el(
    "div",
    { class: "dock-chats-bar" },
    selectButton,
    el("div", { class: "dock-chats-choose", hidden: true }, el("div", { class: "row" }, count, cancelButton), el("div", { class: "row" }, allButton, deleteButton)),
  );

  function paintBar() {
    const chooser = /** @type {HTMLElement} */ (bar.querySelector(".dock-chats-choose"));
    chooser.hidden = !selecting;
    selectButton.hidden = selecting;
    selectButton.disabled = rows.length === 0;
    const pickable = selectableChats(rows, mainId);
    const everyOne = pickable.length > 0 && pickable.every((chat) => selected.has(chat.id));
    setText(count, selected.size === 0 ? t("sidebar.chooseToDelete") : tCount(selected.size, "sidebar.selectedOne", "sidebar.selectedMany"));
    setText(allButton, everyOne ? t("sidebar.clear") : t("sidebar.selectAll"));
    allButton.disabled = pickable.length === 0;
    deleteButton.disabled = selected.size === 0;
  }

  // The main chat of this bot (or team) is not ticked by Select all: its entry says which it is, read as Select begins.
  async function readMain() {
    try {
      const [agents, teams] = await Promise.all([sharedGet("/agents"), sharedGet("/teams").catch(() => [])]);
      mainId = openSummary === null ? null : mainChatId(openSummary, agents, teams);
      paintBar();
    } catch (error) {
      // Without it Select all still leaves out the chats at work, which is what the daemon refuses.
      console.warn("the main chat could not be read for Select all", error);
    }
  }

  function choose(on) {
    selecting = on;
    selected.clear();
    if (on) {
      mainRead = readMain();
    }
    onChange();
  }

  async function toggleAll() {
    await mainRead;
    const next = selectAllChats(selectableChats(rows, mainId), selected);
    selected.clear();
    for (const id of next) {
      selected.add(id);
    }
    onChange();
  }

  // Delete the chats ticked: asked once, then one `DELETE /threads` for all of them; a chat with a task under way keeps
  // them all (409).
  async function deleteSelected() {
    // As the phone's list does: a chat that came to have a run under way since it was ticked is left out, not refused.
    const working = new Set(rows.filter((chat) => chat.holdsWork).map((chat) => chat.id));
    const ids = [...selected].filter((id) => !working.has(id));
    if (ids.length === 0) {
      if (selected.size > 0) {
        toast("error", t("side.busy"));
      }
      return;
    }
    const confirmed = await confirmDialog({
      title: tCount(ids.length, "sidebar.deleteOne", "sidebar.deleteMany"),
      message: ids.length === 1 ? t("sidebar.itsTasksGo") : t("sidebar.theirTasksGo"),
      confirmLabel: t("sidebar.delete"),
      danger: true,
      focusCancel: true,
    });
    if (!confirmed) {
      return;
    }
    let outcome;
    try {
      outcome = await request("DELETE", "/threads", { ids });
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        toast("error", t("side.busy"));
      } else {
        toastError(error);
      }
      return;
    }
    const opened = rows.some((chat) => chat.current && ids.includes(chat.id));
    selecting = false;
    selected.clear();
    toast("ok", tCount(outcome.deleted.length, "sidebar.deletedOne", "sidebar.deletedMany"));
    if (opened) {
      goTo("#/runs");
      return;
    }
    await load();
  }

  const readAgain = debounce(() => load(), READ_AGAIN_MS);
  const stopLifecycle = onLifecycle((event) => {
    if (RELOAD_KINDS.has(event.kind)) {
      readAgain();
    }
  });
  // The list is read again each time the stream is live, so that a chat started before this page followed it is listed.
  const stopLive = onLiveRead(load);
  load();

  return {
    rows: () => rows,
    total: () => rows.length,
    attention: () => otherChatsAttention(rows),
    content: () => {
      paintBar();
      const showMore = more
        ? el(
            "div",
            { class: "side-note" },
            el(
              "button",
              {
                class: "btn sm",
                type: "button",
                onclick: () => {
                  limit = nextLimit(limit);
                  load();
                },
              },
              t("side.showOlder"),
            ),
          )
        : null;
      return [bar, el("ul", { class: "dock-chats", "aria-label": t("dock.chats") }, ...rows.map(row)), ...(showMore === null ? [] : [showMore])];
    },
    refresh: load,
    dispose: () => {
      left = true;
      stopLifecycle();
      stopLive();
    },
  };
}
