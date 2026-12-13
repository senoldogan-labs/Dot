// The words of the System page's three tiles and of the Chrome card's connection line, pure functions of what the daemon
// said, so that they can be read alone (tests/js/systemwords.test.js). A tile is `{ tone, word, line }`: `tone` is ok,
// warn or bad (anything else is grey), `word` and `line` say how it stands, in the interface's language.

import { duration } from "./dom.js";
import { t, tCount } from "./i18n.js";
import { statusWord } from "./statuswords.js";

/** What the Health tile says of the checks: how many passed, and what is left to look at. `checks` is null when they
 * could not run. */
export function doctorSummary(checks) {
  if (checks === null) {
    return { tone: "bad", word: t("views.system.tileCouldNotRun"), line: t("views.system.tileRunAgainBelow") };
  }
  const failing = checks.filter((check) => !check.ok && check.required).length;
  const optional = checks.filter((check) => !check.ok && !check.required).length;
  const passed = checks.filter((check) => check.ok).length;
  const line =
    failing > 0
      ? t("views.system.partFailing", { part: tCount(failing, "views.system.countCheck", "views.system.countChecks") })
      : optional > 0
        ? t("views.system.partToLookAt", { part: tCount(optional, "views.system.countOptionalCheck", "views.system.countOptionalChecks") })
        : t("views.system.everyCheckPassed");
  return { tone: failing > 0 ? "bad" : optional > 0 ? "warn" : "ok", word: t("views.system.checksPassed", { passed, total: checks.length }), line };
}

/** How Dot stands with the Chrome of the user (item 341): what the card's connection says, and the one line that says
 * what to do, with its tone; null in Dot's own Chrome. */
export function attachStanding(view) {
  if (view.mode !== "attach") {
    return null;
  }
  if (view.connected) {
    return { word: t("views.system.browserConnected"), line: t("views.system.dotIsConnectedToYour"), tone: "ok" };
  }
  if (view.waiting_allow) {
    return { word: t("views.system.waitingForAllow"), line: t("views.system.chromeAsksWhetherDotMay"), tone: "warn" };
  }
  if (!view.chrome_running) {
    return { word: t("views.system.notConnected"), line: t("views.system.chromeIsClosedOpenIt"), tone: "warn" };
  }
  if (!view.remote_debugging) {
    return { word: t("views.system.notConnected"), line: t("views.system.remoteDebuggingIsOffIn", { inspect_page: view.inspect_page }), tone: "warn" };
  }
  if (view.lost) {
    return { word: t("views.system.chromeRestarted"), line: t("views.system.chromeWasClosedOrRestarted"), tone: "warn" };
  }
  return { word: t("views.system.notConnected"), line: t("views.system.dotConnectsOnTheNext"), tone: "" };
}

/**
 * The Permissions tile: `lacking` names the permissions the Mac has not granted, or is null when they could not be read.
 * @param {string[] | null} lacking
 */
export function permissionsTile(lacking) {
  if (lacking === null) {
    return { tone: "bad", word: t("views.system.tileCouldNotRead"), line: t("views.system.tileReadAgainBelow") };
  }
  if (lacking.length === 0) {
    return { tone: "ok", word: t("views.system.tileAllGranted"), line: t("views.system.tileGrantedList") };
  }
  return { tone: "warn", word: t("views.system.tileMissing"), line: lacking.join(", ") };
}

/**
 * The Dot tile: whether the daemon answers and for how long it has run. `now` is in seconds since the epoch.
 * @param {{ stream: string, status: { started_at: number } | null }} snapshot
 * @param {number} now
 */
export function daemonTile(snapshot, now) {
  if (snapshot.status === null || snapshot.stream !== "live") {
    return { tone: "warn", word: snapshot.stream === "live" ? t("views.system.tileReading") : t("views.system.tileNotAnswering"), line: "" };
  }
  return { tone: "ok", word: t("timeline.rowRunning"), line: t("views.system.tileRunningFor", { duration: duration(Math.max(0, now - snapshot.status.started_at)) }) };
}

/** A switch of the daemon's facts, as "on" or "off". */
export function onOffWord(on) {
  return on ? t("views.system.valueOn") : t("views.system.valueOff");
}

/** Whether the daemon's scheduler runs, as a word of the facts. */
export function schedulerWord(running) {
  return running ? statusWord("running") : t("views.system.valueStopped");
}

/**
 * How the phone notifications stand, from the daemon's `notifications` ("down", "ok", or anything else for off).
 * @param {string} state
 */
export function notificationsWord(state) {
  return state === "down" ? t("views.system.valueStopped") : state === "ok" ? t("views.system.valueWatching") : t("views.system.valueOff");
}

/**
 * Whether the Mac's desktop control works: blocked while the emergency stop is engaged.
 * @param {{ failsafe_engaged: boolean, desktop_enabled: boolean }} status
 */
export function desktopWord(status) {
  if (status.failsafe_engaged) {
    return t("views.system.blockedByTheEmergencyStop");
  }
  return status.desktop_enabled ? t("views.system.valueEnabled") : t("views.system.valueDisabled");
}

/**
 * Whether Chrome's remote debugging is on, and at which port.
 * @param {{ remote_debugging: boolean, port: number | null }} view
 */
export function remoteDebuggingWord(view) {
  if (!view.remote_debugging) {
    return t("views.system.valueOff");
  }
  return t("views.system.valueOnPort", { portLabel: view.port === null ? "" : t("views.system.portPort", { port: view.port }) });
}
