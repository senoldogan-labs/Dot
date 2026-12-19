// The entry point: sign-in, the frame with its sidebar and live indicators, and routing between the pages.

import { isAway, onAway } from "./infront.js";
import { loadLooks } from "./actors.js";
import { ApiError, clearToken, forgetImages, hasToken, loadToken, onAuthLost, pairWithCode, setToken, unreachable } from "./api.js";
import { lineOf } from "./linewords.js";
import { noteRefused } from "./linkfacts.js";
import { loadOwnThemes } from "./appearance/own.js";
import { loadAssistant } from "./assistant.js";
import { applyStoredSettings } from "./appearance/settings.js";
import { applyStoredAppIcon, currentAppIcon, onAppIconChange } from "./appicon.js";
import { forgetSentPictures } from "./attachments.js";
import { reportDismissed, setPageTitle, watchAttention } from "./attention.js";
import { createLeaveGuard } from "./leaveguard.js";
import { endCallOnTheWay } from "./talkcarry.js";
import { loadMacVoice } from "./macvoice.js";
import { wireConversationCopy } from "./clipboard.js";
import { el, OPEN_FILE_EVENT } from "./dom.js";
import { listenForHolds } from "./messagesheet.js";
import { listenForTimeDrags } from "./timereveal.js";
import { explain } from "./errors.js";
import { t, uiLanguage } from "./i18n.js";
import { icon, wordmark } from "./icons.js";
import { buildShell } from "./shell.js";
import { tellShellLanguage } from "./shelllanguage.js";
import { requestCompose } from "./shortcuts.js";
import { clearStage } from "./stage.js";
import { getSnapshot, onChange, refresh, runLifecycle } from "./state.js";
import { goTo, takeOpeningHash, takesThePlace, touchScreen } from "./hop.js";
import { applyStoredDensity, applyStoredWork, PHONE } from "./layout.js";
import { listedAs } from "./settingstabs.js";
import { LAST_CHAT_KEY, openedAtLastChat, readPref, writePref } from "./prefs.js";
import { applyStoredScheme, applyStoredTheme, followBarColour } from "./theme.js";
import { recoverRewinds } from "./rewind.js";
import { attempt, detailsFold, toast, toastError } from "./ui.js";
import { BROWSER, loadView } from "./viewload.js";
import { openingCurtain, PAGE_READY_EVENT } from "./waiting.js";
import * as runs from "./views/runs.js";

const DEFAULT_ROUTE = "/runs";
// The chat screen the owner was on last, a run's page or New chat: Dot opens there (item 286).
// Where a home-screen app added before item 286 starts (its manifest's start_url then): it opens the last chat instead.
const OLD_START = "#/activity";
// The pages of the earlier sidebar live on as pages of the settings (items 1336 and 1337); their old addresses lead there,
// with the query they carry (`?schedule=<id>`, `?thread=<id>`).
const MOVED = new Map([
  ["/memory", "/settings/memory"],
  ["/rules", "/settings/rules"],
  ["/system", "/settings/system"],
  // Connect apps and Customize are the settings' Connectors and Plugins (items 316, 317, 542 and 1336).
  ["/connect", "/settings/connectors"],
  ["/customize", "/settings/plugins"],
  // The agents' list, Diagnostics and the open source licences are pages of the settings too; an agent's own address,
  // its conversation, stays (`/agents/<id>`).
  ["/agents", "/settings/agents"],
  ["/diagnostics", "/settings/diagnostics"],
  ["/licences", "/settings/licences"],
  // The Activity page is gone (item 364): what it listed stands in the sidebar and on the home's Today strip.
  ["/activity", "/runs"],
]);
// The moved pages that carry an id after them: a schedule's editor, a plugin's or a service's own page.
const MOVED_PATTERNS = [
  { pattern: /^\/(schedules)(\/[A-Za-z0-9_-]+)?$/, to: (found) => `/settings/${found[1]}${found[2] ?? ""}` },
  { pattern: /^\/(?:customize|settings)\/skills(?:\/[^/]+)?$/, to: () => "/settings/plugins" },
  { pattern: /^\/customize\/(plugins|connectors)(\/[a-z0-9-]+)?$/, to: (found) => `/settings/${found[1]}${found[2] ?? ""}` },
];

/** Where the old address `path` leads now, or undefined for an address that did not move. */
function movedTo(path) {
  const found = MOVED.get(path);
  if (found !== undefined) {
    return found;
  }
  for (const { pattern, to } of MOVED_PATTERNS) {
    const match = pattern.exec(path);
    if (match !== null) {
      return to(match);
    }
  }
  return undefined;
}

/** The query of the address in the bar (`?thread=...`), with its question mark, or an empty string. */
function currentQuery() {
  const at = location.hash.indexOf("?");
  return at === -1 ? "" : location.hash.slice(at);
}

