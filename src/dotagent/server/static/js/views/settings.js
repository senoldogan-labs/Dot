// The settings. In a Mac's window the sidebar is their nav (settingsnav.js, item 562: a search and the groups of rows, items
// 999 and 1336) and the page is the open page alone: its place in the bar as a breadcrumb ("Settings / General"), a line
// that says what it is for and what it holds, then its sections, each a name over a card of rows; on a phone, one sheet of
// the same rows, a row a page that opens on its own (items 330 and 995). Each page is drawn by the module that owns it,
// loaded when the page is asked for (item 2974).

import { api, query } from "../api.js";
import { el } from "../dom.js";
import { icon } from "../icons.js";
import { PHONE } from "../layout.js";
import { errorPanel, hostPageHeads, loadingPanel, settingsHead } from "../panels.js";
import { developerMode } from "../developer.js";
import { ACCESS_ROWS, DEFAULT_TAB, listedAs, listsTab, matchesSearch, memoryValueNodes, SETTINGS_GROUPS, settingsHref, tabOf } from "../settingstabs.js";
import { setStageTitle } from "../stage.js";
import { findTheme, onSchemeChange, onThemeChange, shownScheme, themePicks } from "../theme.js";
import { attempt } from "../ui.js";
import { buildFirstSteps } from "../firststeps.js";
import { t } from "../i18n.js";

// Each page's module is loaded when the page is asked for (item 2974): a page draws only its own, not the modules of
// every other page of the settings, which a fresh window used to load before the first one it opened.
// `params` is what the module reads of its address: `[page, id]` for those that take an id after the page, `[id]` for
// the one that was a page of its own (`#/agents`). System's module holds three pages.
const LOADED = {
  access: { load: () => import("./access.js") },
  general: {
    load: async () => {
      const { mountGeneral } = await import("./system.js");
      return { mount: mountGeneral };
    },
  },
  appearance: { load: () => import("./appearance.js") },
  keys: { load: () => import("./keys.js") },
  websearch: { load: () => import("./websearch.js") },
  browser: {
    load: async () => {
      const { mountBrowser } = await import("./system.js");
      return { mount: mountBrowser };
    },
  },
  vault: { load: () => import("./vault.js") },
  rules: { load: () => import("./rules.js") },
  memory: { load: () => import("./memory.js") },
  repair: { load: () => import("./repair.js") },
  phone: { load: () => import("./phone.js") },
  channels: { load: () => import("./channels.js") },
  snapshots: { load: () => import("./snapshots.js") },
  system: {
    load: async () => {
      const { mountSystem } = await import("./system.js");
      return { mount: mountSystem };
    },
  },
  schedules: { load: () => import("./schedules.js") },
  connectors: { load: () => import("./connectors.js") },
  plugins: { load: () => import("./plugins.js") },
  agents: { load: () => import("./agents.js"), params: ([, id]) => [id] },
  diagnostics: { load: () => import("./diagnostics.js") },
  speed: { load: () => import("./speed.js") },
  licences: { load: () => import("./licences.js") },
};
const SYSTEM_DARK = window.matchMedia("(prefers-color-scheme: dark)");

/** A row of the phone's sheet (item 995): its mark, its name over the line that says what it holds, `value` (what it
 * holds, or nothing) and an arrow; it opens its page. A row `searched` (a page Access holds, item 2649) is hidden until
 * the search matches it. */
function listRow(row, value, searched) {
  const tab = tabOf(row.tab);
  return el(
    "a",
    { class: "settings-row", href: settingsHref(tab.id), hidden: searched },
    icon(tab.icon),
    el("span", { class: "settings-row-words" }, el("span", { class: "settings-row-label" }, tab.label), el("span", { class: "settings-row-line" }, row.line)),
    value ?? null,
    icon("chevron"),
  );
}

/** The phone's sheet of the settings (item 995): a search, the groups of rows, then the first steps while one is left.
 * Appearance tells the theme on screen, Access how many notes about you wait for a look (item 2297; Memory's row did
 * until Memory stood under Access, item 2649) and Scheduled tasks how many are on. The pages Access holds are rows under
 * it that show only while the search matches them. */
