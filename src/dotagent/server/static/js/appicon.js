// Dot's app icon in this browser (item 2970): the default, a cream hexagon face on graphite, or the plush face on brown,
// as Settings › Appearance › App icon chooses; kept per browser, as the other looks are. It is the tab's icon (with a
// spot of colour in its corner while Dot works or waits for you), the icon of the notifications this page and the
// service worker show (sw.js reads the choice from its address), and the icon a phone takes when Dot is next added to
// its home screen. The iPhone app offers the same two (Settings › Appearance › App icon); scripts/render_icons.py draws
// every size of both from their masters.

import { DOT_LOOK, lookHex } from "./dotlook.js";
import { readPref, writePref } from "./prefs.js";

const APP_ICON_KEY = "dot.appIcon";
/** The icons to choose from: each one's id and the folder of `static/icons` its files are in. */
export const APP_ICONS = [
  { id: "minimal", folder: "/icons" },
  { id: "plush", folder: "/icons/plush" },
];
const DEFAULT_ICON = "minimal";
// The file of the tab's icon, and its width.
const TAB_FILE = "favicon-64.png";
const TAB_PX = 64;
// The spot a state of the whole of Dot wears in the corner of the tab's icon (face.js `overallState`): amber while it
// works, Dot's own colour (its look's, item 2983: no fixed blue) while something waits for you; idle wears none. Dot's
// colour is amber until the owner chooses one, the colour of the working spot too, so the two never differ by colour
// alone: working is a plain spot, waiting a larger one with a wide white centre (a ring that reads at 16 px), whatever Dot's colour is.
const WORKING_SPOT = "#f5a623";
let dotColour = lookHex(DOT_LOOK);

/** The icon a saved value names: the default for none, or for a value no icon has. */
export function appIconOf(saved) {
  return APP_ICONS.some((icon) => icon.id === saved) ? saved : DEFAULT_ICON;
}

/** The icon chosen in this browser. */
export function currentAppIcon() {
  return appIconOf(readPref(APP_ICON_KEY));
}

/** The address of the file `name` of the icon `id` (`touch-icon-180.png`, `icon-192.png`, `favicon-64.png`). */
export function appIconFile(id, name) {
  const icon = APP_ICONS.find((entry) => entry.id === id) ?? APP_ICONS[0];
  return `${icon.folder}/${name}`;
}

/** The colour of the spot of a state (pure): amber while Dot works, `waiting` (Dot's own colour) while something waits for
 * you, none otherwise. */
export function spotColour(state, waiting) {
  return state === "working" ? WORKING_SPOT : state === "waiting" ? waiting : undefined;
}

/** The tab's icon as an SVG document: `picture` (the icon's 64 px PNG as a data: address) with the spot of `state`, the
 * waiting one in `waiting`, Dot's colour. The state is named on the root, so a test can read it from the tab. */
export function tabIconSvg(picture, state, waiting = dotColour) {
  const colour = spotColour(state, waiting);
  let spot = "";
  if (colour !== undefined) {
    spot = `<circle cx="52" cy="12" r="${state === "waiting" ? 12 : 11}" fill="${colour}" stroke="#fff" stroke-width="3"/>`;
    if (state === "waiting") {
      spot += `<circle cx="52" cy="12" r="7" fill="#fff"/>`;
    }
  }
  return (
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${TAB_PX} ${TAB_PX}" data-state="${state}">` +
    `<image href="${picture}" width="${TAB_PX}" height="${TAB_PX}"/>${spot}</svg>`
  );
}

// The tab's picture of each icon as a data: address, once it was read: an SVG drawn as an image can show no file but
// one inside it.
const pictures = new Map();
const reading = new Set();
let tabState = "idle";
const listeners = new Set();

function dataAddress(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

/** Read the tab's picture of `id`, then draw the tab again. A failure is a line in the console, and the tab keeps the
 * icon's plain picture, with no spot. */
async function readPicture(id) {
  reading.add(id);
  const address = appIconFile(id, TAB_FILE);
  try {
    const answer = await fetch(address);
    if (!answer.ok) {
      throw new Error(`${address} answered ${answer.status}`);
    }
    pictures.set(id, await dataAddress(await answer.blob()));
    paintTabIcon(tabState);
  } catch (error) {
    console.warn("the tab's icon could not be read", { address, error });
  } finally {
    reading.delete(id);
  }
}

/** Dot wears the look `look` (the owner chose it, or the page read it): the waiting spot takes its colour at once. */
export function dotLookChanged(look) {
  const next = lookHex(look);
  if (next !== dotColour) {
    dotColour = next;
    if (typeof document !== "undefined") {
      paintTabIcon(tabState);
    }
  }
}

/** Draw the tab's icon: the chosen icon with the spot of `state` (face.js `overallState`). */
export function paintTabIcon(state) {
  tabState = state;
  const id = currentAppIcon();
  const link = document.querySelector('link[rel="icon"]');
  if (!(link instanceof HTMLLinkElement)) {
    return;
  }
  const picture = pictures.get(id);
  if (picture === undefined) {
    link.type = "image/png";
    link.href = appIconFile(id, TAB_FILE);
    if (!reading.has(id)) {
      readPicture(id);
    }
    return;
  }
  link.type = "image/svg+xml";
  link.href = `data:image/svg+xml,${encodeURIComponent(tabIconSvg(picture, state, dotColour))}`;
}

/** Point the page's home screen icons at the chosen icon's, each at its own size. */
function paintTouchIcons(id) {
  for (const link of document.querySelectorAll('link[rel="apple-touch-icon"]')) {
    if (link instanceof HTMLLinkElement) {
      const [width] = (link.getAttribute("sizes") ?? "180x180").split("x");
      link.href = appIconFile(id, `touch-icon-${width}.png`);
    }
  }
}

/** Wear the icon this browser chose: the tab's and the home screen's. The page calls it as it opens. */
export function applyStoredAppIcon() {
  paintTouchIcons(currentAppIcon());
  paintTabIcon(tabState);
}

/** Choose the icon `id` for this browser and wear it at once. */
export function chooseAppIcon(id) {
  writePref(APP_ICON_KEY, appIconOf(id));
  applyStoredAppIcon();
  for (const listener of listeners) {
    listener(currentAppIcon());
  }
}

/** Call `listener` with the icon's id whenever another is chosen; returns the function that stops it. */
export function onAppIconChange(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