// The home comes with the shell. Load other pages when asked for; the service worker keeps the files as they are used.
// `layout` is put on the page element as `data-layout`, so the style sheets can give each kind of page its own width.
// `parent(params)` is the page a phone's Back leads to when nothing was opened before this page (item 338), or null
// for a page whose way back is the list of chats.
const ROUTES = [
  { tab: "runs", layout: "home", title: t("main.chat"), pattern: /^\/runs$/, view: runs, parent: () => null },
  { tab: "runs", layout: "run", title: t("main.task"), pattern: /^\/runs\/([A-Za-z0-9_-]+)$/, load: () => import("./views/run.js"), parent: () => null },
  {
    tab: "agents",
    layout: "page",
    title: t("main.agents"),
    pattern: /^\/agents(?:\/([A-Za-z0-9_-]+))?$/,
    load: () => import("./views/agents.js"),
    // An agent's page is its conversation (item 1233), so its way back is the list of chats, as a chat's is: the sidebar
    // opens it on a phone, and a Back to the Agents page between them left the chats behind. Opened by a link of the agents'
    // page, it still goes back there.
    parent: () => null,
  },
  { tab: "agents", layout: "page", title: t("main.handoffs"), pattern: /^\/team$/, load: () => import("./views/team.js"), parent: () => "/agents" },
  // A team of the owner's (item 610): its agents' faces, a box for a message to it, its routines and chats.
  { tab: "agents", layout: "page", title: t("main.team"), pattern: /^\/teams\/([A-Za-z0-9_-]+)(?:\/(edit))?$/, load: () => import("./views/teams.js"), parent: () => "/agents" },
  // The Mac's screen, live (item 1264).
  { tab: "watch", layout: "watch", title: t("main.watch"), pattern: /^\/watch$/, load: () => import("./views/watch.js"), parent: () => null },
  {
    tab: "settings",
    layout: "page",
    title: t("main.settings"),
    pattern: /^\/settings(?:\/([a-z]+)(?:\/([A-Za-z0-9_-]+))?)?$/,
    load: () => import("./views/settings.js"),
    // On a phone a page is a page of the list of the settings (item 330), a page Access holds a page of Access (item
    // 2649), and a page's own page (a schedule's editor) goes back to it; in a wider window the nav is always there.
    parent: ([tab, id]) =>
      tab === undefined || !PHONE.matches ? null : id !== undefined ? `/settings/${tab}` : listedAs(tab) === tab ? "/settings" : `/settings/${listedAs(tab)}`,
  },
  // What the owner saved from a chat, with its revisions (item 2867).
  { tab: "saved", layout: "page", title: t("main.saved"), pattern: /^\/saved$/, load: () => import("./views/saved.js"), parent: () => null },
  // Every control of the interface on one page, for checking a look; not linked from the sidebar.
  { tab: "settings", layout: "page", title: t("main.controls"), pattern: /^\/controls$/, load: () => import("./views/controls.js"), parent: () => null },
];

// The build a tab loaded again for as it opened, its pages being of another build than the daemon's (the service worker
// answered from its copy while the network woke): once per build, so that a copy answered again does not load the page
// again and again; the page then says that Dot was updated (item 328).
const RELOADED_KEY = "dot.reloadedFor";
// The token an address brought, kept for this tab alone until the daemon has proven that it holds it (item 559): a page
// loaded again meanwhile tries it again, where the address no longer has it.
const TRYING_KEY = "dot.tokenTrying";
// The longest the curtain stays over a chat's page that has not said it shows its chat (item 328).
const CURTAIN_MAX_MS = 3000;

const root = document.getElementById("app");
let session = null;
// The curtain over the page while Dot opens (waiting.js), lifted once the page shows what it was opened for. It
// belongs to the opening page alone: once a later page is shown under it, it is lifted at once, so the opening
// chat's bar and composer never stand over another page (item 3452).
let curtain = null;
let curtainPath = null;
// The direct page link, if there was one before the catalogue or a sign-in loaded.
let directOpeningPath = null;

function findRoute(path) {
  for (const route of ROUTES) {
    const match = route.pattern.exec(path);
    if (match !== null) {
      return { route, params: match.slice(1) };
    }
  }
  return null;
}

/** Where Dot opens: the chat screen the owner was on last (`LAST_CHAT_KEY`), else New chat. */
function startPath() {
  const last = readPref(LAST_CHAT_KEY);
  const found = last === null ? null : findRoute(last);
  return found !== null && found.route.tab === "runs" ? last : DEFAULT_ROUTE;
}

function currentPath() {
  const fragment = location.hash.startsWith("#") ? location.hash.slice(1) : "";
  return fragment === "" ? startPath() : fragment.split("?")[0];
}

/** Whether the page runs as an app of the home screen (a phone's) rather than in a browser's tab. */
function standalone() {
  return window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
}

/** The token from `#token=...`, which `dotx open` and `dotx url` put in the address, or null; it is moved out of the
 * address bar. */
