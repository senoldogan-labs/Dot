// The pages of the settings and the groups they stand in (items 562, 995, 999 and 1336). The settings page draws the open
// one; the settings nav in the sidebar (settingsnav.js) and the phone's sheet (views/settings.js) list the groups, and the
// nav's search reads each page's `words`. A page is one address, `#/settings/<id>`: the pages that were top-level ones
// of their own (Scheduled tasks, Plugins, Connectors, Agents, Diagnostics, Open source licences) stand
// here too, and their old addresses lead here (main.js MOVED).

import { el } from "./dom.js";
import { t } from "./i18n.js";

export const DEFAULT_TAB = "general";

export const TABS = [
  { id: "access", label: t("settingstabs.access"), icon: "badgeCheck", words: t("settingstabs.accessWords") },
  { id: "general", label: t("settingstabs.general"), icon: "sliders", words: t("settingstabs.nameNotificationsVoiceMessagesLang") },
  { id: "appearance", label: t("settingstabs.appearance"), icon: "palette", words: t("settingstabs.themeColourDarkLightFont") },
  { id: "rules", label: t("settingstabs.rules"), icon: "shield", words: t("settingstabs.permissionsApprovalsPolicyAskSafet") },
  { id: "memory", label: t("settingstabs.memory"), icon: "database", words: t("settingstabs.notesRememberSearch") },
  { id: "vault", label: t("settingstabs.vault"), icon: "lock", words: t("settingstabs.loginsPasswordsCardsContacts") },
  { id: "snapshots", label: t("settingstabs.snapshots"), icon: "image", words: t("settingstabs.screenCaptureCommandKeyPictures") },
  { id: "agents", label: t("settingstabs.agents"), icon: "users", words: t("settingstabs.agentTeamHandoffsHelpers") },
  { id: "browser", label: t("settingstabs.browser"), icon: "globe", words: t("settingstabs.chromeProfileHeadlessSignIn") },
  { id: "websearch", label: t("settingstabs.webSearch"), icon: "search", words: t("settingstabs.enginesSearxngBrave") },
  { id: "schedules", label: t("settingstabs.scheduledTasks"), icon: "calendar", words: t("settingstabs.schedulesLoopsCronRepeatMorning") },
  {
    id: "connectors",
    label: t("settingstabs.connectors"),
    icon: "plug",
    words: [t("settingstabs.connectAppsServicesMcpAccounts"), t("settingstabs.galleryInstallExtensions"), t("views.connectors.managePlugins")].join(" "),
  },
  { id: "plugins", label: t("settingstabs.plugins"), icon: "puzzle", words: t("settingstabs.galleryInstallExtensions") },
  { id: "keys", label: t("settingstabs.aiServices"), icon: "key", words: t("settingstabs.keysApiProvidersOpenaiAnthropic") },
  { id: "phone", label: t("settingstabs.phone"), icon: "smartphone", words: t("settingstabs.tailscalePairDevicesIphone") },
  { id: "channels", label: t("settingstabs.channels"), icon: "message", words: t("settingstabs.imessageTelegramWhatsappMessaging") },
  { id: "system", label: t("settingstabs.system"), icon: "monitor", words: t("settingstabs.daemonHealthEmergencyStopVersion") },
  { id: "repair", label: t("settingstabs.problems"), icon: "wrench", words: t("settingstabs.problemsWords") },
  { id: "diagnostics", label: t("settingstabs.diagnostics"), icon: "terminal", words: t("settingstabs.processesLogsDiskUsage") },
  { id: "speed", label: t("settingstabs.speed"), icon: "clock", words: t("settingstabs.performanceLatencySlowPercentilesP95") },
  { id: "licences", label: t("settingstabs.openSourceLicences"), icon: "file", words: t("settingstabs.aboutNoticesLicencesSoftware") },
];