function mountList(root, ctx) {
  ctx.setTitle(t("views.settings.settings"));
  const values = new Map(["appearance", "access", "schedules"].map((id) => [id, el("span", { class: "settings-row-value" })]));
  const entries = [];
  function rowOf(row, searched) {
    const link = listRow(row, row.value === undefined ? null : values.get(row.value), searched);
    entries.push({ tab: tabOf(row.tab), line: row.line, link, searched });
    return link;
  }
  // A page only developer mode lists (item 3020) has no row while it is off.
  const developer = developerMode();
  const groups = SETTINGS_GROUPS.map((group) => {
    const listed = group.rows.filter((row) => listsTab(row.tab, developer));
    const rows = listed.flatMap((row) => (row.tab === "access" ? [rowOf(row, false), ...ACCESS_ROWS.map((held) => rowOf(held, true))] : [rowOf(row, false)]));
    const section = el(
      "section",
      { class: "settings-group", "aria-label": group.title ?? null, hidden: rows.length === 0 },
      group.title === null ? null : el("h2", { class: "settings-group-title" }, group.title),
      el("div", { class: "card" }, rows),
    );
    return { section, rows };
  });
  const search = el("input", { class: "snav-input", type: "search", autocomplete: "off", spellcheck: "false", placeholder: t("views.settings.searchSettings"), "aria-label": t("views.settings.searchSettings") });
  const empty = el("p", { class: "snav-empty", hidden: true }, t("views.settings.noSettingMatches"));
  search.addEventListener("input", () => {
    const typed = search.value.trim();
    let shown = 0;
    for (const entry of entries) {
      entry.link.hidden = typed === "" ? entry.searched : !matchesSearch(entry.tab, entry.line, typed);
      shown += entry.link.hidden ? 0 : 1;
    }
    for (const group of groups) {
      group.section.hidden = group.rows.every((link) => link.hidden);
    }
    empty.hidden = shown !== 0;
  });
  const sheet = el("nav", { class: "settings-list", "aria-label": t("views.settings.settings") }, el("label", { class: "snav-search" }, icon("search"), search), ...groups.map((group) => group.section), empty);
  root.append(sheet);
  // What a Dot that started afresh has to set up (item 811) stands under the sheet while a step is left: it comes once
  // the daemon answers, and over the rows it pushed them down under a finger on its way to one (item 996, main's CI).
  const steps = buildFirstSteps((card) => sheet.after(card));
  setStageTitle(el("h1", { class: "stage-h1" }, t("views.settings.settings")));

  function paintTheme() {
    values.get("appearance").textContent = findTheme(themePicks()[shownScheme()]).label;
  }
  paintTheme();
  const stops = [onThemeChange(paintTheme), onSchemeChange(paintTheme)];
  SYSTEM_DARK.addEventListener("change", paintTheme);
  attempt(async () => {
    const notes = await api.get(`/memories${query({ limit: 1, offset: 0 })}`);
    values.get("access").replaceChildren(...memoryValueNodes(notes, ""));
  });
  attempt(async () => {
    const schedules = await api.get("/schedules");
    const on = schedules.filter((view) => view.record.enabled).length;
    values.get("schedules").textContent = on === 0 ? "" : String(on);
  });
  return () => {
    steps.dispose();
    SYSTEM_DARK.removeEventListener("change", paintTheme);
    for (const stop of stops) {
      stop();
    }
  };
}

/**
 * The page's place in the bar (item 1336): "Settings / <page>", "Settings / Access / <page>" for a page Access holds
 * (item 2649), and a last part (`setDetail`) for a page of the page, a schedule's editor. The parts before the last lead
 * back. A phone's bar has the last part alone: its Back goes up.
 */