function takeFragmentToken() {
  const opening = takeOpeningHash();
  directOpeningPath = opening.startsWith("#/") ? opening.slice(1).split("?")[0] : null;
  const current = location.hash;
  const value = new URLSearchParams(current.slice(1)).get("token");
  if (value === null && opening !== current) {
    // Keep a route chosen while the catalogue loaded, and try the original address's token as usual.
    return new URLSearchParams(opening.slice(1)).get("token") || null;
  }
  if (value === null || value === "") {
    return null;
  }
  // Dot.app and `dotx open` open at the token alone: Dot opens at the last chat screen, as at no page, and a chat that
  // is gone by now opens New chat in its place (items 810 and 2183): Dot.app opened a store started afresh at "Task not
  // found".
  const start = startPath();
  if (start !== DEFAULT_ROUTE) {
    openedAtLastChat(start);
  }
  history.replaceState(null, "", `${location.pathname}${location.search}#${start}`);
  return value;
}

// The token the address brought, until the daemon has proven that it holds it, and the one this browser kept before
// it (item 559). The page tries the new one and keeps it only once it is proven; one the daemon does not hold gives way
// to the one kept before, so that a link to Dot's address with any token in it signs nobody out.
let untried = null;
let keptBefore = null;

/** The token this tab was trying when it was loaded again, or null. */
function tokenTrying() {
  try {
    return sessionStorage.getItem(TRYING_KEY);
  } catch {
    return null;
  }
}

/** Keep `value` for this tab as the token it is trying; null lets it go. */
function keepTrying(value) {
  try {
    if (value === null) {
      sessionStorage.removeItem(TRYING_KEY);
    } else {
      sessionStorage.setItem(TRYING_KEY, value);
    }
  } catch {
    // A tab whose storage is blocked tries the token in memory alone.
  }
}

// ------------------------------------------------------------------------------------------------ screens

function screen(...children) {
  document.title = "Dot";
  liftCurtain();
  root.replaceChildren(
    el(
      "div",
      { class: "signin" },
      el("div", { class: "card" }, el("div", { class: "stack" }, el("h1", { class: "signin-mark" }, wordmark()), ...children)),
    ),
  );
}

/** Run `action` when Enter is pressed in `input`. */
function onEnter(input, action) {
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      action();
    }
  });
}

/** Whether the page was opened on the Mac Dot runs on (a loopback address), where the Dot app or Terminal signs it in
 * and a pairing code is for a phone. Only what the screen says depends on it: the ways in are the same everywhere. */
function onThisMac() {
  return ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);
}

/**
 * The sign-in screen (item 625): on a phone, one thing to do, type the code that Settings › Devices shows; on the Mac
 * Dot runs on, the Dot app or Terminal's `dotx open` signs the page in, and the code is said to be a phone's. The access
 * key and the commands of Terminal are the other ways in, in a fold that is shut unless the key is what failed
 * (`keyFailed`).
 */
