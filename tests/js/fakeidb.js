// A small IndexedDB for the tests that run the page's modules under Node (item 3073): the parts the outbox and the data
// cache use (open and upgrade, object stores with a key path, `get`, `getAll`, `put`, `delete`, `clear`, transactions that
// commit when nothing is left to do and roll back when aborted), and what a browser does that a bug can hide behind: every
// transaction runs alone and in order, as the transactions of two tabs of one browser do on the one database; values are
// copied in and out; a transaction that is aborted leaves nothing behind.
//
// Faults a test asks for: `hangOpen` (a database that never answers, as a Home Screen app just woken), `failWrites` (every
// write fails and the transaction aborts), `holdCommits` (a transaction does its work and never commits, until `release`).

/** @typedef {{ keyPath: string, rows: Map<string, unknown> }} Store */

class FakeRequest {
  constructor() {
    this.result = undefined;
    this.error = null;
    this.onsuccess = null;
    this.onerror = null;
  }
}

class FakeTransaction {
  /** @param {FakeDatabase} db @param {string[]} names @param {"readonly" | "readwrite"} mode */
  constructor(db, names, mode) {
    this.db = db;
    this.names = names;
    this.mode = mode;
    this.queue = [];
    this.undo = [];
    this.state = "waiting";
    this.pumping = false;
    this.error = null;
    this.oncomplete = null;
    this.onerror = null;
    this.onabort = null;
    db.world.enter(this);
  }

  /** @param {string} name */
  objectStore(name) {
    if (!this.names.includes(name)) {
      throw new DOMException(`no object store ${name} in this transaction`, "NotFoundError");
    }
    return new FakeObjectStore(this, name);
  }

  /** @param {() => unknown} run */
  request(run) {
    if (this.state === "finished") {
      throw new DOMException("the transaction has finished", "TransactionInactiveError");
    }
    const made = new FakeRequest();
    this.queue.push({ made, run });
    this.pump();
    return made;
  }

  start() {
    this.state = "active";
    this.pump();
  }

  pump() {
    if (this.state !== "active" || this.pumping) {
      return;
    }
    this.pumping = true;
    setImmediate(() => {
      this.pumping = false;
      this.step();
    });
  }

  step() {
    if (this.state !== "active") {
      return;
    }
    const next = this.queue.shift();
    if (next === undefined) {
      this.commit();
      return;
    }
    try {
      next.made.result = next.run();
    } catch (error) {
      next.made.error = error;
    }
    if (next.made.error !== null) {
      next.made.onerror?.({ target: next.made });
      this.abort(next.made.error);
      return;
    }
    next.made.onsuccess?.({ target: next.made });
    this.pump();
  }

  commit() {
    if (this.db.world.holdCommits) {
      this.state = "held";
      this.db.world.held.push(this);
      return;
    }
    this.finish();
    this.oncomplete?.({ target: this });
  }

  /** @param {unknown} [error] */
  abort(error) {
    if (this.state === "finished") {
      throw new DOMException("the transaction has finished", "InvalidStateError");
    }
    for (const undo of this.undo.reverse()) {
      undo();
    }
    this.error = error ?? null;
    this.db.world.held = this.db.world.held.filter((held) => held !== this);
    this.finish();
    if (error !== undefined) {
      this.onerror?.({ target: this });
    }
    this.onabort?.({ target: this });
  }

  finish() {
    this.state = "finished";
    this.db.world.leave(this);
  }
}

class FakeObjectStore {
  /** @param {FakeTransaction} tx @param {string} name */
  constructor(tx, name) {
    this.tx = tx;
    this.name = name;
  }

  get store() {
    return /** @type {Store} */ (this.tx.db.stores.get(this.name));
  }

  writes(change) {
    return this.tx.request(() => {
      if (this.tx.mode !== "readwrite") {
        throw new DOMException("a read-only transaction", "ReadOnlyError");
      }
      if (this.tx.db.world.failWrites) {
        throw new DOMException("the disk is full", "QuotaExceededError");
      }
      return change(this.store);
    });
  }

