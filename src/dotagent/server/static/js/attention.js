// How Dot gets your attention when you are not looking: the tab title counts the approvals that wait, and desktop
// notifications (off until you switch them on) say when Dot needs an answer or left you a question, a run has ended, a
// schedule missed a firing or Dot has something to tell you on its own (the morning brief,
// the watchers), unless you are looking at that run (its page open, the tab visible, the window active; item 75), or
// you asked to be told even then. They say what the daemon's pushes say (notify/push.py), word for word.

import { ApiError, api } from "./api.js";
import { appIconFile, currentAppIcon, paintTabIcon } from "./appicon.js";
import { overallState } from "./face.js";
import { goTo } from "./hop.js";
import { readPref, writePref } from "./prefs.js";
import { endAlertStatus, shownStatus } from "./runoutcome.js";
import { getSnapshot, onChange, onLifecycle } from "./state.js";
import { t } from "./i18n.js";

const NOTIFY_KEY = "dot.notify";
// Whether to tell about a run even while its page is in view (item 75); off until switched on.
const ALWAYS_KEY = "dot.notify.always";
// Whether this browser is subscribed to the daemon's web push: then the pushes tell, and the page itself stays quiet.
const PUSH_KEY = "dot.push";
const BODY_CHARS = 140;
const FINISHED_TITLE = {
  done: t("attention.aTaskIsDone"),
  failed: t("attention.aTaskFailed"),
  cancelled: t("attention.aTaskWasStopped"),
  partial: t("attention.aTaskIsPartlyDone"),
};
const ASKING_TITLE = { question: t("attention.dotHasAQuestion"), handoff: t("attention.dotNeedsYourHelp") };
const DRAFT_TITLE = { mail: t("attention.dotDraftedAnEmail"), message: t("attention.dotDraftedAMessage") };

const TASK_BODY = t("attention.openDotToSeeIt");
// The line breaks of Python's str.splitlines, so that the first line of a result is the one the push shows.
// biome-ignore lint/suspicious/noControlCharactersInRegex: the control characters are the line breaks str.splitlines knows
const LINE_BREAK = /\r\n|[\n\v\f\r\x1c-\x1e\x85\u2028\u2029]/;

let pageTitle = "Dot";

/** The tab's title counts the approvals that wait; its icon is the app icon with the spot of the state of the whole of
 * Dot (item 2970). */
function paintTitle() {
  const snapshot = getSnapshot();
  const waiting = snapshot.approvals.length;
  document.title = waiting === 0 ? pageTitle : `(${waiting}) ${pageTitle}`;
  paintTabIcon(overallState(snapshot));
}

/** Set the title of the page; the number of approvals that wait comes in front of it. */
export function setPageTitle(text) {
  pageTitle = text;
  paintTitle();
}

/** The desktop shell's notification bridge (Tauri), when the page runs inside the shell; null in a browser. */
function shell() {
  return typeof window.__TAURI__ === "object" && window.__TAURI__ !== null && "notification" in window.__TAURI__ ? window.__TAURI__.notification : null;
}

export function notificationsAvailable() {
  return shell() !== null || typeof Notification === "function";
}

/** Whether this is an iPhone's or an iPad's browser tab, where notifications come only to Dot added to the Home Screen
 * and opened from there (item 501). An iPad's Safari names itself a Mac, one with a touch screen. */
export function homeScreenNeeded() {
  const agent = navigator.userAgent;
  const apple = /iPhone|iPad|iPod/.test(agent) || (/Macintosh/.test(agent) && navigator.maxTouchPoints > 1);
  return apple && !window.matchMedia("(display-mode: standalone)").matches;
}

export function notificationsBlocked() {
  return shell() === null && notificationsAvailable() && Notification.permission === "denied";
}

/** Whether notifications are switched on here and the browser (or the shell) lets the page show them. */
export function notificationsOn() {
  return notificationsAvailable() && (shell() !== null || Notification.permission === "granted") && readPref(NOTIFY_KEY) === "on";
}

/** Whether this browser can take the daemon's web push: a service worker and a push manager, outside the shell. */
function pushAvailable() {
  return shell() === null && "serviceWorker" in navigator && "PushManager" in window;
}

function keyBytes(base64url) {
  const padded = `${base64url}${"=".repeat((4 - (base64url.length % 4)) % 4)}`.replace(/-/g, "+").replace(/_/g, "/");
  return Uint8Array.from(atob(padded), (char) => char.charCodeAt(0));
}

/** Whether the daemon did what `request` asks: false when it refused it with `status`; any other failure is thrown. */
async function unlessRefused(request, status) {
  try {
    await request;
    return true;
  } catch (error) {
    if (error instanceof ApiError && error.status === status) {
      return false;
    }
    throw error;
  }
}