function renderSignIn(message, keyFailed = false, refused = false) {
  // A sign-in code from Settings › Devices (item 267): the way in for an app on a phone's home screen, whose storage is
  // its own, so that it has none of the key Safari was given.
  const code = el("input", {
    class: "input mono",
    type: "text",
    autocomplete: "one-time-code",
    autocapitalize: "characters",
    spellcheck: "false",
    placeholder: t("signin.code"),
    "aria-label": t("signin.code"),
  });
  const input = el("input", {
    class: "input mono",
    type: "password",
    autocomplete: "off",
    autocapitalize: "off",
    spellcheck: "false",
    placeholder: t("signin.key"),
    "aria-label": t("signin.key"),
  });
  const local = onThisMac();
  const pairButton = el("button", { class: local ? "btn" : "btn primary", type: "button" }, t("signin.signIn"));
  const pair = async () => {
    const value = code.value.trim();
    if (value === "") {
      code.focus();
      return;
    }
    pairButton.disabled = true;
    let token;
    try {
      token = await pairWithCode(value);
    } catch (error) {
      renderSignIn(explain(error).text);
      return;
    }
    setToken(token);
    attempt(connect);
  };
  const submit = () => {
    const value = input.value.trim();
    if (value === "") {
      input.focus();
      return;
    }
    setToken(value);
    attempt(connect);
  };
  pairButton.addEventListener("click", () => attempt(pair));
  onEnter(code, () => attempt(pair));
  onEnter(input, submit);
  const problem = message === "" ? null : el("div", { class: "note bad", role: "alert" }, icon("alert"), el("span", null, message));
  // A key that Dot refused is said in the line's own words, with the way to pair again (item 1524): the code's field. The
  // line is a phone's, and the style shows it on a touch screen alone (shell.css): a touch screen can reach the page
  // after its first frames, when this is drawn, as the phone browser tests saw (item 966).
  const said = refused ? lineOf({ online: true, copyFrom: null, waiting: 0, reconnecting: false, lastContact: null, refused: true, now: Date.now() }) : null;
  const refusedLine =
    said === null
      ? null
      : el(
          "div",
          { class: "link-line", role: "alert", "data-kind": "refused" },
          el("span", { class: "link-line-mark", "aria-hidden": "true" }, icon("alert")),
          el("span", { class: "link-line-text" }, said.text),
          el("button", { class: "btn sm link-line-action", type: "button", onclick: () => code.focus() }, said.action ?? ""),
        );
  // On the Mac Dot runs on the code is not the way: the Dot app, or Terminal, opens this page signed in. The code is a
  // phone's, said as such under it.
  const intro = local
    ? [
        el("p", null, t("signin.macIntro")),
        el("p", { class: "muted" }, t("signin.macPhone")),
      ]
    : [el("p", { class: "muted" }, t("signin.phoneIntro"))];
  screen(
    refusedLine,
    ...intro,
    problem,
    code,
    pairButton,
    el(
      "details",
      { class: "signin-other", open: keyFailed },
      el("summary", null, t("signin.other")),
      el(
        "div",
        { class: "stack tight" },
        el("div", { class: "hint" }, t("signin.keyHint")),
        input,
        el("button", { class: "btn", type: "button", onclick: submit }, t("signin.withKey")),
        // The commands are the expert's: one fold further in, so that they stay out of sight when a key that was typed
        // and refused has opened the other ways.
        el(
          "details",
          { class: "error-details" },
          el("summary", null, t("signin.terminal")),
          el(
            "div",
            { class: "stack tight" },
            el("div", { class: "hint" }, t("signin.terminalOpen")),
            el("code", { class: "code-line" }, "dotx open"),
            el("div", { class: "hint" }, t("signin.terminalUrl")),
            el("code", { class: "code-line" }, "dotx url"),
            el("div", { class: "hint" }, t("signin.terminalVenv")),
            el("code", { class: "code-line" }, ".venv/bin/dotx open"),
          ),
        ),
      ),
    ),
  );
  code.focus();
}

// A daemon out of reach is asked again by itself (item 200): soon at first, since it may be starting or the Mac waking,
// then less often; at once when the browser is back on the network or the page back in view.
const RETRY_FIRST_MS = 2000;
const RETRY_MAX_MS = 30000;
let retryPause = RETRY_FIRST_MS;
let stopRetry = () => {};

function retryNow() {
  stopRetry();
  attempt(connect);
}

function renderUnreachable(message) {
  const when = el("span", null, "");
  screen(
    el("div", { class: "note bad" }, icon("alert"), el("span", null, message)),
    el("p", { class: "muted" }, t("main.thisPageTriesAgainBy")),
    el("p", { class: "muted" }, when),
    el("div", { class: "cluster" }, el("button", { class: "btn primary", type: "button", onclick: retryNow }, icon("refresh"), t("main.tryAgain"))),
    el(
      "details",
      { class: "error-details" },
      el("summary", null, t("main.moreHelp")),
      el("p", { class: "small muted" }, t("main.ifYouStartedDotFrom"), el("code", { class: "mono" }, "dotx daemon"), "."),
    ),
  );
  const due = Date.now() + retryPause;
  retryPause = Math.min(retryPause * 2, RETRY_MAX_MS);
  const tell = () => {
    when.textContent = t("main.tryingAgainInMaxS", { max: Math.max(1, Math.ceil((due - Date.now()) / 1000)) });
  };
  const inView = () => {
    if (document.visibilityState === "visible") {
      retryNow();
    }
  };
  tell();
  const ticker = setInterval(tell, 1000);
  const timer = setTimeout(retryNow, due - Date.now());
  window.addEventListener("online", retryNow);
  document.addEventListener("visibilitychange", inView);
  stopRetry = () => {
    clearInterval(ticker);
    clearTimeout(timer);
    window.removeEventListener("online", retryNow);
    document.removeEventListener("visibilitychange", inView);
    stopRetry = () => {};
  };
}

/** The daemon answered, with an error: it runs, so the screen says what failed rather than to start it. */
function renderFailed(error) {
  const cause = error.context && typeof error.context.error === "string" ? error.context.error : null;
  screen(
    el("div", { class: "note bad" }, icon("alert"), el("span", null, t("main.dotIsOpenButIt"))),
    el("div", { class: "cluster" }, el("button", { class: "btn primary", type: "button", onclick: () => attempt(connect) }, icon("refresh"), t("main.tryAgain"))),
    el(
      "details",
      { class: "error-details" },
      el("summary", null, t("main.details")),
      el("p", { class: "small muted mono" }, `${error.status}: ${error.message}`),
      cause === null ? null : el("p", { class: "small muted mono" }, cause),
      // The log's folder is where the daemon was told to keep it (DOT_LOG_DIR), which this page cannot know.
      el("p", { class: "small muted" }, t("main.dotSLogHasMore"), el("code", { class: "mono" }, "dotx service status"), t("main.namesItsFolder")),
    ),
  );
}

