// The work orders of the Agents page (item 907): what Dot handed to the agents and where each piece stands. Read
// only but for an order that waits for the owner, which the owner answers or drops here (item 3047): the lead (Dot)
// hands work out and judges it, in its chats. An order is a line with its state, its agent and the task of its
// newest try.

import { api } from "./api.js";
import { ago, clip, el, } from "./dom.js";
import { errorPanel, loadingPanel } from "./panels.js";
import { attempt } from "./ui.js";
import { attemptWords, dueWords, stateOf } from "./workwords.js";
import { t } from "./i18n.js";

const TITLE_CHARS = 140;
const NOTE_CHARS = 200;
// Words said of what a run wrote after it read a page or a mail: not the owner's words, whatever they look like.
const OUTSIDE = t("workorders.writtenAfterDotReadContent");

/**
 * @typedef {import("./workwords.js").WorkOrder} WorkOrder
 * @typedef {{ order: WorkOrder, agent_name: string }} OrderView
 */

/**
 * The owner's answer to an order that waits for them (item 3047): words that send it back to the lead's review, or
 * Drop, which cancels it.
 * @param {WorkOrder} order
 * @param {() => Promise<void>} reload
 */
function answerControls(order, reload) {
  const input = el("input", {
    class: "input work-answer",
    type: "text",
    maxlength: "2000",
    placeholder: t("workorders.yourAnswer"),
    "aria-label": t("workorders.yourAnswer"),
  });
  const answer = el("button", { class: "btn sm primary", type: "button" }, t("workorders.answer"));
  const drop = el("button", { class: "btn sm ghost", type: "button" }, t("workorders.drop"));
  async function send(dropIt) {
    answer.disabled = true;
    drop.disabled = true;
    try {
      await api.post(`/work-orders/${encodeURIComponent(order.id)}/answer`, { answer: input.value, drop: dropIt });
      await reload();
    } catch (error) {
      answer.disabled = false;
      drop.disabled = false;
      throw error;
    }
  }
  answer.addEventListener("click", () => attempt(() => send(false)));
  drop.addEventListener("click", () => attempt(() => send(true)));
  return el("div", { class: "row work-answer-row" }, input, answer, drop);
}

/**
 * @param {OrderView} view
 * @param {() => Promise<void>} reload
 */
function orderRow(view, reload) {
  const { order } = view;
  const state = stateOf(order.status);
  const due = dueWords(order, Date.now() / 1000);
  const last = order.run_ids.at(-1);
  return el(
    "div",
    { class: "list-row work-row", dataset: { order: order.id, status: order.status } },
    el(
      "div",
      { class: "row-main" },
      el("div", { class: "row work-heads" }, el("span", { class: `badge ${state.tone}` }, state.label), el("span", { class: "row-title" }, clip(order.title, TITLE_CHARS))),
      el(
        "div",
        { class: "row-meta" },
        view.agent_name === "" ? el("span", null, t("workorders.anAgentThatIsGone")) : el("a", { href: `#/agents/${order.agent_id}` }, view.agent_name),
        attemptWords(order.attempts) === "" ? null : el("span", null, attemptWords(order.attempts)),
        el("span", null, t("workorders.handedOutAgo", { ago: ago(order.created_at) })),
        due === "" ? null : el("span", null, due),
        last === undefined ? null : el("a", { href: `#/runs/${last}` }, t("workorders.itsTask")),
      ),
      order.note === "" ? null : el("div", { class: "row-text muted" }, clip(order.note, NOTE_CHARS)),
      order.status === "escalated" ? answerControls(order, reload) : null,
      order.tainted ? el("div", { class: "row-meta" }, el("span", null, OUTSIDE)) : null,
    ),
  );
}

/**
 * The part of the Agents page for the work orders. Returns its `element` and `reload()`, which the page calls when a task
 * starts or ends and when the connection comes back.
 */
export function workOrdersPart() {
  const holder = el("div", null, loadingPanel());
  const count = el("span", { class: "agents-count" });
  let ticket = 0;
  let gone = false;

  async function reload() {
    const mine = ++ticket;
    try {
      const orders = await api.get("/work-orders");
      if (gone || mine !== ticket) {
        return;
      }
      const open = orders.filter((view) => view.order.status !== "accepted" && view.order.status !== "cancelled");
      count.textContent = open.length === 0 ? "" : String(open.length);
      if (orders.length === 0) {
        holder.replaceChildren(
          el("div", { class: "card empty-teams" }, el("p", { class: "muted" }, t("workorders.nothingHandedOutYetWhen"))),
        );
        return;
      }
      holder.replaceChildren(
        el(
          "div",
          { class: "card work-card" },
          el("h3", { class: "work-sub" }, t("workorders.orders")),
          ...orders.map((view) => orderRow(view, reload)),
        ),
      );
    } catch (error) {
      if (!gone && mine === ticket) {
        holder.replaceChildren(errorPanel(error, () => attempt(reload)));
      }
    }
  }

  const element = el(
    "section",
    { class: "agents-part work-part", "aria-label": t("workorders.workOrders") },
    el("div", { class: "agents-part-head" }, el("h2", { class: "section-label" }, t("workorders.workOrders"), count)),
    holder,
  );
  return {
    element,
    reload,
    dispose() {
      gone = true;
    },
  };
}
