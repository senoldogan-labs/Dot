// The words of a run's status in the interface's language (item 2901, issue 1931): a status badge, the last status of a
// schedule and the Settings pages that say a thing "running" showed the daemon's English on a Turkish interface. They
// are the catalogue's `timeline.status*` words, which a delegated run's row speaks too. Pure, so it runs under Node.

import { t } from "./i18n.js";

/** @type {Record<string, string>} */
const STATUS_WORDS = {
  queued: t("timeline.statusQueued"),
  running: t("timeline.statusRunning"),
  ending: t("panels.savingTheEnd"),
  done: t("timeline.statusDone"),
  failed: t("timeline.statusFailed"),
  cancelled: t("timeline.statusCancelled"),
  partial: t("side.statusPartial"),
  blocked: t("timeline.statusWaiting"),
  waiting: t("timeline.statusWaiting"),
};

/**
 * The words of a run's status, in the interface's language; a status with no words of its own reads as itself.
 * @param {string} status
 * @returns {string}
 */
export function statusWord(status) {
  return Object.hasOwn(STATUS_WORDS, status) ? STATUS_WORDS[status] : status;
}
