// Two tabs of one browser, under Node (item 3073): each tab is its own copy of the page's modules (tabhooks.js), the
// browser's one IndexedDB (fakeidb.js) and the window's events are shared, and the daemon is `Daemon`, which starts a
// message once by its key as `server/sending.py` does. What a test sees is what a person sees: the rows a tab shows, what
// the database keeps, what the daemon recorded.

import { AsyncLocalStorage } from "node:async_hooks";
import { register } from "node:module";

import { FakeWorld } from "./fakeidb.js";

register("./tabhooks.js", import.meta.url);

// A timer belongs to the tab that made it (the async context a tab's code runs in): a tab that is closed is a killed page, which
// has no timer left and makes none, and a long wait (a lease of another tab's claim, a retry that backs off) does not keep the
// test process alive when the test is done. A short one is the test's own to wait for.
const inTab = new AsyncLocalStorage();
if (globalThis.dotTimersByTab !== true) {
  globalThis.dotTimersByTab = true;
  const set = globalThis.setTimeout;
  globalThis.setTimeout = Object.assign(
    (/** @type {any[]} */ ...args) => {
      const state = globalThis.dotTabs?.get(inTab.getStore());
      if (state !== undefined && state.open === false) {
        return set(() => {}, 0);
      }
      const timer = set(...args);
      if (typeof args[1] === "number" && args[1] > 5000) {
        timer.unref();
      }
      state?.timers.add(timer);
      return timer;
    },
    set,
  );
}

const JS = new URL("../../src/dotagent/server/static/js/", import.meta.url);

/** A daemon that records each key once and answers a repeat as it answered the first (`server/sending.py`). */
export class Daemon {
  constructor() {
    /** @type {Map<string, { path: string, body: any }>} */
    this.recorded = new Map();
    this.requests = [];
    this.lose = false;
    this.down = false;
  }

  /** @param {string} method @param {string} path @param {any} body */
  async answer(method, path, body) {
    this.requests.push({ method, path, key: body?.key ?? null });
    const key = body?.key ?? `${method} ${path} ${this.requests.length}`;
    if (this.down) {
      throw unreached();
    }
    if (!this.recorded.has(key)) {
      this.recorded.set(key, { path, body });
    }
    if (this.lose) {
      // The daemon took it and the answer never came.
      throw unreached();
    }
    return { id: `run_${key}` };
  }

  /** The words of the messages recorded, in the order they came. */
  words() {
    return [...this.recorded.values()].map((entry) => entry.body.text ?? entry.body.goal);
  }
}

function unreached() {
  const error = new Error("Dot could not be reached");
  Object.assign(error, { status: 0, name: "ApiError" });
  return error;
}

export class Browser {
  constructor() {
    this.world = new FakeWorld();
    this.daemon = new Daemon();
    this.online = true;
    this.visible = true;
    // Every browser of the file shares the map: a tab that outlives its test (a try again that was waiting) still finds itself.
    globalThis.dotTabs ??= new Map();
    /** @type {Map<string, any>} */
    this.tabs = globalThis.dotTabs;
    /** The listeners of the window and the document, each with the tab that made it: a tab that is closed hears no more. */
    this.listeners = [];
    /** The tab whose page is running now, for the listeners it makes. */
    this.running = "";
    globalThis.indexedDB = this.world.indexedDB;
    const self = this;
    const target = (/** @type {string} */ place) => ({
      addEventListener: (/** @type {string} */ type, /** @type {() => void} */ listener) => self.listeners.push({ tab: self.running, place, type, listener }),
      removeEventListener: () => {},
    });
    globalThis.window = target("window");
    globalThis.document = Object.assign(target("document"), {
      documentElement: {},
      get visibilityState() {
        return self.visible ? "visible" : "hidden";
      },
    });
    Object.defineProperty(globalThis, "navigator", {
      configurable: true,
      value: {
        get onLine() {
          return self.online;
        },
      },
    });
  }

  /** @param {string} place @param {string} type */
  fire(place, type) {
    for (const heard of this.listeners.filter((one) => one.place === place && one.type === type)) {
      if (this.tabs.get(heard.tab)?.open === true) {
        inTab.run(heard.tab, heard.listener);
      }
    }
  }

  /** The link goes away or comes back, as the window says. */
  setOnline(online) {
    this.online = online;
    this.fire("window", online ? "online" : "offline");
  }

  /**
   * A tab: its own copy of the outbox and the data cache, loaded as the page loads it. A tab that was killed and opened
   * anew is another name. `request` is what the tab asks, the daemon by default.
   * @param {string} name
   */
  async open(name) {
    const state = {
      open: true,
      toasts: [],
      lives: new Set(),
      timers: new Set(),
      waiting: 0,
      request: (/** @type {string} */ method, /** @type {string} */ path, /** @type {unknown} */ body) => this.daemon.answer(method, path, body),
    };
    this.tabs.set(name, state);
    this.running = name;
    const module = await import(new URL(`outbox.js?tab=${name}`, JS).href);
    // What the test calls of the tab runs as the tab: the timers it starts are the tab's.
    const outbox = Object.fromEntries(
      Object.entries(module).map(([key, value]) => [key, typeof value === "function" && !/^[A-Z]/.test(key) ? (/** @type {any[]} */ ...args) => inTab.run(name, () => value(...args)) : value]),
    );
    await outbox.loadOutbox();
    this.running = "";
    const rows = { current: /** @type {any[]} */ ([]) };
    outbox.onOutbox((entries) => {
      rows.current = entries;
    });
    return {
      name,
      outbox,
      state,
      /** What the tab shows of the outbox now. */
      shown: () => rows.current.map((entry) => entry.id).sort(),
      /** The tab is closed once what it was doing has settled: what it has not finished stays in the store, it hears
       * nothing more and sends nothing more. */
      close: async () => {
        await new Promise((resolve) => setTimeout(resolve, 40));
        state.open = false;
        for (const timer of state.timers) {
          clearTimeout(timer);
        }
        state.request = () => new Promise(() => {});
      },
    };
  }
}
