// The service worker of the phone (and of any browser that installs Dot): the shell files are fetched from the
// network and kept as the fallback for when the Mac is out of reach, nothing under /api or /pages (the pages runs
// showed) is ever cached, and a push from the daemon becomes a notification whose tap opens the run.
//
// A page opened while the phone's network wakes (item 328) does not wait for it: when the network has not answered
// within NETWORK_WAIT_MS, the kept copy answers, and every file of that page comes from the same copy; after a newer
// build was noted (item 359), an opening waits for the network up to NEWER_WAIT_MS instead. The copies are kept by the
// build of the pages they are of (the daemon names it in BUILD_HEADER, kept_pages.py), one build at a time, so a page
// is never half one build and half another; the page then compares its build with the daemon's (state.js).
//
// A page opened while nothing is kept for it, and the network fails, is answered with the page this worker keeps when it
// installs (OFFLINE_PAGE): it says that the Mac cannot be reached and what to do about it.

// The worker's own global scope, named with its type for the checks (tsconfig.sw.json).
const worker = /** @type {ServiceWorkerGlobalScope} */ (/** @type {unknown} */ (self));

const PAGES_CACHE = "dot-pages-";
// A cache named for a build the network named after a copy of another build had answered (item 359). It holds nothing:
// its name outlives this service worker, which iOS stops between openings, and tells the next opening to wait for the
// network, so that the page and its files come from that build and are kept whole. Until then the copy stays as it is.
const NEWER_CACHE = "dot-newer-";
const BUILD_HEADER = "X-Dot-Pages";
const NETWORK_WAIT_MS = 200;
// How long an opening waits for the network after a newer build was noted (item 359): long enough for a slow network to
// answer, short enough that a Mac out of reach, whose connections hang rather than fail, leaves the copy to answer.
const NEWER_WAIT_MS = 5000;
const API_PREFIX = "/api";
const PAGES_PREFIX = "/pages/";
// The page answered when the phone cannot reach the Mac at all (item 381), with the sheets it is drawn with, kept
// when this worker installs: it is there before any page of Dot was kept, so it answers the first opening without a
// network too.
const OFFLINE_CACHE = "dot-offline";
const OFFLINE_PAGE = "/offline.html";
// The page a phone shows while Dot is out of reach, and what it draws with: Dot added to a home screen from it wears
// its own icon (items 501 and 550), not the letter iOS draws for an address with none.
const OFFLINE_FILES = [
  OFFLINE_PAGE,
  "/css/app.css",
  "/css/themes.css",
  "/icons/touch-icon-180.png",
  "/apple-touch-icon.png",
  "/manifest.webmanifest",
];

// The pages answered from a kept copy, by their client's id: the cache whose files they take.
const keptClients = new Map();

/** Keep the page a phone answers with when the Mac is out of reach, and the sheets it is drawn with. */
async function keepOffline() {
  const cache = await caches.open(OFFLINE_CACHE);
  await cache.addAll(OFFLINE_FILES);
}

worker.addEventListener("install", (event) => {
  event.waitUntil(keepOffline().then(() => worker.skipWaiting()));
});

// The caches of an earlier service worker go (`dot-shell-v1` kept files of every build in one); the page kept for a
// Mac out of reach stays (OFFLINE_CACHE), as it is of no build.
worker.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) =>
        Promise.all(
          names
            .filter(
              (name) =>
                name !== OFFLINE_CACHE && !name.startsWith(PAGES_CACHE) && !name.startsWith(NEWER_CACHE),
            )
            .map((name) => caches.delete(name)),
        ),
      )
      .then(() => worker.clients.claim()),
  );
});

/** Keep a copy of a file the network answered, in the cache `name`, which it makes when there is none yet: the copy of a
 * page's build is made by the page's own copy. */
async function keepIn(name, request, response) {
  if (!response.ok) {
    return;
  }
  const cache = await caches.open(name);
  await cache.put(request, response);
}

/** Keep a copy of a file the network answered, in the cache `name` as it stands, never making it: a cache a newer
 * build's copy took away (keepPage) would otherwise come back for one file of the build it replaced. */
async function keepInKept(name, request, response) {
  if (!response.ok || !(await caches.has(name))) {
    return;
  }
  const cache = await caches.open(name);
  await cache.put(request, response);
}

/** Keep a copy of a file the network answered, with the files of its build. */
async function keep(request, response) {
  const build = response.headers.get(BUILD_HEADER);
  if (build === null) {
    return;
  }
  await keepIn(`${PAGES_CACHE}${build}`, request, response);
}

/** Keep a file fetched for a page answered from its kept copy in that page's own cache, when the network names the same
 * build (a file of another build would make the page half one build and half another). */
async function keepWithPage(name, request, response) {
  const build = response.headers.get(BUILD_HEADER);
  if (build === null || `${PAGES_CACHE}${build}` !== name) {
    return;
  }
  await keepInKept(name, request, response);
}

