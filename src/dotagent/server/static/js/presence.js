// The day on the home, and the owner's name. When a new chat shows the day (items 72 and 640, Settings › General › Chat),
// one line of now over the composer and the Today strip under it (what waits, what works, what is due, what
// ended), read from `GET /activity` and kept fresh by the lifecycle stream. Without the day the home is the
// composer alone and `/activity` is not read at all. The owner's name (`shownOwner`) is the one the sidebar and Settings
// show. The words are pure functions of the activity, so they can be read alone.

import { activityRow, LIFECYCLE_KINDS } from "./activityrow.js";
import { sharedGet } from "./api.js";
import { ago, debounce, el, keepChildren, setText } from "./dom.js";
import { icon } from "./icons.js";
import { nestRows } from "./nesting.js";
import { readFolds, readPref, writePref } from "./prefs.js";
import { onChange, onLifecycle, readFailed, readOnOpen } from "./state.js";
import { t, tCount } from "./i18n.js";

const OWNER_KEY = "dot.owner";
// The first name of the owner's account on this Mac, as the daemon said it (assistant.js): the name shown until the
// owner gives one.
export const MAC_OWNER_KEY = "dot.owner.mac";
export const OWNER_CHARS = 40;
// How many rows a section of the strip shows before its "Show N more" (item 364): two, so the strip stays short under the
// composer (item 124).
const ROWS_SHOWN = 2;
// Which sections of the strip the owner folded, kept between visits.
const FOLDS_KEY = "dot.homeFolds";
const SECTIONS = [
  { key: "waiting", title: t("presence.waitsForYou") },
  { key: "working", title: t("presence.working") },
  { key: "due", title: t("presence.dueToday") },
  { key: "recent", title: t("presence.endedToday") },
];

/** Your name, as the greeting says it; empty when you have not given one. */
export function ownerName() {
  const saved = readPref(OWNER_KEY);
  return saved === null ? "" : saved.trim();
}

/** The name shown for the owner: the one you gave, else your account's first name on this Mac, else none. */
export function shownOwner() {
  const given = ownerName();
  return given !== "" ? given : (readPref(MAC_OWNER_KEY) ?? "").trim();
}

/** Set your name; blank forgets it. Returns the name in use. */
export function setOwnerName(name) {
  writePref(OWNER_KEY, name.trim().slice(0, OWNER_CHARS));
  return ownerName();
}

/** One line of now from the activity: what works, what waits, what ended, what is due; a quiet day says so. */
function nowLine(activity) {
  const parts = [];
  // Every row of the working section is a run at work (item 608).
  const runs = activity.working.length;
  if (runs > 0) {
    parts.push(t("presence.workingOnTasks", { tasks: tCount(runs, "presence.countTask", "presence.countTasks") }));
  }
  if (activity.waiting.length > 0) {
    parts.push(activity.waiting.length === 1 ? t("presence.1WaitsForYou") : t("presence.lengthWaitForYou", { length: activity.waiting.length }));
  }
  if (activity.recent.length > 0) {
    parts.push(t("presence.lengthEndedToday", { length: activity.recent.length }));
  }
  if (activity.due.length > 0) {
    parts.push(t("presence.thingsDueToday", { things: tCount(activity.due.length, "presence.countThing", "presence.countThings") }));
  }
  return parts.length === 0 ? t("presence.aQuietDaySoFar") : parts.join(" · ");
}

/** The sections of the Today strip that have rows: `{ key, title, count, rows, rest }`. `rows` are the section's first
 * two and `rest` the others its "Show N more" opens, each a run without the runs it delegated; `count` is how many `rows`
 * and `rest` hold together, so the title counts what the section shows. */
function todaySections(activity) {
  return SECTIONS.map(({ key, title }) => ({ key, title, all: activity[key] }))
    .filter(({ all }) => all.length > 0)
    .map(({ key, title, all }) => {
      // A run another run delegated is no row of its own, under its parent or not (item 1074: a work order's attempt
      // outlives the lead's turn that gave it).
      const runs = nestRows(all)
        .map(({ row }) => row)
        .filter((row) => row.parent_run_id === null);
      return { key, title, count: runs.length, rows: runs.slice(0, ROWS_SHOWN), rest: runs.slice(ROWS_SHOWN) };
    });
}

/** Build the day of the home: `now` (the line of now, over the composer), `strip` (the Today strip, placed where the page
 * wants it) and `dispose()`. */