/** Subscribe this browser to the daemon's pushes, or drop the subscription; `on` says which. The daemon changes a
 * subscription only for the key that registered it (item 3727), and this browser may have signed in with another one
 * since: a drop it refuses (404) still ends the browser's own subscription, and an address another key holds (409) is
 * given up for a new one. */
async function setPush(on) {
  const registration = await navigator.serviceWorker.ready;
  const current = await registration.pushManager.getSubscription();
  if (!on) {
    if (current !== null) {
      await unlessRefused(api.del(`/push/subscriptions?endpoint=${encodeURIComponent(current.endpoint)}`), 404);
      await current.unsubscribe();
    }
    writePref(PUSH_KEY, "off");
    return;
  }
  const { public_key: publicKey } = await api.get("/push/key");
  const options = { userVisibleOnly: true, applicationServerKey: keyBytes(publicKey) };
  const subscription = current ?? (await registration.pushManager.subscribe(options));
  if (!(await unlessRefused(api.post("/push/subscriptions", subscription.toJSON()), 409))) {
    await subscription.unsubscribe();
    const renewed = await registration.pushManager.subscribe(options);
    await api.post("/push/subscriptions", renewed.toJSON());
  }
  writePref(PUSH_KEY, "on");
}

/** Switch notifications on (the browser or the shell asks for its permission the first time) or off; resolves to whether they are on.
 * A browser that can take web push is subscribed as well, so the phone hears from the daemon while the page is closed. */
export async function setNotifications(on) {
  if (!on) {
    writePref(NOTIFY_KEY, "off");
    if (pushAvailable()) {
      await setPush(false);
    }
    return false;
  }
  const bridge = shell();
  const permission = bridge === null ? await Notification.requestPermission() : (await bridge.isPermissionGranted()) ? "granted" : await bridge.requestPermission();
  writePref(NOTIFY_KEY, permission === "granted" ? "on" : "off");
  if (permission === "granted" && pushAvailable()) {
    await setPush(true);
  }
  return permission === "granted";
}

function shorten(text) {
  const flat = text.replace(/\s+/g, " ").trim();
  return flat.length > BODY_CHARS ? `${flat.slice(0, BODY_CHARS - 1)}…` : flat;
}

/** Whether to tell about a run even while you are looking at it. */
export function tellEvenWhenLooking() {
  return readPref(ALWAYS_KEY) === "on";
}

export function setTellEvenWhenLooking(on) {
  writePref(ALWAYS_KEY, on ? "on" : "off");
  return tellEvenWhenLooking();
}

/** Whether you are looking at the run `runId`: its own page is open (`hash`), the tab is visible and the window is the
 * active one. Pure, so the rule can be read alone; `lookingAt` reads the page. */
function isLooking(runId, { hash, visibility, focused }) {
  return visibility === "visible" && focused && hash === `#/runs/${runId}`;
}

function lookingAt(runId) {
  return isLooking(runId, { hash: location.hash, visibility: document.visibilityState, focused: document.hasFocus() });
}

/** Whether a notification about `runId` is worth sending: notifications are on, the daemon does not push to this
 * browser, and you are not looking at the run (or asked to be told even then). The tab title counts either way. */
function worthATell(runId) {
  return notificationsOn() && readPref(PUSH_KEY) !== "on" && (tellEvenWhenLooking() || !lookingAt(runId));
}

/** Tell the daemon that a notification of the tell that opens `route` was closed unopened (item 1743). Only the tells
 * Dot counts (`counted`: its own news and the ends of tasks) say so. A failure is a line in the console: counting what
 * the owner does with a tell never stops one. */
export function reportDismissed(route, via) {
  api.post("/tells/dismissed", { route, via }).catch((error) => console.warn("could not report a dismissed tell", error));
}

/** In the desktop shell the notification is the system's; a click brings Dot to the front, where Waiting for you leads on. */
function tell({ title, body, tag, route, counted }) {
  const bridge = shell();
  if (bridge !== null) {
    bridge.sendNotification({ title, body });
    return;
  }
  const note = new Notification(title, { body, tag, icon: appIconFile(currentAppIcon(), "icon-192.png") });
  let opened = false;
  note.addEventListener("click", () => {
    opened = true;
    window.focus();
    goTo(route);
    note.close();
  });
  // A notification closed without a click was dismissed (or timed out): a tell is said so (item 1743).
  note.addEventListener("close", () => {
    if (!opened && counted) {
      reportDismissed(route, "desktop");
    }
  });
}

