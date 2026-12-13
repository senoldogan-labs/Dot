// The frame around every page: the sidebar on the left (a drawer on narrow windows) and, above the page, what needs the
// owner: the approvals that wait, the connection while it is not live, the banner of an engaged emergency stop and the
// one of a page that Dot's update left out of date.

import { el, setText } from "./dom.js";
import { releaseFailsafe } from "./failsafe.js";
import { t } from "./i18n.js";
import { icon } from "./icons.js";
import { UNREAD_CHATS_KEY, writePref } from "./prefs.js";
import { followSeen, PHONE, setSidebarOpen, sidebarPreference, trackScrolled, trackStagebar } from "./layout.js";
import { installShortcuts, requestCompose } from "./shortcuts.js";
import { createConnectionLine } from "./connectionline.js";
import { buildSidebar } from "./sidebar.js";
import { installSidebarResize } from "./sidebarresize.js";
import { stageTitleSlot, stageToolsSlot } from "./stage.js";
import { SCHEMES, chooseScheme, nextScheme } from "./theme.js";
import { attempt, toast } from "./ui.js";

const NARROW = "(max-width: 859.98px)";
function buildIndicators() {
  const waitingCount = el("span");
  const waiting = el(
    "a",
    { class: "pill warn", href: "#/runs", hidden: true, title: t("shell.waitingHint") },
    icon("bell"),
    waitingCount,
    el("span", { class: "label" }, t("shell.waiting")),
  );
  const banner = el(
    "div",
    { class: "banner", hidden: true, role: "alert" },
    icon("alert"),
    el("span", { class: "grow" }, t("shell.emergencyStopIsEngagedDesktop")),
    el("button", { class: "btn sm", type: "button", onclick: () => attempt(releaseFailsafe) }, t("shell.release")),
  );
  const updated = el(
    "div",
    { class: "banner update", hidden: true, role: "status" },
    icon("refresh"),
    el("span", { class: "grow" }, t("shell.dotWasUpdatedSinceThis")),
    el("button", { class: "btn sm", type: "button", onclick: () => location.reload() }, t("shell.loadAgain")),
  );
  return {
    pills: [waiting],
    banners: [banner, updated],
    paint(snapshot) {
      setText(waitingCount, String(snapshot.approvals.length));
      waiting.hidden = snapshot.approvals.length === 0;
      // The bell leads to what waits, not to the list of chats: the chat of the approval that has waited longest, where
      // its card stands. With nothing waiting, the home is where the rest of the day is.
      const first = snapshot.approvals.reduce(
        (oldest, approval) => (oldest === null || approval.created_at < oldest.created_at ? approval : oldest),
        null,
      );
      waiting.href = first === null ? "#/runs" : `#/runs/${encodeURIComponent(first.run_id)}`;
      banner.hidden = snapshot.status === null || !snapshot.status.failsafe_engaged;
      updated.hidden = !snapshot.outdated;
    },
  };
}

/**
 * A page that knows its own way back on a phone says so in this event, with `{ to }`: an address, or null for the
 * sidebar in place. A run's page does (item 401): the list of chats stands a tap away instead of a page of its own, and
 * a delegated run leads back to the run above it.
 */
export const RUN_BACK_EVENT = "dot:run-back";

/**
 * Build the frame. `homeRoute` is where "New chat" leads. Returns the element, the `main` element the pages draw into,
 * `setRoute({ tab, runId, layout, back })`, `setBack(back)`, `paint(snapshot)` and `dispose()`.
 */
// A swipe from the screen's left edge (item 1079), as an iPhone app goes back: it starts within EDGE_PX of the edge,
// goes right past EDGE_SWIPE_PX and mostly sideways.
const EDGE_PX = 24;
const EDGE_SWIPE_PX = 64;

/** Run `onSwipe()` when a finger swipes `element` from the screen's left edge to the right, on a phone. */
function backsOnEdgeSwipe(element, onSwipe) {
  let start = null;
  element.addEventListener(
    "touchstart",
    (event) => {
      const touch = event.touches.length === 1 ? event.touches[0] : null;
      start = touch === null || !PHONE.matches || touch.clientX > EDGE_PX ? null : { x: touch.clientX, y: touch.clientY };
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
        if (dx > EDGE_SWIPE_PX && Math.abs(dy) < dx / 2) {
          onSwipe();
        }
      }
      start = null;
    },
    { passive: true },
  );
}

