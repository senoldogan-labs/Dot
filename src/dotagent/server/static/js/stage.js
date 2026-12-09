// The top bar's middle and its page tools (item 78). The bar belongs to the shell; a page names itself in the bar's
// middle (its title, or on a chat's page its agent and the chat's title as a breadcrumb, item 1329) and may put its
// own tools before the daemon's pills. The router clears both before a page mounts, so a page that sets nothing leaves the bar bare.
import { badge } from "./badge.js";
import { el } from "./dom.js";

const title = el("div", { class: "stage-title" });
const tools = el("div", { class: "stage-tools" });

/** The bar's middle, for the shell to place once. */
export function stageTitleSlot() {
  return title;
}

/** The bar's page tools, for the shell to place once, before its own pills. */
export function stageToolsSlot() {
  return tools;
}

/** The nodes that are there: a page passes null for a chip it has no reason to show. */
function present(nodes) {
  return nodes.filter((node) => node !== null && node !== undefined);
}

/** Whether a node is the face of an agent or of a team, which a page puts before its name. */
function isFace(node) {
  return node instanceof Element && (node.classList.contains("avatar") || node.classList.contains("team-duo"));
}

// What copies the state of the face a page keeps updating (working, waiting, done, failed) to the badge that stands for it.
let faceWatch = null;

/** The badge the bar shows for the agent `name` whose face a page keeps: the face stays inside it, out of sight, and its state
 * (`data-state`) is the badge's, so that a run that waits or failed is told by the badge's tint (shell.css) and no mascot
 * stands in the bar. */
function badgeOf(face, name) {
  const mark = badge(name);
  mark.classList.add("stage-badge");
  mark.append(face);
  // The badge wears the face's living too (`data-living`, shell.css), rather than shell.css asking with a `:has()` and a
  // `::before` after it, which cost every change of the page a style pass (item 2202).
  const copy = () => {
    mark.dataset.state = face.dataset.state ?? "";
    mark.toggleAttribute("data-living", face.hasAttribute("data-living"));
  };
  copy();
  faceWatch?.disconnect();
  faceWatch = new MutationObserver(copy);
  faceWatch.observe(face, { attributes: true, attributeFilter: ["data-state", "data-living"] });
  return mark;
}

/** Name the page in the bar: the nodes replace what was there. The face a page puts before an agent's name is that agent's
 * badge in the bar (item 1329): the bar is as plain as a breadcrumb, whoever's page it is. */
export function setStageTitle(...nodes) {
  const shown = present(nodes);
  const named = shown.find((node) => node instanceof Element && node.classList.contains("stage-name"));
  faceWatch?.disconnect();
  faceWatch = null;
  title.replaceChildren(...shown.map((node) => (isFace(node) && named !== undefined ? badgeOf(node, named.textContent ?? "") : node)));
}

/** Put a page's tools in the bar: the nodes replace what was there. */
export function setStageTools(...nodes) {
  tools.replaceChildren(...present(nodes));
}

/** Mark the bar of a chat, an agent's page and a new chat (items 1119 and 1123), whose bars were panes of glass over the page
 * on a phone; since item 1329 every page's bar is the same plain one, and the mark only says which pages these are. The
 * router takes it away with the rest. */
export function setStageGlass() {
  title.closest(".stagebar")?.setAttribute("data-glass", "");
}

/**
 * Fit the centred contact between the actual left/right controls. Stay at the bar's midpoint whenever the
 * avatar fits there; only move far enough to keep it clear on a crowded phone. No work updates need a measurement.
 * @param {Element} bar
 */
export function fitCentredStage(bar) {
  const row = bar.querySelector(".stagebar-row");
  const middle = bar.querySelector(".stage-title");
  const ring = middle?.querySelector(".mascot-ring");
  if (!(row instanceof HTMLElement) || !(middle instanceof HTMLElement) || ring === null || ring === undefined) {
    return () => undefined;
  }
  const contact = middle;
  const children = [...row.children];
  const split = children.indexOf(middle);
  const left = children.slice(0, split);
  const right = children.slice(split + 1);
  let keptCentre = null;
  let keptRoom = null;
  function fit() {
    const { left: origin, width } = row.getBoundingClientRect();
    if (width === 0) {
      return;
    }
    const gap = Number.parseFloat(getComputedStyle(row).columnGap) || 0;
    const start = Math.max(origin, ...left.filter((node) => node.getClientRects().length > 0).map((node) => node.getBoundingClientRect().right)) - origin + gap;
    const end = Math.min(origin + width, ...right.filter((node) => node.getClientRects().length > 0).map((node) => node.getBoundingClientRect().left)) - origin - gap;
    const half = Math.min(ring.getBoundingClientRect().width, Math.max(0, end - start)) / 2;
    const centre = Math.max(start + half, Math.min(width / 2, end - half));
    const room = 2 * Math.max(0, Math.min(centre - start, end - centre));
    if (centre !== keptCentre) {
      keptCentre = centre;
      contact.style.setProperty("--stage-contact-centre", `${centre}px`);
    }
    if (room !== keptRoom) {
      keptRoom = room;
      contact.style.setProperty("--stage-contact-room", `${room}px`);
    }
  }
  const resize = new ResizeObserver(fit);
  for (const element of [row, ...left, ...right]) {
    resize.observe(element);
  }
  fit();
  return () => {
    resize.disconnect();
    contact.style.removeProperty("--stage-contact-centre");
    contact.style.removeProperty("--stage-contact-room");
  };
}

/** @type {() => void} */
let stopCentred = () => undefined;

/** Centre the bar's middle on the bar for Dot's contact avatar (item 3009); the router takes the mark away. */
export function setStageCentred() {
  const bar = title.closest(".stagebar");
  if (bar !== null) {
    stopCentred();
    bar.setAttribute("data-centred", "");
    stopCentred = fitCentredStage(bar);
  }
}

/** Empty the bar's middle and tools (the router, before a page mounts). */
export function clearStage() {
  stopCentred();
  stopCentred = () => undefined;
  faceWatch?.disconnect();
  faceWatch = null;
  title.replaceChildren();
  tools.replaceChildren();
  title.closest(".stagebar")?.removeAttribute("data-glass");
  title.closest(".stagebar")?.removeAttribute("data-centred");
}