function breadcrumb(tab) {
  // The nav of the parts (`aria-label` Breadcrumb) holds the page's own name as its h1, the last part.
  const element = el("nav", { class: "crumbs", "aria-label": t("views.settings.breadcrumb") });
  let detail = "";
  const sep = () => el("span", { class: "crumb-sep crumb-far", "aria-hidden": "true" }, "/");
  const here = (text) => el("h1", { class: "crumb crumb-here" }, text);
  const parent = tabOf(listedAs(tab.id));
  const above = parent === undefined || parent.id === tab.id ? [] : [el("a", { class: "crumb crumb-far", href: settingsHref(parent.id) }, parent.label), sep()];
  function paint() {
    element.replaceChildren(
      el("a", { class: "crumb crumb-far", href: "#/settings" }, t("views.settings.settings")),
      sep(),
      ...above,
      ...(detail === "" ? [here(tab.label)] : [el("a", { class: "crumb crumb-far", href: settingsHref(tab.id) }, tab.label), sep(), here(detail)]),
    );
  }
  paint();
  return {
    element,
    setDetail(text) {
      detail = text;
      paint();
    },
  };
}

/** Draw the settings of the route. On a phone `#/settings` is the sheet of the pages (item 995); in a wider window it leads
 * to General, and so does an unknown page. `#/settings/<page>` draws that page: the page is given `ctx.head`, to say what it is for (`setLead`),
 * what it holds (`setMeta`) and the buttons that belong to the whole page (`setActions`), and `ctx.setCrumb(text)`, which names a page of the page
 * in the bar. */
export function mount(root, ctx) {
  if (ctx.params[0] === undefined && PHONE.matches) {
    return mountList(root, ctx);
  }
  const tab = tabOf(ctx.params[0]);
  if (tab === undefined) {
    location.replace(`${location.pathname}${location.search}#/settings/${DEFAULT_TAB}`);
    return () => undefined;
  }
  ctx.setTitle(t("views.settings.labelSettings", { label: tab.label }));
  const head = settingsHead();
  const pane = el("div", { class: "settings-pane", dataset: { page: tab.id } }, head.element);
  root.append(el("div", { class: "settings-frame" }, pane));
  // An agent's own page is its conversation, which is not a page of the settings (item 1233).
  if (tab.id === "agents" && ctx.params[1] !== undefined) {
    location.replace(`${location.pathname}${location.search}#/agents/${ctx.params[1]}`);
    return () => undefined;
  }
  const crumbs = breadcrumb(tab);
  setStageTitle(crumbs.element);
  const pageCtx = {
    ...ctx,
    head,
    setCrumb: (text) => {
      crumbs.setDetail(text);
      setStageTitle(crumbs.element);
    },
  };
  // In a wider window Settings opens on General: what a Dot that started afresh has to set up stands at its head, as at
  // the foot of the phone's sheet (the home is the composer alone since item 2733).
  const steps = tab.id === DEFAULT_TAB ? buildFirstSteps((card) => head.element.after(card)) : null;
  // The page's module draws into the pane once it is here, and the page it leaves stops it.
  let gone = false;
  let dispose = () => undefined;
  // A page that heads itself with `pageHead` has its title in the breadcrumb and its line under it.
  const letGo = hostPageHeads({
    say: (title, subtitle) => {
      pageCtx.setCrumb(title === tab.label ? "" : title);
      head.setLead(subtitle);
    },
  });
  // While the module comes the pane says so; a module that cannot be loaded (the Mac asleep, a deploy that changed the
  // files under an open window) or a page that throws as it mounts leaves the pane an error with Try again, never blank.
  const { load, params = (found) => found } = LOADED[tab.id];
  const open = async () => {
    const waiting = loadingPanel();
    pane.append(waiting);
    try {
      const module = await load();
      waiting.remove();
      if (!gone) {
        dispose = module.mount(pane, { ...pageCtx, params: params(ctx.params) }) ?? dispose;
      }
    } catch (error) {
      console.error("settings page failed to open", error);
      waiting.remove();
      if (!gone) {
        const failed = errorPanel(error, () => {
          failed.remove();
          void open();
        });
        pane.append(failed);
      }
    }
  };
  void open();
  return () => {
    gone = true;
    steps?.dispose();
    letGo();
    dispose();
  };
}