export function buildShell({ homeRoute }) {
  const homeHref = `#${homeRoute}`;
  const narrowQuery = window.matchMedia(NARROW);
  let narrow = narrowQuery.matches;
  let docked = sidebarPreference() ?? true;
  let drawer = false;
  let openingFrame = 0;

  const sidebar = buildSidebar({
    homeHref,
    onCollapse: closeToOpener,
    onNavigate: closeAfterNavigation,
  });
  const indicators = buildIndicators();
  // Where the page's Back leads on a phone (item 338): `{ to: "history" }`, `{ to: "#/…" }`, or null on a page whose
  // way back is the list of chats. A page may know better than its route and says so once it is drawn (pageBack; item
  // 401): undefined leaves the route's answer, null is the sidebar in place, and `{ to }` another page.
  let back = null;
  let pageBack;
  const menu = el("button", {
    class: "icon-btn side-opener",
    type: "button",
    "aria-controls": "sidebar",
    "aria-expanded": "false",
    onclick: () => {
      if (backs()) {
        goBack();
        return;
      }
      setOpen(true);
      sidebar.focusClose();
    },
  });
  function backs() {
    return PHONE.matches && wayBack() !== null;
  }
  // What the button leads to: what the page itself said, else what its route says.
  function wayBack() {
    return pageBack === undefined ? back : pageBack;
  }
  // The page above takes this page's place in the history, so that the browser's own Back after it does not come back
  // here.
  function goBack() {
    const way = wayBack();
    if (way === null) {
      return;
    }
    if (way.to === "history") {
      history.back();
    } else {
      location.replace(way.to);
    }
  }
  // On a phone the button at the top left is the one way back, a chevron (item 295): to the
  // page before, or to the page's parent (item 338), and on a page opened from the sidebar to the list of chats. The
  // pages' own links back are for a wider window.
  function paintOpener() {
    menu.replaceChildren(icon(PHONE.matches ? "chevronLeft" : "panelLeft"));
    const label = backs() ? t("shell.back") : t("shell.showSidebar");
    menu.title = label;
    menu.setAttribute("aria-label", label);
    // As Back the button opens no panel: it names none and has no open state.
    if (backs()) {
      menu.removeAttribute("aria-controls");
      menu.removeAttribute("aria-expanded");
    } else {
      menu.setAttribute("aria-controls", "sidebar");
      menu.setAttribute("aria-expanded", String(isOpen()));
    }
  }
  paintOpener();
  // The number of unread chats beside the way back (item 2731): a tap opens the list of chats narrowed to the unread ones,
  // never just the way back. It stands in the bar's row next to the opener, and with it only while the list is closed.
  let unreadChats = 0;
  const unread = el("button", {
    class: "side-opener-count",
    type: "button",
    hidden: true,
    onclick: () => {
      // One unread chat opens in place (item 2756); several open the list narrowed to them.
      if (sidebar.showUnread()) {
        setOpen(true);
        sidebar.focusClose();
      }
    },
  });
  function paintUnreadCount() {
    unread.hidden = unreadChats === 0 || isOpen();
    setText(unread, String(unreadChats));
    const label = t("shell.unreadChats", { count: unreadChats });
    unread.title = label;
    unread.setAttribute("aria-label", label);
  }
  const stopUnread = sidebar.onUnreadCount((count) => {
    unreadChats = count;
    writePref(UNREAD_CHATS_KEY, String(count));
    paintUnreadCount();
  });
  // While the sidebar is closed the bar holds its opener (item 273), and beside it the count of unread chats.
  const opener = el("div", { class: "stagebar-left" }, menu);
  const main = el("main", { class: "page", tabindex: "-1" });
  // The thin line under the bar that says how the link stands (item 1524): offline, reconnecting, a key refused.
  const link = createConnectionLine();
  const stagebar = el(
    "header",
    { class: "stagebar" },
    // The bar drags the desktop shell's window (item 88); a browser ignores the attribute.
    el("div", { class: "stagebar-row", "data-tauri-drag-region": "" }, opener, unread, stageTitleSlot(), stageToolsSlot(), el("div", { class: "stagebar-right" }, indicators.pills)),
    link.element,
    ...indicators.banners,
  );
  const stage = el("div", { class: "stage" }, stagebar, main);
  trackStagebar(stagebar);
  const stopScrollLine = trackScrolled(stagebar);
  backsOnEdgeSwipe(stage, () => {
    if (!isOpen()) {
      menu.click();
    }
  });
  const stopFollowing = followSeen();
  const scrim = el("div", { class: "scrim", onclick: closeToOpener });
  const frame = el("div", { class: "shell" }, sidebar.element, scrim, stage);
  const resize = installSidebarResize(frame, sidebar.element);

  function isOpen() {
    return narrow ? drawer : docked;
  }

  function apply() {
    const open = isOpen();
    frame.dataset.nav = narrow ? "drawer" : "docked";
    frame.dataset.sidebar = open ? "open" : "closed";
    sidebar.element.inert = !open;
    if (narrow || !open) resize.cancelDrag();
    stage.inert = narrow && open;
    opener.hidden = open;
    paintUnreadCount();
    paintOpener();
  }

  function finishSidebarOpening() {
    cancelAnimationFrame(openingFrame);
    delete frame.dataset.sidebarAtOpening;
  }

  function setOpen(next) {
    finishSidebarOpening();
    if (narrow) {
      drawer = next;
    } else {
      docked = next;
      setSidebarOpen(next);
    }
    apply();
  }

  function closeToOpener() {
    setOpen(false);
    menu.focus();
  }

  function closeAfterNavigation() {
    if (narrow && drawer) {
      setOpen(false);
      main.focus({ preventScroll: true });
    }
  }

  function focusSearch() {
    if (!isOpen()) {
      setOpen(true);
    }
    sidebar.focusSearch();
  }

  function newRun() {
    location.hash = homeHref;
    closeAfterNavigation();
    requestCompose();
  }

  function openAppearance() {
    location.hash = "#/settings/appearance";
    closeAfterNavigation();
  }

  function cycleScheme() {
    const id = nextScheme();
    chooseScheme(id);
    toast("ok", t("shell.colourSchemeLabel", { label: SCHEMES.find((scheme) => scheme.id === id).label }));
  }

  // A page that knows where its way back leads says it once it is drawn (a run's page, item 401).
  function onPageBack(event) {
    const to = event.detail !== null && typeof event.detail === "object" ? event.detail.to : undefined;
    pageBack = to === undefined || to === null ? null : { to };
    paintOpener();
  }

  function onViewportChange(event) {
    narrow = event.matches;
    drawer = false;
    apply();
  }

  // The sidebar answers Escape first when it has a selection to drop; the drawer closes on the next press. A dialog open
  // over it takes the key (item 1086: a menu's sheet stayed while the drawer under it closed).
  function onEscape(event) {
    if (event.key === "Escape" && !event.defaultPrevented && narrow && drawer && document.querySelector("dialog[open]") === null) {
      event.preventDefault();
      closeToOpener();
    }
  }

  narrowQuery.addEventListener("change", onViewportChange);
  PHONE.addEventListener("change", paintOpener);
  window.addEventListener("keydown", onEscape);
  window.addEventListener(RUN_BACK_EVENT, onPageBack);
  const removeShortcuts = installShortcuts({ search: focusSearch, newRun, appearance: openAppearance, nextScheme: cycleScheme });
  apply();

  return {
    element: frame,
    main,
    // Apply the chat default while the opening curtain still covers the page, without storing it as a choice.
    startWithSidebarClosed() {
      if (!narrow && sidebarPreference() === null) {
        frame.dataset.sidebarAtOpening = "";
        docked = false;
        apply();
        // Let the closed width paint once before later changes can animate.
        openingFrame = requestAnimationFrame(() => {
          openingFrame = requestAnimationFrame(finishSidebarOpening);
        });
      }
    },
    setRunThread: sidebar.setRunThread,
    setRoute(route) {
      sidebar.setRoute(route);
      main.dataset.layout = route.layout;
      // The kind of page is on the frame too, so that the chat look (themes.css) is drawn over the stage and its bar.
      frame.dataset.layout = route.layout;
      back = route.back;
      // A page that is drawn now says its own way back; until then the route's answer stands.
      pageBack = undefined;
      paintOpener();
      if (narrow && drawer) {
        setOpen(false);
      }
    },
    /** Where the page's Back leads now (a phone turned): as `setRoute`'s `back`. */
    setBack(next) {
      back = next;
      paintOpener();
    },
    paint: indicators.paint,
    dispose() {
      finishSidebarOpening();
      narrowQuery.removeEventListener("change", onViewportChange);
      PHONE.removeEventListener("change", paintOpener);
      window.removeEventListener("keydown", onEscape);
      window.removeEventListener(RUN_BACK_EVENT, onPageBack);
      removeShortcuts();
      stopFollowing();
      stopScrollLine();
      link.dispose();
      resize.dispose();
      stopUnread();
      sidebar.dispose();
    },
  };
}
