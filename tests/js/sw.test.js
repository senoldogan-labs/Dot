// The service worker's copies (sw.js, item 3086): every copy a fetch answer starts is handed to the event, so the browser
// waits for it before it stops the worker, and a file a page answered from a kept copy fetches is kept with that page (a
// module the copy lacked was read from the network at every opening, and was missing offline). The worker is a classic
// script of the browser's, so it runs here in a sandbox of its own, handed the fetch events a browser hands it.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const SOURCE = readFileSync(new URL("../../src/dotagent/server/static/sw.js", import.meta.url), "utf8");
const ORIGIN = "https://dot.test";
const BUILD = "b1";
const PAGES = "dot-pages-";

/** The address a cache keeps a request under: the document's, without its fragment. */
function keyOf(request) {
  const url = new URL(request.url);
  url.hash = "";
  return url.href;
}

/** A page or a file as the worker asks for it: what a fetch event carries, without a browser's own Request. */
function asked(path, mode) {
  return { url: `${ORIGIN}${path}`, method: "GET", mode };
}

/** Caches as the worker uses them, with the writes held until they are let go: whether the event waited for one is a
 * question about the order of these. Once let go, every write lands as it is made, so a write the worker starts a turn
 * late still lands and no test hangs on the order of a turn. */
function fakeCaches() {
  /** @type {Map<string, Map<string, Response>>} */
  const stores = new Map();
  /** @type {Array<() => void>} */
  const held = [];
  let released = false;
  const cacheOf = (name) => {
    if (!stores.has(name)) {
      stores.set(name, new Map());
    }
    const files = stores.get(name);
    return {
      async match(request) {
        return files.get(keyOf(request));
      },
      put(request, value) {
        files.set(keyOf(request), value);
        return new Promise((resolve) => {
          if (released) {
            resolve(undefined);
            return;
          }
          held.push(() => resolve(undefined));
        });
      },
    };
  };
  return {
    stores,
    cacheOf,
    /** Put a file in `name` as an earlier opening kept it, not held like a write the worker makes. */
    seed(name, path, value) {
      cacheOf(name).match({ url: `${ORIGIN}${path}` });
      stores.get(name)?.set(`${ORIGIN}${path}`, value);
    },
    /** Let every write handed to a cache land, now and later. */
    release() {
      released = true;
      for (const write of held.splice(0)) {
        write();
      }
    },
    async open(name) {
      return cacheOf(name);
    },
    async keys() {
      return [...stores.keys()];
    },
    async has(name) {
      return stores.has(name);
    },
    async delete(name) {
      return stores.delete(name);
    },
    async match(request) {
      const key = keyOf(request);
      for (const files of stores.values()) {
        const found = files.get(key);
        if (found !== undefined) {
          return found;
        }
      }
      return undefined;
    },
  };
}

/**
 * The worker, run as the browser runs it: its own global scope, with the caches and the network given here.
 * @param {(request: {url: string, method: string, mode: string}) => Response} answer what the network answers
 */
function worker(answer) {
  const caches = fakeCaches();
  /** @type {Map<string, (event: any) => void>} */
  const listeners = new Map();
  const location = new URL(`${ORIGIN}/sw.js`);
  const scope = {
    location,
    addEventListener(type, handler) {
      listeners.set(type, handler);
    },
    skipWaiting: async () => undefined,
    clients: { claim: async () => undefined },
  };
  const context = vm.createContext({
    caches,
    console,
    fetch: async (request) => answer(request),
    location,
    self: scope,
    MessageChannel,
    Request,
    Response,
    URL,
    URLSearchParams,
    clearTimeout,
    setTimeout,
  });
  new vm.Script(SOURCE, { filename: "sw.js" }).runInContext(context);
  return {
    caches,
    /**
     * Hand the worker a fetch event, as the browser does, and settle with the answer it gave and the writes it started.
     * @param {{url: string, method: string, mode: string}} request
     * @param {string | undefined} clientId the client that asked, for a page answered from a kept copy
     */
    async fetch(request, clientId) {
      /** @type {Promise<unknown>[]} */
      const waits = [];
      const event = {
        request,
        clientId,
        resultingClientId: clientId,
        waits,
        /** @type {Promise<Response> | undefined} */
        answer: undefined,
        waitUntil(promise) {
          waits.push(promise);
        },
        respondWith(promise) {
          event.answer = promise;
        },
      };
      const handler = listeners.get("fetch");
      assert.ok(handler !== undefined, "the worker answers fetch events");
      handler(event);
      assert.ok(event.answer !== undefined, "the worker answered");
      return { waits, response: await event.answer };
    },
  };
}