/** While Dot waits for the daemon as it opens: the curtain, with the chat's bar and composer when it opens on a chat
 * this browser showed before. */
function renderWaiting() {
  liftCurtain();
  curtainPath = currentPath();
  const found = findRoute(curtainPath);
  curtain = openingCurtain(found !== null && found.route.layout === "run" ? found.params[0] : null);
  root.replaceChildren(curtain.element);
}

function liftCurtain() {
  if (curtain !== null) {
    curtain.lift();
    curtain = null;
  }
  curtainPath = null;
}

/** Lift the curtain once the page of `layout` shows what it was opened for: a chat's page says so (PAGE_READY_EVENT),
 * within CURTAIN_MAX_MS; every other page at once. */
function liftWhenShown(layout, beforeReveal) {
  const cover = curtain;
  if (cover === null) {
    return;
  }
  if (layout !== "run") {
    liftCurtain();
    return;
  }
  const timer = setTimeout(() => {
    if (curtain === cover) liftCurtain();
  }, CURTAIN_MAX_MS);
  document.addEventListener(
    PAGE_READY_EVENT,
    (event) => {
      clearTimeout(timer);
      if (curtain === cover) {
        beforeReveal(event);
        liftCurtain();
      }
    },
    { once: true },
  );
}

/** Load the page again, once per build of the daemon's pages (`RELOADED_KEY`): whether it was loaded again. A tab whose
 * storage is blocked cannot count, and is not. */
function reloadForBuild(pages) {
  try {
    if (sessionStorage.getItem(RELOADED_KEY) === pages) {
      return false;
    }
    sessionStorage.setItem(RELOADED_KEY, pages);
  } catch {
    return false;
  }
  location.reload();
  return true;
}

// ------------------------------------------------------------------------------------------------ session

function endSession() {
  if (session !== null) {
    session.stop();
    session = null;
  }
}

