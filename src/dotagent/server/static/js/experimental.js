// The mark of a feature that `docs/maturity.md` lists as experimental (item 2492): one not yet proven by a real run of
// the owner's own Dot. It stands beside the feature's name where the feature is switched on or offered, as Dot Next's
// `ExperimentalBadge` does on the phone.

import { el } from "./dom.js";
import { t } from "./i18n.js";

/** The small "Experimental" badge, its tooltip saying what the word means here. */
export function experimentalBadge() {
  return el("span", { class: "badge b-warn experimental-badge", title: t("experimental.title"), "data-experimental": "" }, t("experimental.label"));
}

const EXPERIMENTAL_CONNECTORS = new Set([
  "google-ads", "google-analytics", "google-search-console",
  "canva", "higgsfield", "datadog", "plaid", "railway", "otter", "ahrefs",
]);

/** Whether this service is listed as unproven in docs/maturity.md. @param {string} service */
export function isExperimentalConnector(service) {
  return EXPERIMENTAL_CONNECTORS.has(service);
}

// The iPhone's tools whose rows in docs/maturity.md say unproven: the four over WebDriverAgent and the contacts search.
// `phone_calendar_events` and `phone_location` are proven (with gaps), so they wear no badge.
const EXPERIMENTAL_TOOLS = new Set([
  "add_proof", "browser_captcha", "browser_extension_load", "code_fetch", "generate_image", "mcp_resource",
  "recon", "search_flights", "security_scan", "show_cards", "show_page", "skill", "skill_save",
  "phone_status", "phone_snapshot", "phone_screenshot", "phone_act", "phone_contacts_search",
]);

/** Whether the tool belongs to a feature still unproven in docs/maturity.md. @param {string} tool */
export function isExperimentalTool(tool) {
  return EXPERIMENTAL_TOOLS.has(tool) || /^(objective|safari|theme)_/.test(tool);
}