/** Keep a copy of a page the network answered; the copies of every other build go, so the page's build is the one kept,
 * and so does the note of a newer build (NEWER_CACHE); the page kept for a Mac out of reach stays (OFFLINE_CACHE). */
async function keepPage(request, response) {
  const build = response.headers.get(BUILD_HEADER);
  await keep(request, response);
  if (build === null) {
    return;
  }
  const kept = `${PAGES_CACHE}${build}`;
  const names = await caches.keys();
  await Promise.all(names.filter((name) => name !== kept && name !== OFFLINE_CACHE).map((name) => caches.delete(name)));
}

/** The kept copy of `request` and the name of its cache, or null when none is kept. */
async function keptCopy(request) {
  for (const name of await caches.keys()) {
    const response = await (await caches.open(name)).match(request);
    if (response !== undefined) {
      return { name, response };
    }
  }
  return null;
}

/** Whether the network named a build after a copy of another had answered, which the next opening waits for up to
 * NEWER_WAIT_MS (item 359). */
async function newerNamed() {
  return (await caches.keys()).some((name) => name.startsWith(NEWER_CACHE));
}

/** Note the build `response` names when it is not the one of the copy `name`, which answered while the network woke,
 * and that copy is still kept. A page of the network's build kept since (keepPage) took the copy away and the note
 * with it: a late answer of an opening that hung meanwhile then has nothing older to note, and noted all the same it
 * stood for good, so that every later opening waited NEWER_WAIT_MS for the network (item 1072: the browser test of a
 * slow network failed three times in a day on it). */
async function noteNewer(name, response) {
  const build = response === undefined ? null : response.headers.get(BUILD_HEADER);
  if (build === null || `${PAGES_CACHE}${build}` === name || !(await caches.has(name))) {
    return;
  }
  await caches.open(`${NEWER_CACHE}${build}`);
}

/** A promise that resolves with `value` after `ms`. */
function after(ms, value) {
  return new Promise((resolve) => setTimeout(() => resolve(value), ms));
}

/**
 * A page opened: the network's answer when it comes within NETWORK_WAIT_MS, else the kept copy, whose files the page
 * then takes too; the kept copy also when the network fails, and the network's late answer when nothing is kept, but the
 * page kept for a Mac out of reach when the network fails and nothing is kept of this page. A late answer that names
 * another build than the copy's is noted, and the next opening waits for the network up to NEWER_WAIT_MS (item 359):
 * otherwise a phone whose network is always slower than NETWORK_WAIT_MS would open the build it first kept for ever.
 */
async function openPage(event) {
  /** @type {Promise<{ response: Response, error: undefined } | { response: undefined, error: unknown }>} */
  const answer = fetch(event.request).then(
    (response) => ({ response, error: undefined }),
    (error) => ({ response: undefined, error }),
  );
  const wait = (await newerNamed()) ? NEWER_WAIT_MS : NETWORK_WAIT_MS;
  const early = await Promise.race([answer, after(wait, null)]);
  if (early !== null && early.response !== undefined) {
    // The copy is kept for as long as the browser keeps this event (item 3086): an opening answered and then left at
    // once, as a locked phone leaves it, must still find the page kept when it opens offline.
    event.waitUntil(keepPage(event.request, early.response.clone()));
    return early.response;
  }
  const kept = await keptCopy(event.request);
  if (kept !== null) {
    keptClients.set(event.resultingClientId, kept.name);
    event.waitUntil(answer.then((late) => noteNewer(kept.name, late.response)));
    return kept.response;
  }
  const late = await answer;
  if (late.error !== undefined) {
    // Nothing is kept of this page: a page opened on the phone is answered with the one kept for a Mac out of reach,
    // and anything else fails as it did.
    const offline = event.request.mode === "navigate" ? await caches.match(OFFLINE_PAGE) : undefined;
    if (offline !== undefined) {
      return offline;
    }
    throw late.error;
  }
  event.waitUntil(keepPage(event.request, late.response.clone()));
  return late.response;
}

/** A file of a page: from the copy the page was answered from, else the network first and a copy kept, the copy when the
 * network fails (of that page's own build, nothing else, when the page was answered from its copy). Every copy is kept
 * for as long as the browser keeps this event (item 3086), and a file fetched for a page answered from a kept copy is
 * kept with that page: a module the copy lacked would otherwise be read from the network again at every opening, and be
 * missing when the phone opens the page offline. */
async function shellFile(event) {
  const name = keptClients.get(event.clientId);
  // The cache the page's copy was answered from may be gone since a newer build's copy took it (keepPage): its file is
  // then read from the network, and the cache is not made again for it.
  const cache = name === undefined || !(await caches.has(name)) ? null : await caches.open(name);
  const kept = cache === null ? undefined : await cache.match(event.request);
  if (kept !== undefined) {
    return kept;
  }
  try {
    const fresh = await fetch(event.request);
    event.waitUntil(
      name === undefined ? keep(event.request, fresh.clone()) : keepWithPage(name, event.request, fresh.clone()),
    );
    return fresh;
  } catch (error) {
    if (name !== undefined) {
      // A page answered from its copy keeps to that copy's build: the copy of another cache is not its file, and a page
      // is never half one build and half another (item 3086).
      throw error;
    }
    const copy = await caches.match(event.request);
    if (copy !== undefined) {
      return copy;
    }
    throw error;
  }
}