function beginSession() {
  const controller = new AbortController();
  const shell = buildShell({ homeRoute: DEFAULT_ROUTE });
  let disposeView = () => undefined;
  // The curtain stays over the page until the page shows what it was opened for.
  if (curtain === null) {
    root.replaceChildren(shell.element);
  } else {
    root.prepend(shell.element);
  }

  // An entry of the tab's history whose page was opened by a link of the page before it says so
  // (`history.state.dotLinked`, item 338), so the browser's own Back and Forward and a reload keep a phone's Back as
  // it was: such a page goes back to the page before it; another goes to the page above it, or opens the chats. The
  // link is told by the click that leads to it, wherever on the page it is (a dialog, a helper's row that stops its
  // clicks), but in the sidebar, whose pages start anew, and but a click that opens another tab. The listener ends with
  // the session (item 559), as the phone's below does: a sign-in again in the same tab adds no second one.
  let linkedTo = null;
  document.addEventListener(
    "click",
    (event) => {
      const link = event.target instanceof Element ? event.target.closest("a[href^='#/']") : null;
      const plain = event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey;
      if (link instanceof HTMLAnchorElement && link.target === "" && plain && link.closest("#sidebar") === null) {
        const path = link.getAttribute("href").slice(1).split("?")[0];
        // A link to an old address counts for the page it leads to.
        linkedTo = movedTo(path) ?? path;
      }
    },
    { capture: true, signal: controller.signal },
  );
  // A chat chosen in the sidebar on a phone takes the place of the one left in the history (item 1321, hop.js). It is
  // told after the link's own handlers have run, so that a click one of them cancelled (the hold of a row, which opens
  // its sheet) goes nowhere; the sidebar's own click handler still runs.
  document.addEventListener(
    "click",
    (event) => {
      const link = event.target instanceof Element ? event.target.closest("a[href^='#/']") : null;
      if (
        link instanceof HTMLAnchorElement &&
        !event.defaultPrevented &&
        takesThePlace({
          plain: event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey,
          inSidebar: link.closest("#sidebar") !== null,
          sameTab: link.target === "",
          phone: PHONE.matches,
          touch: touchScreen(),
        })
      ) {
        event.preventDefault();
        location.replace(`${location.pathname}${location.search}${link.getAttribute("href")}`);
      }
    },
    { signal: controller.signal },
  );
  // The page on screen and whether it was opened by a link: Back is reckoned again when a phone turns (a settings tab
  // has a page above it on a phone alone).
  let current = null;

  /** Whether the page on screen at `path` was opened by a link of the page before it, kept in its history entry. Only
   * such an entry is written: writing the history as any page opens would cut short a move to another address begun
   * meanwhile (Chromium drops it), as one typed or asked for while Dot starts. */
  function linkedHere(path) {
    const state = history.state;
    const kept = state !== null && typeof state === "object" && state.dotPath === path && state.dotLinked === true;
    const linked = kept || linkedTo === path;
    linkedTo = null;
    if (linked && !kept) {
      history.replaceState({ ...(state !== null && typeof state === "object" ? state : {}), dotPath: path, dotLinked: true }, "");
    }
    return linked;
  }

  /** Where a phone's Back leads from the page `found`: the page before it, the page above it, or nowhere (null). */
  function backFrom(found, linked) {
    if (linked) {
      return { to: "history" };
    }
    const parent = found.route.parent(found.params);
    return parent === null ? null : { to: `#${parent}` };
  }

  PHONE.addEventListener(
    "change",
    () => {
      if (current !== null) {
        shell.setBack(backFrom(current.found, current.linked));
      }
    },
    { signal: controller.signal },
  );

  // Which page was asked for last: a page whose script came after another was asked for is not opened.
  let asked = 0;

  // A page that holds what the owner typed asks before it is swapped (`ctx.onBeforeLeave`, leaveguard.js, item 1337),
  // whatever changed the address. The address has changed when `hashchange` comes, so the change is put back at once
  // (the walk undone, or the page's address written over the entry with `replaceState`: no event, so no second round)
  // and made again when the owner says "leave".
  /** The index of the history entry on screen (the Navigation API's), or null where the browser has none. */
  const entryIndex = () => {
    /** @type {{ currentEntry?: { index?: number } } | undefined} */
    const navigation = /** @type {any} */ (window).navigation;
    const index = navigation?.currentEntry?.index;
    return typeof index === "number" ? index : null;
  };
  const placeNow = () => ({
    hash: location.hash,
    state: history.state,
    index: entryIndex(),
  });
  const leaving = createLeaveGuard({
    now: placeNow,
    restore: (place) => {
      history.replaceState(place.state, "", `${location.pathname}${location.search}${place.hash}`);
    },
    go: (delta) => {
      history.go(delta);
    },
    proceed: () => {
      void show();
    },
    // The link that was clicked led nowhere: it tells nothing of the page opened next.
    kept: () => {
      linkedTo = null;
    },
  });

  /** The page asked for by the address, in place of the one before, which goes at once: it opens at its top. */
  function show() {
    leavePage();
    // A call on its way to the chat's next run (`goOn`) ends when the owner leaves for another page instead.
    endCallOnTheWay();
    shell.main.replaceChildren();
    // A chat holds the phone's screen as one frame while it is open (`html.chat-shell`, item 352); it goes with its page.
    document.documentElement.classList.remove("chat-shell");
    window.scrollTo(0, 0);
    return openPage();
  }

  /** The chat goes on at another of its runs (`goOnAt`): the page that was here stands as it was scrolled until the next
   * one is drawn in its place (the run's page draws over what it finds, `views/run.js`), so a message sent does not
   * empty the chat, lift it to its top and drop it back to its foot. */
  function goOn() {
    leavePage();
    // The same chat at another of its runs is the same page (above), so a curtain still over it stays until that
    // page says it shows its chat, as it would have at the run it opened on (item 3452).
    return openPage(true);
  }

  function leavePage() {
    disposeView();
    disposeView = () => undefined;
    leaving.clear();
    clearStage();
    forgetImages();
    forgetSentPictures();
  }

  async function openPage(sameChat = false) {
    const path = currentPath();
    if (curtain !== null && sameChat) {
      curtainPath = path;
    } else if (curtain !== null && path !== curtainPath) {
      // A page after the opening one: the curtain was made for the opening page, and what it shows (that chat's
      // bar and composer) is not this page's, so it goes now rather than when its timer ends (item 3452).
      liftCurtain();
    }
    const moved = movedTo(path);
    if (moved !== undefined) {
      // The address it leads to is the curtain's page, not another one (item 3452).
      if (curtain !== null) {
        curtainPath = moved;
      }
      location.replace(`${location.pathname}${location.search}#${moved}${currentQuery()}`);
      return;
    }
    const found = findRoute(path);
    if (found === null) {
      location.replace(`${location.pathname}${location.search}#${DEFAULT_ROUTE}`);
      return;
    }
    if (found.route.tab === "runs") {
      writePref(LAST_CHAT_KEY, path);
    }
    const linked = linkedHere(path);
    current = { found, linked };
    leaving.shownAt(placeNow());
    shell.setRoute({
      tab: found.route.tab,
      runId: found.route.layout === "run" ? found.params[0] : null,
      layout: found.route.layout,
      back: backFrom(found, linked),
    });
    setPageTitle(t("main.titleDot", { title: found.route.title }));
    const ticket = ++asked;
    const ctx = {
      params: found.params,
      onRunThread: (runId, threadId) => {
        if (ticket === asked) {
          shell.setRunThread(runId, threadId);
        }
      },
      navigate: (target) => {
        location.hash = `#${target}`;
      },
      // The chat goes on at the address of another of its runs (a follow-up, the queue's next message, Continue, an
      // answer, a rewind; item 345): it is the same page, so it takes this page's place in the history and keeps how
      // the page was reached. A phone's Back still leads where it led (to Activity, for a run opened there), and the
      // browser's Back skips the run the chat went on from.
      goOnAt: (target) => {
        const wasLinked = current?.linked;
        history.replaceState(wasLinked ? { dotPath: target, dotLinked: true } : null, "", `${location.pathname}${location.search}#${target}`);
        // Once the caller's own work is done, as the event of a new address would come.
        setTimeout(goOn, 0);
      },
      setTitle: (text) => {
        setPageTitle(t("main.textDot", { text }));
      },
      // Ask `hook` before this page is left; false keeps the page and the address. Returns what takes the hook away.
      onBeforeLeave: (hook) => leaving.onBeforeLeave(hook),
    };
    try {
      const view = found.route.view ?? (await loadView(found.route.load, BROWSER));
      if (ticket !== asked) {
        return;
      }
      disposeView = view.mount(shell.main, ctx);
    } catch (error) {
      console.error("page failed to open", error);
      // The error of a page asked for earlier never covers the page asked for since, which holds the ticket now.
      if (ticket !== asked) {
        return;
      }
      const { text, details } = explain(error);
      shell.main.replaceChildren(
        el("div", { class: "card empty" }, icon("alert"), el("div", null, t("main.thisPageCouldNotOpen", { text })), detailsFold(details === "" ? error.message : details)),
      );
      liftCurtain();
    }
    liftWhenShown(found.route.layout, (event) => {
      // A late or abandoned read cannot change a sidebar that has already been drawn.
      if (ticket !== 1 || ticket !== asked || linked || directOpeningPath !== path || currentPath() !== path) return;
      if (event instanceof CustomEvent && event.detail?.runId === found.params[0] && event.detail?.topLevel === true) {
        shell.startWithSidebarClosed();
      }
    });
  }

  // A page that Dot's update left out of date loads again once it is out of sight, so that it is the new version when
  // the owner comes back to it (item 328).
  function reloadOutOfSight() {
    if (document.visibilityState === "hidden" && getSnapshot().outdated) {
      location.reload();
    }
  }

  const stopPainting = onChange((snapshot) => shell.paint(snapshot));
  shell.paint(getSnapshot());
  const stopAttention = watchAttention();
  const onHashChange = () => {
    void leaving.arrived();
  };
  window.addEventListener("hashchange", onHashChange);
  document.addEventListener("visibilitychange", reloadOutOfSight);
  // What repeats without end stands still while the page is away (item 662): the style sheets pause those animations
  // while it is marked so (`--endless`).
  const markAway = (away) => document.documentElement.toggleAttribute("data-away", away);
  markAway(isAway());
  onAway(markAway);
  // Opened at no page, or as a home-screen app added before item 286: the last chat screen, in the address too.
  if (location.hash === "" || location.hash === "#" || (standalone() && location.hash === OLD_START)) {
    const start = startPath();
    if (start !== DEFAULT_ROUTE) {
      // A chat that is gone by now opens New chat in its place (item 810, the run's page).
      openedAtLastChat(start);
    }
    history.replaceState(null, "", `${location.pathname}${location.search}#${start}`);
  }
  show();

  runLifecycle(controller.signal, () => handleAuthLost()).catch((error) => {
    console.error("the event stream ended", error);
    toast("error", t("main.dotStoppedSendingUpdatesReload"), null, error.message);
  });

  session = {
    stop() {
      controller.abort();
      stopPainting();
      stopAttention();
      window.removeEventListener("hashchange", onHashChange);
      leaving.stop();
      document.removeEventListener("visibilitychange", reloadOutOfSight);
      liftCurtain();
      disposeView();
      disposeView = () => undefined;
      clearStage();
      shell.dispose();
    },
  };
}