function tellAboutApproval(event) {
  const { approval_id: id, severity } = event.data;
  tell({ title: ASKING_TITLE[severity] ?? t("attention.dotAsksForApproval"), body: TASK_BODY, tag: `approval-${id}`, route: `#/runs/${event.run_id}`, counted: false });
}

/** The first line of `text` that is not blank; nothing when there is none. */
function firstLine(text) {
  return text.split(LINE_BREAK).find((line) => line.trim() !== "") ?? "";
}

/** The notification of a scheduled run's end at the schedule's own notice level. */
function endNote(runId, status, result) {
  return {
    title: FINISHED_TITLE[status] ?? t("attention.aTaskHasEnded"),
    body: shorten(firstLine(typeof result === "string" ? result : "")),
    tag: `run-${runId}`,
    route: `#/runs/${runId}`,
    counted: true,
  };
}

async function tellAboutEnd(event) {
  const status = endAlertStatus(event.data);
  if (status === null) {
    return;
  }
  const { run } = await api.get(`/runs/${event.run_id}`);
  // A schedule's run is told by its schedule, at the level it has (item 461, `schedule_run_ended`); a code review's
  // is never told (item 2761): its findings go to a GitHub issue.
  const toldByItsSchedule = run.source === "schedule";
  if (run.parent_run_id !== null || toldByItsSchedule || run.source === "review" || !worthATell(run.id)) {
    return;
  }
  tell({
    title: status === "blocked" ? t("attention.aTaskIsBlocked") : FINISHED_TITLE[shownStatus(status, run.end_reason)],
    body: TASK_BODY,
    tag: `run-${run.id}`,
    route: `#/runs/${run.id}`,
    counted: true,
  });
}

/** A draft a run wrote for the owner to send (item 314), in the words the phone hears (`notify/push.py`). */
function tellAboutDraft(event) {
  const { id, channel, to, subject, body } = event.data;
  tell({
    title: DRAFT_TITLE[channel] ?? t("attention.dotDraftedAMessage"),
    body: shorten(`To ${to.join(", ")}: ${channel === "mail" ? subject : body}`),
    tag: `draft-${id}`,
    route: `#/runs/${event.run_id}`,
    counted: false,
  });
}

function tellAboutMissedFiring(event) {
  const { schedule_id: id, name, status } = event.data;
  tell({ title: t("attention.aScheduleDidNotRun"), body: shorten(`${name}: ${status}`), tag: `schedule-${id}`, route: "#/settings/schedules", counted: false });
}

/** The end of a schedule's run that its level tells (item 461). */
function tellAboutScheduledEnd(event) {
  const { run_id: runId, status, result } = event.data;
  if (!worthATell(runId)) {
    return;
  }
  tell(endNote(runId, status, result));
}

function tellAboutStoppedSchedule(event) {
  const { schedule_id: id, name, failures } = event.data;
  tell({
    title: t("attention.aScheduleWasSwitchedOff"),
    body: shorten(t("attention.nameItsLastFailuresTasks", { name, failures })),
    tag: `schedule-${id}`,
    route: "#/settings/schedules",
    counted: false,
  });
}

/** What Dot tells you on its own, the morning brief and the watchers (items 570 and 571): the title, the text and the page it opens, as pushed. */
function tellAboutOwner(event) {
  const { title, text, url } = event.data;
  tell({ title, body: shorten(text), tag: `owner-${event.ts}`, route: url, counted: true });
}

/** What a failure to notify costs: nothing but a line in the console, so it never stops the page from updating. */
function onLifecycleEvent(event) {
  try {
    if (!worthATell(event.run_id)) {
      return;
    }
    if (event.kind === "approval_requested" || event.kind === "question_left") {
      tellAboutApproval(event);
    } else if (event.kind === "run_finished") {
      tellAboutEnd(event).catch((error) => console.warn("could not tell about a finished run", error));
    } else if (event.kind === "draft_created") {
      tellAboutDraft(event);
    } else if (event.kind === "schedule_missed") {
      tellAboutMissedFiring(event);
    } else if (event.kind === "schedule_stopped") {
      tellAboutStoppedSchedule(event);
    } else if (event.kind === "schedule_run_ended") {
      tellAboutScheduledEnd(event);
    } else if (event.kind === "owner_told") {
      tellAboutOwner(event);
    }
  } catch (error) {
    console.warn("could not notify", error);
  }
}

/** Keep the tab title in step with the approvals that wait and send the notifications; returns the function that stops it. */
export function watchAttention() {
  paintTitle();
  const stopTitle = onChange(paintTitle);
  const stopEvents = onLifecycle(onLifecycleEvent);
  return () => {
    stopTitle();
    stopEvents();
  };
}
