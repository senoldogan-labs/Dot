// The loader hooks of the tests that run two tabs of the page under Node (item 3073, tabs.js): a module of the page opened
// with `?tab=<name>` brings its own copy of every module it imports, as a tab of a browser does, so that two tabs share
// nothing but the database, the network and the window's events. The edges that need a page or a daemon (the
// requests, the toasts, the link facts, the stream's lives, the routes, the composer's drafts) are the stand-ins of `tabstubs/`.

const STUBBED = new Set(["api.js", "ui.js", "linkfacts.js", "state.js", "hop.js", "composer.js"]);

/** @param {string | undefined} url */
function tabOf(url) {
  return url === undefined ? null : new URL(url).searchParams.get("tab");
}

export async function resolve(specifier, context, nextResolve) {
  const tab = tabOf(context.parentURL);
  if (tab === null) {
    return nextResolve(specifier, context);
  }
  const found = await nextResolve(specifier, context);
  const url = new URL(found.url);
  if (url.protocol !== "file:" || !(url.pathname.includes("/static/js/") || url.pathname.includes("/tests/js/tabstubs/"))) {
    return found;
  }
  const name = url.pathname.slice(url.pathname.lastIndexOf("/") + 1);
  if (STUBBED.has(name)) {
    const stub = new URL(`./tabstubs/${name}`, import.meta.url);
    stub.searchParams.set("tab", tab);
    return { ...found, url: stub.href, shortCircuit: true };
  }
  url.searchParams.set("tab", tab);
  return { ...found, url: url.href, shortCircuit: true };
}
