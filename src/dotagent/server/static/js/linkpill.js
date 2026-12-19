// A link in a message: a short label, as text in a link's colour (prose.js), opened in a new window. The desktop
// shell hands that window to the default browser (`on_new_window` in the shell) and never shows the page in its own
// web view.

import { profileOf } from "./services.js";

// github.com/<owner>/<repo>/pull/<n> or /issues/<n>, whatever follows the number.
const GITHUB_NUMBER = /^https:\/\/github\.com\/[^/?#]+\/[^/?#]+\/(?:pull|issues)\/(\d+)(?=[/?#]|$)/i;
// A host a link names: letters, digits and hyphens, at least one dot, no address of a machine.
const HOST = /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$/;
const LABEL_LIMIT = 48;

/** The host of `href` without a leading "www.", or "" when it is not a site the link can name. */
function linkHost(href) {
  try {
    const host = new URL(href).hostname.toLowerCase().replace(/^www\./, "");
    return HOST.test(host) ? host : "";
  } catch {
    return "";
  }
}

/** Whether `words` are just the address, so the link names the site or the pull request instead. */
function bare(words, href) {
  const text = words.trim();
  if (text === "" || text === href) {
    return true;
  }
  try {
    return new URL(text).href === new URL(href).href;
  } catch {
    return false;
  }
}

/** The words of the link: the link's own words, or `#1001` for a GitHub pull request or issue, or the handle of an
 * account's page on a service Dot knows (services.js), or the site. */
function linkLabel(words, href) {
  const github = GITHUB_NUMBER.exec(href);
  if (github !== null && bare(words, href)) {
    return `#${github[1]}`;
  }
  const profile = profileOf(href);
  if (profile !== null && bare(words, href)) {
    return profile.handle;
  }
  if (!bare(words, href)) {
    const label = words.replace(/\s+/g, " ").trim();
    return label.length > LABEL_LIMIT ? `${label.slice(0, LABEL_LIMIT - 1)}…` : label;
  }
  const host = linkHost(href);
  return host === "" ? words.trim() : host;
}

/**
 * How one link is drawn and opened. `target` is a new window, which the shell opens in the browser; the page never
 * navigates its own view to it.
 * @param {{ value: string, href: string }} part
 */
export function pillFromPart(part) {
  return {
    label: linkLabel(part.value, part.href),
    href: part.href,
    host: linkHost(part.href),
    // The service whose account the link is the page of (the owner's look of 2026-11-28), drawn with its mark.
    service: profileOf(part.href)?.service ?? null,
    target: "_blank",
    rel: "noopener noreferrer nofollow",
    external: true,
  };
}