export function buildDay() {
  const now = el("p", { class: "home-now", "aria-live": "polite" }, t("presence.lookingAround"));
  const strip = el("section", { class: "home-today", "aria-label": t("presence.today"), hidden: true });
  let activity = null;
  let disposed = false;
  let folds = readFolds(FOLDS_KEY);
  // The sections whose "Show N more" was pressed: they show all their rows until the page is left.
  const opened = new Set();
  const keptSections = new Map();

  function toggleFold(key) {
    folds = { ...folds, [key]: folds[key] !== true };
    writePref(FOLDS_KEY, JSON.stringify(folds));
    paintStrip();
    // The paint replaced the title that had the focus: the new one takes it, so the keyboard stays where it was.
    strip.querySelector(`[data-section="${key}"] .home-today-title`)?.focus();
  }

  function openSection(key) {
    opened.add(key);
    paintStrip();
    // The button that had the focus is gone: the section's first new row takes it.
    strip.querySelectorAll(`[data-section="${key}"] .home-today-list > *`)[ROWS_SHOWN]?.focus();
  }

  function paintStrip() {
    if (activity === null) {
      return;
    }
    setText(now, nowLine(activity));
    const sections = todaySections(activity);
    strip.hidden = sections.length === 0;
    keepChildren(
      strip,
      sections.map(({ key, title, count: sectionCount, rows, rest }) => {
        const folded = folds[key] === true;
        const visible = folded ? [] : opened.has(key) ? [...rows, ...rest] : rows;
        const more = folded || opened.has(key) ? 0 : rest.length;
        // A live read of the same rows must not take a link out from under a pointer or keyboard focus.
        const words = JSON.stringify([sectionCount, folded, visible, more]);
        const old = keptSections.get(key);
        if (old?.words === words) {
          old.node.querySelectorAll("a.activity-row .activity-side .small.muted").forEach((age, index) => {
            setText(age, ago(visible[index].since));
          });
          return old.node;
        }
        const node = el(
          "div",
          { class: "home-today-section", "data-section": key },
          el(
            "h2",
            { class: "section-label" },
            el(
              "button",
              { class: "home-today-title", type: "button", "aria-expanded": folded ? "false" : "true", onclick: () => toggleFold(key) },
              icon("chevron"),
              `${title} `,
              el("span", { class: "home-today-count" }, String(sectionCount)),
            ),
          ),
          folded
            ? null
            : el(
                "div",
                { class: "home-today-list" },
                ...visible.map((row) => activityRow(row, false)),
                more === 0
                  ? null
                  : el("button", { class: "activity-row home-today-more", type: "button", onclick: () => openSection(key) }, t("presence.showLengthMore", { length: more })),
              ),
        );
        keptSections.set(key, { words, node });
        return node;
      }),
    );
    // A section that left Today leaves nothing behind: its detached node and rows are let go.
    const standing = new Set(sections.map(({ key }) => key));
    for (const key of keptSections.keys()) {
      if (!standing.has(key)) {
        keptSections.delete(key);
      }
    }
  }

  // The newest read paints: the first live's read may answer before the one the page took as it opened.
  let reads = 0;

  async function load() {
    if (disposed) {
      return;
    }
    const mine = ++reads;
    try {
      const fresh = await sharedGet("/activity");
      if (disposed || mine !== reads) {
        return;
      }
      activity = fresh;
      paintStrip();
    } catch (error) {
      if (disposed || mine !== reads) {
        return;
      }
      if (activity === null) {
        console.warn("the activity of the home could not be loaded", error);
        now.textContent = t("presence.iCouldNotReadWhat");
      } else {
        readFailed("readFailed.presence", error);
      }
    }
  }

  // The activity of the day is read again as a run's lifecycle changes and each time the stream is live: a run that
  // started while the page was connecting sent its event to nobody. The two reads of a moment are one.
  const loadSoon = debounce(load, 120);
  const stopChange = onChange(() => {
    if (activity !== null && activity.working.length > 0) {
      loadSoon();
    }
  });
  const stopLifecycle = onLifecycle((event) => {
    if (LIFECYCLE_KINDS.has(event.kind)) {
      loadSoon();
    }
  });
  const stopLive = readOnOpen(load);
  return {
    now,
    strip,
    dispose: () => {
      disposed = true;
      stopChange();
      stopLifecycle();
      stopLive();
    },
  };
}