worker.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (
    event.request.method !== "GET" ||
    url.origin !== worker.location.origin ||
    url.pathname.startsWith(API_PREFIX) ||
    url.pathname.startsWith(PAGES_PREFIX)
  ) {
    return;
  }
  event.respondWith(event.request.mode === "navigate" ? openPage(event) : shellFile(event));
});

/** The push's message, or null when it carries none: a payload that is not JSON still says that Dot has news, so it
 * becomes the general notification rather than stopping the handler. */
function pushed(event) {
  if (event.data === null) {
    return null;
  }
  try {
    return event.data.json();
  } catch (error) {
    console.warn("Dot: a push whose payload is not JSON, shown as the general notification", error);
    return {};
  }
}

const pushInTurkish = new URL(worker.location.href).searchParams.get("lang") === "tr";
// The app icon a push wears: the one the page chose (appicon.js names it in this worker's address, item 2970).
const PUSH_ICONS = { minimal: "icons/icon-192.png", plush: "icons/plush/icon-192.png" };
// Only the object's own names count: `constructor` or `__proto__` in the address must not reach Object's.
const pushIconName = new URL(worker.location.href).searchParams.get("icon") ?? "minimal";
const pushIcon = Object.hasOwn(PUSH_ICONS, pushIconName) ? PUSH_ICONS[pushIconName] : PUSH_ICONS.minimal;

worker.addEventListener("push", (event) => {
  const message = pushed(event);
  if (message === null) {
    return;
  }
  const title = pushInTurkish && typeof message.title_tr === "string" ? message.title_tr : message.title;
  const body = pushInTurkish && typeof message.body_tr === "string" ? message.body_tr : message.body;
  event.waitUntil(
    worker.registration.showNotification(title || "Dot has news", {
      body,
      icon: pushIcon,
      badge: pushIcon,
      tag: message.route,
      data: { route: message.route },
    }),
  );
});

// What the worker tells a window of Dot it brought to the front for a tap on a notification: the route to open (main.js).
const OPEN_ROUTE = "dot:open-route";

// How long a window brought to the front has to say it opened the route it was told before it is sent there instead.
const OPENED_WAIT_MS = 1500;

/** Tell `client` to open `route`, and resolve whether it said it did within `OPENED_WAIT_MS`: Dot's own page answers
 * on the channel the message carries (main.js); a page that runs no script of Dot's (the page of a Mac out of reach,
 * served at Dot's own address) says nothing. */
function told(client, route) {
  return new Promise((resolve) => {
    const channel = new MessageChannel();
    const timer = setTimeout(() => resolve(false), OPENED_WAIT_MS);
    channel.port1.onmessage = () => {
      clearTimeout(timer);
      resolve(true);
    };
    client.postMessage({ type: OPEN_ROUTE, route }, [channel.port2]);
  });
}

/**
 * Bring Dot to the front at `route` (item 1070). A window of Dot that is open is brought to the front first, while the
 * tap still allows it: `WindowClient.navigate` first, as before, did nothing for a home-screen app of an iPhone in the
 * background, or failed and left it behind, so a tap opened neither the chat nor Dot. It is then told the route, which
 * Dot's own page opens itself and says so; a window that does not say so in time (the page of a Mac out of reach runs
 * no script of Dot's) is sent to the route. With no window of Dot open, one opens at the route.
 */
async function openAt(route) {
  const target = new URL(`/${route}`, worker.location.origin).href;
  const windows = await worker.clients.matchAll({ type: "window", includeUncontrolled: true });
  const open = windows.find((client) => "focus" in client);
  if (open === undefined) {
    return worker.clients.openWindow(target);
  }
  const front = await open.focus();
  if (await told(front, route)) {
    return front;
  }
  return front.navigate(target);
}

// What the worker tells a window of Dot of a notification the owner closed without a tap: the route it was for (main.js
// counts it, item 1743). A closed notification of a phone with no window of Dot open is not seen, and is counted as one
// that was let be.
const TELL_DISMISSED = "dot:tell-dismissed";

worker.addEventListener("notificationclose", (event) => {
  const route = event.notification.data?.route;
  if (typeof route !== "string" || !route.startsWith("#/")) {
    return;
  }
  event.waitUntil(
    worker.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windows) => {
      for (const client of windows) {
        client.postMessage({ type: TELL_DISMISSED, route });
      }
    }),
  );
});

worker.addEventListener("notificationclick", (event) => {
  event.notification.close();
  // A tap opens one of the page's own routes (`#/…`, as the daemon sends them); anything else opens the home.
  const given = event.notification.data?.route;
  event.waitUntil(openAt(typeof given === "string" && given.startsWith("#/") ? given : "#/runs"));
});