function handleAuthLost() {
  if (session === null) {
    return;
  }
  endSession();
  clearToken();
  noteRefused();
  renderSignIn(onThisMac() ? t("signin.keyLostMac") : t("signin.keyLost"), false, true);
}

async function connect() {
  renderWaiting();
  // The Mac's answer on writing down what is said is read in the background (item 626): a slow Mac takes a while to
  // answer, and nothing of the page's start needs it. A composer made before it listens the browser's way.
  loadMacVoice();
  try {
    // What the page needs to open is the daemon's status; the agents' looks, the owner's themes and Dot's name are read
    // beside it, and one that cannot be reached, with no copy to answer it, leaves the page with its defaults rather than
    // without its chats (a phone on a bad link opens on the copies it holds, item 1520). Anything else (a refused key, an
    // error of Dot's, a fault of the page) fails the opening as it always did.
    const [status, ...others] = await Promise.allSettled([refresh(), loadLooks(), loadOwnThemes(), loadAssistant()]);
    if (status.status === "rejected") {
      throw status.reason;
    }
    for (const other of others) {
      if (other.status === "rejected") {
        if (!unreachable(other.reason)) {
          throw other.reason;
        }
        console.warn("something the page opens with could not be reached; it goes on with its defaults", other.reason);
      }
    }
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      const before = untried === null ? null : keptBefore;
      untried = null;
      keptBefore = null;
      keepTrying(null);
      if (before !== null) {
        setToken(before, false);
        toast("error", t("main.theAccessKeyInThis"));
        await connect();
        return;
      }
      clearToken();
      noteRefused();
      renderSignIn(t("signin.keyRefused"), true, true);
      return;
    }
    // A status is the daemon's answer; without one (0, or no ApiError) nothing that is the daemon answered.
    if (error instanceof ApiError && error.status !== 0) {
      renderFailed(error);
      return;
    }
    renderUnreachable(explain(error).text);
    return;
  }
  if (untried !== null) {
    // Proven: the token of the address is this browser's from now on.
    setToken(untried);
    untried = null;
    keptBefore = null;
    keepTrying(null);
  }
  retryPause = RETRY_FIRST_MS;
  // Pages of another build than the daemon's (a copy the service worker kept, answered while the network woke) load
  // again before they show anything, so that they never meet an API they do not know (item 309).
  const snapshot = getSnapshot();
  if (snapshot.outdated && reloadForBuild(snapshot.status.pages)) {
    return;
  }
  void tellShellLanguage();
  beginSession();
  // A chat that was rewound and whose answer this page never saw gets its message back in a box (item 3073).
  attempt(recoverRewinds);
}

