// Standing orders (item 2846, finding F4 of issue 1959): the top of Settings › Scheduled tasks. Everything Dot was told to
// do later or when something happens, as one list: a schedule, a loop, the morning brief and the evening check-in and a
// watcher, each with what sets it off, what it does and as which bot, when it last fired and fires next, and whether it
// is on, paused or failing. It is read from `GET /api/standing-orders` and changes only through the routes the kinds
// already have: the switch on a row is the schedule's own enable and disable and a watcher's change; Edit opens the
// place where that kind is edited.

import { api } from "./api.js";
import { ago, clip, el, joined } from "./dom.js";
import { t, tCount } from "./i18n.js";
import { errorPanel, loadingPanel, setCard, setRow, setSection } from "./panels.js";
import { loopRhythm, nextFiring, onceAt } from "./rhythm.js";
import { attempt } from "./ui.js";
import { bodyOf } from "./watcherspanel.js";

const NOTE_CHARS = 120;

const KINDS = {
  brief: () => t("standingorders.kindBrief"),
  checkin: () => t("standingorders.kindCheckin"),
  schedule: () => t("standingorders.kindSchedule"),
  loop: () => t("standingorders.kindLoop"),
  watcher: () => t("standingorders.kindWatcher"),
};
const TRIGGERS = {
  time: () => t("standingorders.triggerTime"),
  mail: () => t("standingorders.triggerMail"),
  calendar: () => t("standingorders.triggerCalendar"),
  github: () => t("standingorders.triggerGithub"),
  check: () => t("standingorders.triggerCheck"),
  web_change: () => t("standingorders.triggerWebChange"),
};

/** Where a kind is edited: the page of a schedule, else a card of the page that holds this list (`onShow`). */
function editor(order, onShow) {
  if (order.kind === "schedule" || order.kind === "loop") {
    return el("a", { class: "btn ghost sm", href: `#/settings/schedules/${order.id}`, "aria-label": t("standingorders.editName", { name: order.name }) }, t("standingorders.edit"));
  }
  return el("button", { class: "btn ghost sm", type: "button", "aria-label": t("standingorders.editName", { name: order.name }), onclick: () => onShow(order) }, t("standingorders.edit"));
}

/** How often or when it fires, in words: a schedule's rhythm or a watcher's minutes. */
function whenWords(order) {
  if (order.cron !== null) {
    const said = loopRhythm(order.cron);
    return said === null ? t("views.schedules.onARepeatingSchedule") : `${said.charAt(0).toUpperCase()}${said.slice(1)}`;
  }
  if (order.run_at !== null) {
    return onceAt(order.run_at, Date.now() / 1000);
  }
  if (order.minutes !== null) {
    const part = tCount(order.minutes, "watcherspanel.countMinute", "watcherspanel.countMinutes");
    const said = order.trigger === "calendar" ? t("watcherspanel.partBeforeAnEvent", { part }) : t("watcherspanel.everyPart", { part });
    return `${said.charAt(0).toUpperCase()}${said.slice(1)}`;
  }
  return "";
}

/** What it does, and as which bot a task runs. */
function actionWords(order) {
  if (order.action === "tell") {
    return t("watcherspanel.tellsYou");
  }
  return order.bot === null ? t("watcherspanel.startsATask") : t("standingorders.startsATaskAs", { bot: order.bot });
}

/** One row: its switch and Edit on the right, its name and what sets it off, and under them what it does and when. */
function orderRow(order, handlers) {
  const now = Date.now() / 1000;
  const on = order.state !== "paused";
  const toggle = el("button", {
    class: "switch",
    type: "button",
    role: "switch",
    "aria-checked": String(on),
    "aria-label": t(on ? "standingorders.pauseName" : "standingorders.resumeName", { name: order.name }),
    onclick: () => handlers.onToggle(order, !on),
  });
  const state =
    order.state === "on"
      ? null
      : el("span", { class: `badge ${order.state === "failing" ? "b-bad" : "b-muted"}`, title: order.note }, order.state === "failing" ? t("standingorders.failing") : t("standingorders.paused"));
  return setRow({
    title: el(
      "span",
      { class: "sched-title" },
      el("span", { class: "row-title" }, order.name),
      el("span", { class: "badge b-muted" }, KINDS[order.kind]()),
      el("span", { class: "badge b-info" }, TRIGGERS[order.trigger]()),
    ),
    lead: el(
      "div",
      { class: "row-meta when-line" },
      ...joined([
        el("span", order.cron === null ? null : { title: order.cron, "data-expert": "" }, whenWords(order)),
        el("span", null, actionWords(order)),
        el("span", { class: "nowrap" }, order.last_at === null ? t("standingorders.neverFired") : t("standingorders.firedAgo", { ago: ago(order.last_at) })),
        order.next_at === null ? null : el("span", { class: "nowrap" }, t("standingorders.nextWhen", { when: nextFiring(order.next_at, now) })),
        state,
        order.state === "on" || order.note === "" ? null : el("span", { class: "faint" }, clip(order.note, NOTE_CHARS)),
      ]),
    ),
    control: el("div", { class: "row" }, editor(order, handlers.onShow), toggle),
  });
}

/**
 * The list as a section for the top of the page. `onShow(order)` brings up the card that edits a brief, a check-in or a
 * watcher, which this page holds. Returns the element, `reload()` (the page's own reads call it) and `dispose()`.
 */
export function mountStandingOrders({ onShow }) {
  let disposed = false;
  let ticket = 0;
  let orders = null;
  const holder = el("div", { class: "set-sections", dataset: { standingOrders: "" } }, loadingPanel());

  function paint() {
    if (orders === null) {
      return;
    }
    const handlers = { onToggle: (order, enabled) => attempt(() => switchOrder(order, enabled)), onShow };
    holder.replaceChildren(
      setSection({
        title: t("standingorders.title"),
        lead: orders.length === 0 ? t("standingorders.empty") : `${tCount(orders.length, "standingorders.countOrder", "standingorders.countOrders")} · ${t("standingorders.lead")}`,
        body: orders.length === 0 ? [] : setCard(...orders.map((order) => orderRow(order, handlers))),
      }),
    );
  }

  async function reload() {
    const mine = ++ticket;
    try {
      const fresh = await api.get("/standing-orders");
      if (disposed || mine !== ticket) {
        return;
      }
      orders = fresh;
      paint();
    } catch (error) {
      if (disposed || mine !== ticket) {
        return;
      }
      if (orders === null) {
        holder.replaceChildren(errorPanel(error, () => attempt(reload)));
      } else {
        console.warn("the standing orders could not be read again", error);
      }
    }
  }

  /** The pause switch: the route its kind already has, then the list is read again. */
  async function switchOrder(order, enabled) {
    if (order.kind === "watcher") {
      const view = (await api.get("/watchers")).find((watcher) => watcher.id === order.id);
      if (view !== undefined) {
        await api.patch(`/watchers/${order.id}`, bodyOf(view, { enabled }));
      }
    } else {
      await api.post(`/schedules/${order.id}/${enabled ? "enable" : "disable"}`, null);
    }
    await reload();
  }

  return {
    element: holder,
    reload,
    dispose() {
      disposed = true;
    },
  };
}
