// What Dot shows while it opens and waits for the daemon (item 328): a curtain of the page's ground over the page that
// is being made, and on a phone that opens a chat it showed before, that chat's bar and composer where its page has
// them. A phone that let Dot go in the background so shows the chat at once, and the chat fills in once the phone's
// network has woken. Nothing says that Dot connects unless that takes longer than a phone's network takes to wake
// (RETURN_GRACE_MS); the curtain lifts once the page shows what it was opened for (PAGE_READY_EVENT, main.js).

import { MASCOT, settingValue } from "./appearance/settings.js";
import { badge } from "./badge.js";
import { CHAT_BOX_PX, composerFrame } from "./composer.js";
import { el, showAfter } from "./dom.js";
import { icon } from "./icons.js";
import { createMascotHead } from "./mascot.js";
import { readPref, UNREAD_CHATS_KEY, writePref } from "./prefs.js";
import { fitCentredStage } from "./stage.js";
import { RETURN_GRACE_MS } from "./state.js";
import { t } from "./i18n.js";

// What a chat's page showed last in its bar and its composer: `{ runId, name, title, sub, placeholder, mascot }`.
const LOOK_KEY = "dot.chatLook";

/** The event a page sends up once it shows what it was opened for, or why it cannot. */
export const PAGE_READY_EVENT = "dot:page-ready";

/** Remember what the page of the chat `runId` shows in its bar (whom it is with, item 1101) and as its composer's
 * placeholder, and its title with the agent and the model, which the curtain keeps in its hidden heading. */
export function keepChatLook(runId, name, title, sub, placeholder, mascot = false) {
  const look = JSON.stringify({ runId, name, title, sub, placeholder, mascot });
  if (readPref(LOOK_KEY) !== look) {
    writePref(LOOK_KEY, look);
  }
}

/** What the page of the chat `runId` showed last, or null when it was another chat's page or nothing readable is kept. */
function chatLook(runId) {
  let look;
  try {
    look = JSON.parse(readPref(LOOK_KEY) ?? "null");
  } catch {
    return null;
  }
  const fits =
    look !== null &&
    typeof look === "object" &&
    look.runId === runId &&
    typeof look.name === "string" &&
    typeof look.title === "string" &&
    typeof look.sub === "string" &&
    typeof look.placeholder === "string";
  return fits ? look : null;
}

/** The chat's page as far as it is known before the daemon answers: its bar, an empty conversation and its composer, in
 * the classes of the shell and the run page, so that each stands where the page will have it. The face before the title
 * keeps its room empty: an agent's look comes from the daemon. */
/** The bar's count of unread chats as the shell last painted it (`UNREAD_CHATS_KEY`), or nothing when there was none. */
function unreadCount() {
  const count = Number(readPref(UNREAD_CHATS_KEY) ?? "0");
  return Number.isInteger(count) && count > 0 ? el("span", { class: "side-opener-count", "aria-hidden": "true" }, String(count)) : null;
}

function chatPage(look, frame, note) {
  // Old copies have no mascot flag. The flag is scoped to the exact run above and never stores work status.
  const mascot = look.mascot === true && settingValue(MASCOT) === "shown";
  return el(
    "div",
    { class: "stage" },
    el(
      "header",
      { class: "stagebar", "data-centred": mascot ? "" : null },
      el(
        "div",
        { class: "stagebar-row" },
        el("div", { class: "stagebar-left" }, el("span", { class: "icon-btn" }, icon("chevronLeft"))),
        // The count of unread chats beside the way back as the page last had it (item 2731), so that the title stands
        // where it will once the list is read.
        unreadCount(),
        el(
          "div",
          { class: "stage-title" },
          ...(mascot
            ? [createMascotHead(look.name, "idle", "over", false).element]
            : [
                badge(look.name),
                el("span", { class: "stage-name" }, look.name),
                el("span", { class: "stage-heading" }, el("span", { class: "stage-heading-title" }, look.title), el("span", { class: "stage-heading-sub" }, look.sub)),
              ]),
        ),
        // The place of the panel's switch, so that the title has the room it will have (item 1329).
        el("div", { class: "stage-tools" }, el("div", { class: "stage-pill" }, el("span", { class: "icon-btn" }, icon("panelRight")))),
      ),
    ),
    el(
      "main",
      { class: "page", "data-layout": "run" },
      el("div", { class: "run-layout" }, el("div", { class: "run-main" }, el("div", { class: "run-thread" }, note), el("div", { class: "dock" }, frame.element))),
    ),
  );
}

/**
 * The curtain for a page that opens on the chat `runId` (null for any other page): `{ element, lift() }`. Its composer
 * shows the chat's draft and takes nothing (the curtain is inert); the page's own composer is the chat's once it is
 * lifted.
 */
export function openingCurtain(runId) {
  const note = el("div", { class: "waiting-note", hidden: true }, el("div", { class: "spinner" }), el("span", null, t("waiting.connectingToDot")));
  const showNote = showAfter(note, RETURN_GRACE_MS);
  showNote(true);
  const look = runId === null ? null : chatLook(runId);
  const frame =
    look === null
      ? null
      : composerFrame({
          label: t("waiting.message"),
          boxLabel: t("waiting.message"),
          placeholder: look.placeholder,
          maxPx: CHAT_BOX_PX,
          commands: [],
          send: () => undefined,
          sendLabel: t("waiting.send"),
          draftKey: runId,
        });
  const element = el("div", { class: "waiting", "aria-hidden": "true", inert: true }, look === null ? note : chatPage(look, frame, note));
  const bar = element.querySelector(".stagebar[data-centred]");
  const stopCentred = bar === null ? null : fitCentredStage(bar);
  return {
    element,
    lift() {
      showNote(false);
      stopCentred?.();
      frame?.dispose();
      element.remove();
    },
  };
}
