// Unscheduled (item 2850), under the standing orders of Settings › Scheduled tasks: what Dot keeps for you that no time or
// event starts, its own list, each thing with a badge that says who wrote it, you or Dot. It is read from
// `GET /api/standing-orders/unscheduled` and changes nothing: no trigger can be added here (Dot's list is changed on its
// card below).

import { api } from "./api.js";
import { clip, el } from "./dom.js";
import { t, tCount } from "./i18n.js";
import { errorPanel, loadingPanel, setCard, setRow, setSection } from "./panels.js";
import { attempt } from "./ui.js";

const WHY_CHARS = 200;
const STATUS = {
  doing: () => t("initiativecard.doingNow"),
  open: () => t("initiativecard.toDo"),
};

function itemRow(item) {
  return setRow({
    title: el(
      "span",
      { class: "sched-title" },
      el("span", { class: "row-title" }, item.title),
      el("span", { class: "badge b-muted" }, t("unscheduled.kindTodo")),
      el("span", { class: "badge b-info", title: item.written_by === "owner" ? t("unscheduled.ownerTitle") : t("unscheduled.dotTitle") }, item.written_by === "owner" ? t("unscheduled.writtenOwner") : t("unscheduled.writtenDot")),
    ),
    lead: el("div", { class: "row-meta" }, el("span", null, STATUS[item.status]?.() ?? item.status), item.why === "" ? null : el("span", null, clip(item.why, WHY_CHARS))),
  });
}

/** The section, for the page that holds the standing orders. Returns the element, `reload()` and `dispose()`. */
export function mountUnscheduled() {
  let disposed = false;
  let ticket = 0;
  let items = null;
  const holder = el("div", { class: "set-sections", dataset: { unscheduled: "" } }, loadingPanel());

  function paint() {
    holder.replaceChildren(
      setSection({
        title: t("unscheduled.title"),
        lead: items.length === 0 ? t("unscheduled.empty") : `${tCount(items.length, "unscheduled.countItem", "unscheduled.countItems")} · ${t("unscheduled.lead")}`,
        body: items.length === 0 ? [] : setCard(...items.map(itemRow)),
      }),
    );
  }

  async function reload() {
    const mine = ++ticket;
    try {
      const fresh = await api.get("/standing-orders/unscheduled");
      if (disposed || mine !== ticket) {
        return;
      }
      items = fresh;
      paint();
    } catch (error) {
      if (disposed || mine !== ticket) {
        return;
      }
      if (items === null) {
        holder.replaceChildren(errorPanel(error, () => attempt(reload)));
      } else {
        console.warn("the unscheduled list could not be read again", error);
      }
    }
  }

  return {
    element: holder,
    reload,
    dispose() {
      disposed = true;
    },
  };
}