async function boot() {
  // The desktop shell's New chat (menu bar item, ⇧⌘Space) calls this after it moves to the home.
  window.focusComposer = requestCompose;
  const saved = loadToken();
  const offered = takeFragmentToken() ?? tokenTrying();
  if (offered !== null && offered !== saved) {
    untried = offered;
    keptBefore = saved;
    keepTrying(offered);
    setToken(offered, false);
  } else {
    keepTrying(null);
  }
  if (!hasToken()) {
    renderSignIn("");
    return;
  }
  await connect();
}

// The look goes on first, before any screen is drawn, so the page never shows in the wrong skin.
applyStoredTheme();
applyStoredScheme();
applyStoredDensity();
applyStoredWork();
applyStoredSettings();
applyStoredAppIcon();
followBarColour();
/** Register the service worker at an address that names the language and the app icon its pushes wear. */
function registerWorker() {
  navigator.serviceWorker
    .register(`sw.js?lang=${uiLanguage()}&icon=${currentAppIcon()}`)
    .catch((error) => console.warn("the service worker could not be registered", error));
}
// The service worker keeps the shell files for when the Mac is out of reach and shows the pushes of the daemon; a
// browser that has none (or an insecure address) simply has neither. Another app icon registers it again (item 2970).
if ("serviceWorker" in navigator) {
  registerWorker();
  onAppIconChange(registerWorker);
  // A tap on a notification brings this window to the front and tells it the route to open (sw.js, item 1070): the
  // chat that asks, or the page the notification is about. Only Dot's own worker, of this origin, says so.
  navigator.serviceWorker.addEventListener("message", (event) => {
    const data = event.data;
    if (event.origin === location.origin && data?.type === "dot:tell-dismissed" && typeof data.route === "string" && data.route.startsWith("#/")) {
      reportDismissed(data.route, "push");
      return;
    }
    if (event.origin !== location.origin || data?.type !== "dot:open-route" || typeof data.route !== "string" || !data.route.startsWith("#/")) {
      return;
    }
    if (location.hash !== data.route) {
      goTo(data.route);
    }
    // The worker waits for this word; a window that does not give it is sent to the route instead.
    event.ports[0]?.postMessage("opened");
  });
  // The messages a worker sent before this listener was there are given to it now, not held until the page loads.
  navigator.serviceWorker.startMessages();
}
onAuthLost(handleAuthLost);
// A copy out of the conversation goes on the clipboard as the markdown it was written in (item 206).
wireConversationCopy(document);
// A message held on a touch screen opens its sheet (item 1064).
listenForHolds(document);
// A conversation dragged to the left on a touch screen shows when each message was written (item 2450).
listenForTimeDrags(document);
// A file asked for on a page without the panel beside the conversation shows in a dialog (item 269); a conversation's
// page shows it in its panel and keeps the request to itself.
document.addEventListener(OPEN_FILE_EVENT, (event) => {
  if (event instanceof CustomEvent) {
    const { detail, target } = event;
    const openedAt = location.href;
    attempt(async () => {
      const { fileDialog } = await import("./filepanel.js");
      if (location.href === openedAt) fileDialog(detail, target);
    });
  }
});

window.addEventListener("unhandledrejection", (event) => {
  const reason = event.reason;
  if (reason instanceof ApiError && reason.status === 401) {
    return;
  }
  console.error("unhandled rejection", reason);
  toastError(reason);
});

attempt(boot);