  /** @param {string} key */
  get(key) {
    return this.tx.request(() => structuredClone(this.store.rows.get(key)));
  }

  getAll() {
    return this.tx.request(() => structuredClone([...this.store.rows.values()]));
  }

  /** @param {Record<string, unknown>} value */
  put(value) {
    return this.writes((store) => {
      const key = /** @type {string} */ (value[store.keyPath]);
      const had = store.rows.has(key);
      const before = store.rows.get(key);
      store.rows.set(key, structuredClone(value));
      this.tx.undo.push(() => (had ? store.rows.set(key, before) : store.rows.delete(key)));
      return key;
    });
  }

  /** @param {string} key */
  delete(key) {
    return this.writes((store) => {
      const had = store.rows.has(key);
      const before = store.rows.get(key);
      store.rows.delete(key);
      if (had) {
        this.tx.undo.push(() => store.rows.set(key, before));
      }
      return undefined;
    });
  }

  clear() {
    return this.writes((store) => {
      const before = new Map(store.rows);
      store.rows.clear();
      this.tx.undo.push(() => {
        store.rows.clear();
        for (const [key, value] of before) {
          store.rows.set(key, value);
        }
      });
      return undefined;
    });
  }
}

class FakeDatabase {
  /** @param {FakeWorld} world @param {string} name @param {Map<string, Store>} stores */
  constructor(world, name, stores) {
    this.world = world;
    this.name = name;
    this.stores = stores;
    this.onversionchange = null;
    this.objectStoreNames = { contains: (/** @type {string} */ made) => stores.has(made) };
  }

  /** @param {string} name @param {{ keyPath: string }} options */
  createObjectStore(name, options) {
    this.stores.set(name, { keyPath: options.keyPath, rows: new Map() });
  }

  /** @param {string | string[]} names @param {"readonly" | "readwrite"} [mode] */
  transaction(names, mode = "readonly") {
    return new FakeTransaction(this, typeof names === "string" ? [names] : names, mode);
  }

  close() {}
}

/** The browser: one set of databases, shared by every page that opens them, and the order their transactions run in. */
export class FakeWorld {
  constructor() {
    /** @type {Map<string, { version: number, stores: Map<string, Store> }>} */
    this.databases = new Map();
    this.hangOpen = false;
    this.failWrites = false;
    this.holdCommits = false;
    /** @type {FakeTransaction[]} */
    this.held = [];
    /** @type {FakeTransaction | null} */
    this.running = null;
    /** @type {FakeTransaction[]} */
    this.waiting = [];
    this.indexedDB = {
      open: (/** @type {string} */ name, /** @type {number} */ version) => this.open(name, version),
    };
  }

  /** @param {FakeTransaction} tx */
  enter(tx) {
    this.waiting.push(tx);
    this.next();
  }

  /** @param {FakeTransaction} tx */
  leave(tx) {
    if (this.running === tx) {
      this.running = null;
    }
    this.next();
  }

  next() {
    if (this.running === null && this.waiting.length > 0) {
      this.running = /** @type {FakeTransaction} */ (this.waiting.shift());
      this.running.start();
    }
  }

  /** Let the transactions that were held commit. */
  release() {
    this.holdCommits = false;
    for (const tx of this.held.splice(0)) {
      tx.finish();
      tx.oncomplete?.({ target: tx });
    }
  }

  /** The rows of `store` of the database `name`, as they are kept now. */
  rows(store, name = "dot-cache") {
    return [...(this.databases.get(name)?.stores.get(store)?.rows.values() ?? [])];
  }

  open(name, version) {
    const request = new FakeRequest();
    if (this.hangOpen) {
      return request;
    }
    setImmediate(() => {
      let kept = this.databases.get(name);
      const db = new FakeDatabase(this, name, kept?.stores ?? new Map());
      request.result = db;
      if (kept === undefined || kept.version < version) {
        kept = { version, stores: db.stores };
        this.databases.set(name, kept);
        request.onupgradeneeded?.({ target: request });
      }
      request.onsuccess?.({ target: request });
    });
    return request;
  }
}
