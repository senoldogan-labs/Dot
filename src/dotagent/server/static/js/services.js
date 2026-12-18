// The services Dot knows by their address (the owner's look of 2026-11-28): a step on one of their pages is asked as
// "Allow Dot to post on X?" under the service's mark, and a link an agent wrote to an account's page shows inline as
// the service's mark and the account's handle. Only the services whose logo Dot carries on the web and on the phone
// (`assets/plugin_logos`, the app's PluginLogos) are known; a service is read from the address alone, never guessed
// from words. Pure, so it can be read alone (tests/js/services.test.js); `ServiceRules.swift` of DotEngine holds the
// same rules for the phone.

/**
 * @typedef {"x" | "github" | "linkedin" | "instagram"} ServiceKey
 * @typedef {{ name: string, logo: string, domains: readonly string[] }} Service
 * @typedef {{ service: ServiceKey, handle: string }} Profile
 */

/** @type {Readonly<Record<ServiceKey, Service>>} */
export const SERVICES = {
  x: { name: "X", logo: "x.svg", domains: ["x.com", "twitter.com"] },
  github: { name: "GitHub", logo: "github-icon.svg", domains: ["github.com"] },
  linkedin: { name: "LinkedIn", logo: "linkedin-icon.svg", domains: ["linkedin.com"] },
  instagram: { name: "Instagram", logo: "instagram-icon.svg", domains: ["instagram.com"] },
};

/** @type {readonly ServiceKey[]} */
const KEYS = ["x", "github", "linkedin", "instagram"];

// A handle as each service allows one, and the first parts of a path that are the service's own pages, not an account.
const HANDLE = {
  x: /^[A-Za-z0-9_]{1,15}$/,
  github: /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$/,
  linkedin: /^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$/,
  instagram: /^[A-Za-z0-9._]{1,30}$/,
};
const RESERVED = {
  x: new Set(["home", "explore", "search", "i", "settings", "messages", "notifications", "compose", "intent", "share", "hashtag", "login", "logout", "signup", "tos", "privacy", "jobs", "lists"]),
  github: new Set(["about", "apps", "codespaces", "collections", "customer-stories", "enterprise", "explore", "features", "issues", "login", "logout", "marketplace", "new", "notifications", "orgs", "organizations", "pricing", "pulls", "search", "security", "settings", "signup", "site", "sponsors", "team", "topics", "trending"]),
  linkedin: new Set(),
  instagram: new Set(["about", "accounts", "developer", "direct", "explore", "legal", "p", "reel", "reels", "stories", "tv"]),
};

/**
 * The service whose site `host` is (a known domain or a part of one), or null.
 * @param {string} host
 * @returns {ServiceKey | null}
 */
function serviceOfHost(host) {
  const bare = host.toLowerCase().replace(/\.$/, "");
  return KEYS.find((key) => SERVICES[key].domains.some((domain) => bare === domain || bare.endsWith(`.${domain}`))) ?? null;
}

/**
 * The URL `href` names, when it is a web address; null for anything else.
 * @param {string} href
 * @returns {URL | null}
 */
function webUrl(href) {
  if (!/^https?:\/\//i.test(href.trim())) {
    return null;
  }
  try {
    return new URL(href.trim());
  } catch {
    return null;
  }
}

/**
 * The service of the page `href` is on, or null when it is no web address or no known service's.
 * @param {string} href
 * @returns {ServiceKey | null}
 */
export function serviceOfUrl(href) {
  const url = webUrl(href);
  return url === null ? null : serviceOfHost(url.hostname);
}

/**
 * The account `href` is the page of: `x.com/<handle>`, `github.com/<user>`, `linkedin.com/in/<name>` or
 * `/company/<name>`, `instagram.com/<user>`, a slash at its end allowed; null for any other page (a post, a search, a
 * page of the service's own).
 * @param {string} href
 * @returns {Profile | null}
 */
export function profileOf(href) {
  const url = webUrl(href);
  if (url === null) {
    return null;
  }
  const service = serviceOfHost(url.hostname);
  if (service === null) {
    return null;
  }
  const parts = url.pathname.split("/").filter((part) => part !== "");
  const handle = service === "linkedin" ? (parts.length === 2 && (parts[0] === "in" || parts[0] === "company") ? parts[1] : null) : parts.length === 1 ? parts[0] : null;
  if (handle === null || !HANDLE[service].test(handle) || RESERVED[service].has(handle.toLowerCase())) {
    return null;
  }
  return { service, handle };
}

/**
 * What a step on a service does, by the policy's flags of it: a post, a message, or another action.
 * @param {readonly string[]} flags
 * @returns {"post" | "message" | "act"}
 */
export function serviceAction(flags) {
  if (flags.includes("public_post")) {
    return "post";
  }
  if (flags.includes("message_send") || flags.includes("external_send")) {
    return "message";
  }
  return "act";
}

/**
 * The approvals "Allow all" answers with the one shown (`shown`): the pending approvals of its run among `asks`, in
 * their order, each one the owner could also allow always in the chat (`rememberable`: never money, a credential, a
 * password manager's fill, Dot's own files, a step of Dot's own initiative or a kept one). Empty when fewer than two,
 * or when the one shown is not one of them: each of those is answered alone.
 * @template {{ id: string, runId: string, pending: boolean, rememberable: boolean }} T
 * @param {T} shown
 * @param {readonly T[]} asks
 * @returns {T[]}
 */
export function allowAllGroup(shown, asks) {
  if (!shown.pending || !shown.rememberable) {
    return [];
  }
  const group = asks.filter((ask) => ask.pending && ask.rememberable && ask.runId === shown.runId);
  return group.length >= 2 && group.some((ask) => ask.id === shown.id) ? group : [];
}