// The settings as groups of rows (item 995, the owner's ask of 2026-11-05 for one plain sheet; item 999, a Mac's nav
// too; item 1336, grouped by what they are for): a row one page, so that a setting is found without knowing
// its section. On a phone a row has a line under its name that says what it holds; a Mac's nav shows the name alone.
// `value` names the row whose count or state shows at its right.
export const SETTINGS_GROUPS = [
  {
    title: null,
    rows: [
      { tab: "access", line: t("settingstabs.accessLine"), value: "access" },
      { tab: "general", line: t("settingstabs.namesNotificationsVoiceAndMessages") },
      { tab: "appearance", line: t("settingstabs.themesTypeAndColours"), value: "appearance" },
      { tab: "phone", line: t("settingstabs.dotOnYourPhones") },
      { tab: "snapshots", line: t("settingstabs.picturesOfYourScreenFor") },
    ],
  },
  {
    title: t("settingstabs.agents"),
    rows: [
      { tab: "agents", line: t("settingstabs.yourAgentsTheirTeamsAnd") },
      { tab: "websearch", line: t("settingstabs.howDotSearchesTheWeb") },
      { tab: "schedules", line: t("settingstabs.tasksDotStartsByItself"), value: "schedules" },
    ],
  },
  {
    title: t("settingstabs.connections"),
    rows: [
      { tab: "connectors", line: t("settingstabs.theAppsAndServicesDot") },
      { tab: "keys", line: t("settingstabs.theKeysOfTheAi") },
      { tab: "channels", line: t("settingstabs.imessageAndTheOtherWays") },
    ],
  },
  {
    title: t("settingstabs.maintenance"),
    rows: [
      { tab: "system", line: t("settingstabs.dotSHealthVersionAnd") },
      { tab: "repair", line: t("settingstabs.problemsLine") },
      { tab: "diagnostics", line: t("settingstabs.theProgramsDotRunsAnd") },
      { tab: "speed", line: t("settingstabs.whereTheSecondsOfDotS") },
    ],
  },
  {
    title: t("settingstabs.about"),
    rows: [{ tab: "licences", line: t("settingstabs.theSoftwareDotIsBuilt") }],
  },
];

// The pages only developer mode lists (item 3020): off, the settings' groups, the nav and the search leave them out (an
// address of one still opens it). The System page stays listed: it holds the emergency stop and the permissions.
const DEVELOPER_TABS = new Set(["repair", "diagnostics", "speed"]);

/** Whether the settings list the page `id` while developer mode is `developer`. */
export function listsTab(id, developer) {
  return developer || !DEVELOPER_TABS.has(id);
}

// The pages Access holds (item 2649, the owner's ask of 2026-12-05: one place per job): Access's rows open them
// (views/access.js), so the groups above have no row of their own for them. The settings' search still finds each, as a
// row under Access that shows only while it matches, and a page of them is Access's in the nav and the breadcrumb.
// Connect apps holds mail, app permissions and plugin management. Devices has its own row; Access still shows its state.
export const ACCESS_ROWS = [
  { tab: "memory", line: t("settingstabs.whatDotRemembers") },
  { tab: "rules", line: t("settingstabs.whatDotDoesWithoutAsking") },
  { tab: "vault", line: t("settingstabs.loginsCardsAndContactsDot") },
  { tab: "browser", line: t("settingstabs.dotSOwnChrome") },
];

/** The page whose row stands for the page `id` (item 2649): Access for a page Access holds, else the page itself. */
export function listedAs(id) {
  return id === "plugins" ? "connectors" : ACCESS_ROWS.some((row) => row.tab === id) ? "access" : id;
}

/** The page `id` (a tab of the settings), or undefined. */
export function tabOf(id) {
  return TABS.find((tab) => tab.id === id);
}

/** The address of the page `id`, with `rest` (a sub-address such as `/new` or an id) after it. */
export function settingsHref(id, rest = "") {
  return `#/settings/${id}${rest}`;
}

/**
 * The page an address (`location.hash`) is on: `#/settings/<page>` with any sub-address after it (a schedule's editor, a
 * plugin's page); null for any other address, and for the settings with no page named.
 */
export function tabAt(hash) {
  const path = hash.replace(/^#/, "").split("?")[0];
  const named = /^\/settings\/([a-z]+)(?:\/|$)/.exec(path);
  return named !== null && TABS.some((tab) => tab.id === named[1]) ? named[1] : null;
}

/**
 * Whether `tab` matches what the owner typed in the settings search: every word of `query` starts a word of the page's
 * name, its line or its search words.
 */
export function matchesSearch(tab, line, query) {
  const text = `${tab.label} ${line ?? ""} ${tab.words}`.toLowerCase();
  const found = text.split(/[^a-z0-9]+/);
  return query
    .toLowerCase()
    .split(/\s+/)
    .filter((word) => word !== "")
    .every((word) => found.some((candidate) => candidate.startsWith(word)));
}

/**
 * What the Memory row shows at its right (item 2297): `kept` (how many notes Dot keeps, or nothing) and, while notes about
 * you saved from a page wait for you to say whether they are right, a badge with how many. `page` is `GET /api/memories`.
 */
export function memoryValueNodes(page, kept) {
  if (page.to_check === 0) {
    return kept === "" ? [] : [kept];
  }
  const words = t("settingstabs.notesAboutYouToCheck", { count: page.to_check });
  const badge = el("span", { class: "badge b-warn memory-to-check", title: words, "aria-label": words }, String(page.to_check));
  return kept === "" ? [badge] : [kept, " ", badge];
}