test("a file the network answers is kept for as long as the browser keeps the event", async () => {
  const { caches, fetch } = worker(() => new Response("run", { headers: { "x-dot-pages": BUILD } }));
  const { waits, response } = await fetch(asked("/js/views/run.js", "no-cors"), undefined);
  assert.equal(await response.text(), "run");
  assert.equal(waits.length, 1, "the copy is handed to the event");
  let settled = false;
  const kept = waits[0].then(() => {
    settled = true;
  });
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.equal(settled, false, "the event waits for the write, not just for the fetch");
  caches.release();
  await kept;
  assert.equal(caches.stores.get(`${PAGES}${BUILD}`)?.size, 1, "the file is in the cache once the event settles");
});

test("a file a page answered from its copy fetches is kept with that page", async () => {
  const { caches, fetch } = worker((request) => {
    if (request.url === `${ORIGIN}/`) {
      throw new TypeError("a Mac out of reach");
    }
    return request.url.includes("other")
      ? new Response("other", { headers: { "x-dot-pages": "b2" } })
      : new Response("run", { headers: { "x-dot-pages": BUILD } });
  });
  caches.seed(`${PAGES}${BUILD}`, "/", new Response("<html></html>", { headers: { "x-dot-pages": BUILD } }));
  // The page is answered from its kept copy, the Mac being out of reach, and its files then come from that copy's build.
  const opening = await fetch(asked("/", "navigate"), "phone");
  assert.equal(await opening.response.text(), "<html></html>", "the page came from the copy");

  const own = await fetch(asked("/js/views/run.js", "no-cors"), "phone");
  assert.equal(own.waits.length, 1, "the module's copy is handed to the event");
  caches.release();
  await Promise.all(own.waits);
  assert.equal(
    caches.stores.get(`${PAGES}${BUILD}`)?.has(`${ORIGIN}/js/views/run.js`),
    true,
    "the module the copy lacked is kept with the page",
  );

  const other = await fetch(asked("/js/views/other.js", "no-cors"), "phone");
  caches.release();
  await Promise.all(other.waits);
  assert.equal(
    caches.stores.get(`${PAGES}${BUILD}`)?.has(`${ORIGIN}/js/views/other.js`),
    false,
    "a file of another build is not kept with the page",
  );
});

test("the page an opening answers with is kept for as long as the browser keeps the event", async () => {
  const { caches, fetch } = worker(() => new Response("<html></html>", { headers: { "x-dot-pages": BUILD } }));
  const { waits, response } = await fetch(asked("/", "navigate"), "phone");
  assert.equal(await response.text(), "<html></html>");
  assert.equal(waits.length, 1, "the page's copy is handed to the event");
  caches.release();
  await Promise.all(waits);
  assert.equal(
    caches.stores.get(`${PAGES}${BUILD}`)?.has(`${ORIGIN}/`),
    true,
    "the page is in the cache once the event settles",
  );
});

test("a file a page answered from its copy lacks is not answered from another build's copy", async () => {
  const { caches, fetch } = worker(() => {
    throw new TypeError("a Mac out of reach");
  });
  caches.seed(`${PAGES}${BUILD}`, "/", new Response("<html></html>", { headers: { "x-dot-pages": BUILD } }));
  caches.seed(`${PAGES}b9`, "/js/views/run.js", new Response("old", { headers: { "x-dot-pages": "b9" } }));
  const opening = await fetch(asked("/", "navigate"), "phone");
  assert.equal(await opening.response.text(), "<html></html>", "the page came from the copy");
  await assert.rejects(
    fetch(asked("/js/views/run.js", "no-cors"), "phone"),
    /a Mac out of reach/,
    "a file of another build is not this page's file",
  );
});

test("a cache a newer build's page took away is not made again for one file of the old build", async () => {
  const { caches, fetch } = worker((request) => {
    if (request.url === `${ORIGIN}/`) {
      throw new TypeError("a Mac out of reach");
    }
    return new Response("run", { headers: { "x-dot-pages": BUILD } });
  });
  caches.seed(`${PAGES}${BUILD}`, "/", new Response("<html></html>", { headers: { "x-dot-pages": BUILD } }));
  await fetch(asked("/", "navigate"), "phone");
  // The copy of that build goes, as the page of a newer build takes it away (keepPage).
  await caches.delete(`${PAGES}${BUILD}`);
  const file = await fetch(asked("/js/views/run.js", "no-cors"), "phone");
  caches.release();
  await Promise.all(file.waits);
  assert.equal(await file.response.text(), "run", "the file came from the network");
  assert.equal(caches.stores.has(`${PAGES}${BUILD}`), false, "the cache is not made again for one file");
});
