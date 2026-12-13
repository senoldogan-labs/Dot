// The outbox (item 1523): what the owner did with no link, kept in IndexedDB and sent once, in order, when the link is back.
// A message, an answer to an approval or a question, a Stop and a change of a chat's queue are the things it keeps. Each is
// kept with its key and its place in the order before anything is asked of the network, so it survives the page being
// killed; it is sent when the phone is online and the page in view (`online`, `visibilitychange`, the stream coming back,
// and a wait that grows while Dot cannot be reached), one chat's entries in the order they were made. A message goes with
// the key Dot starts a message once by (`server/sending.py`), so a send whose answer was lost, a page killed while it sent
// and a link that came back twice send it once. The rules are outboxrules.js; the daemon is not changed.
//
// The store is the outbox and a page's array is only its copy of it (item 3073): every change is a transaction on one
// entry (put, delete), never a rewrite of the whole store, so that two tabs of a browser that each keep a message keep both,
// and a tab claims an entry for sending in the store before it sends it, so that two do not send it twice. What the store
// did not take is not kept: a browser with no IndexedDB, one that fails and one that does not answer in time say so, as
// `NotKeptError`, and the message stays with the owner, in the box where they wrote it.

import { request, unreachable } from "./api.js";
import { canKeep, inTime, openDatabase } from "./datacache.js";
import { t } from "./i18n.js";
import { noteWaiting, phoneScreen } from "./linkfacts.js";
import { added, afterKill, claimable, claimed, entryOf, leaveOld, merged, nextDue, ofChat, sendAgain, settled, verdictOf, waitingCount } from "./outboxrules.js";
import { reconnectWait } from "./sseframes.js";
import { onLive } from "./state.js";
import { toast } from "./ui.js";

const STORE = "outbox";

/** @type {import("./outboxrules.js").Entry[]} */
let entries = [];
let seq = 0;
/** @type {Promise<void> | null} */
let loading = null;
let flushing = false;
let flushAgain = false;
let breaks = 0;
let timer = null;
let toldAbout = false;
const listeners = new Set();

function paint() {
  noteWaiting(waitingCount(entries));
  for (const listener of listeners) {
    listener(entries);
  }
}

/** @param {unknown} error */
function warn(error) {
  if (!toldAbout) {
    toldAbout = true;
    console.warn("the outbox could not be read or written", error);
  }
}

/** What the owner is told when a thing could not be kept to be sent later: it was not kept and it was not sent, and a
 * message is still in the box. */
export class NotKeptError extends Error {
  /** @param {import("./outboxrules.js").Entry["kind"]} kind */
  constructor(kind) {
    super(kind === "message" ? t("outbox.notKeptMessage") : t("outbox.notKept"));
    this.name = "NotKeptError";
  }
}

/** @template T @param {IDBRequest<T>} asked @returns {Promise<T>} */
function answered(asked) {
  return new Promise((resolve, reject) => {
    asked.onsuccess = () => resolve(asked.result);
    asked.onerror = () => reject(asked.error);
  });
}

/** Settles when the transaction has committed: what it wrote is all there; with an error or an abort, none of it is. */
function committed(transaction) {
  return new Promise((resolve, reject) => {
    transaction.oncomplete = () => resolve(undefined);
    transaction.onerror = () => reject(transaction.error);
    transaction.onabort = () => reject(transaction.error ?? new Error("the transaction was aborted"));
  });
}

/**
 * Run `work` on the outbox's store in one transaction: what it does is all kept or none of it. Settles with `{ value }`
 * once the transaction committed, or `null` when it did not: no IndexedDB, a failure, or no answer in time. A transaction
 * that did not answer in time is aborted (or never begun), so that what the owner was told was not kept does not appear in
 * the store later, to be sent behind their back.
 * @template T
 * @param {"readonly" | "readwrite"} mode
 * @param {(store: IDBObjectStore) => Promise<T>} work
 * @returns {Promise<{ value: T } | null>}
 */
async function transact(mode, work) {
  if (!canKeep()) {
    return null;
  }
  const gate = { over: false, abort: () => {} };
  const run = (async () => {
    const db = await openDatabase();
    if (gate.over) {
      throw new Error("the outbox gave up before the database answered");
    }
    const transaction = db.transaction(STORE, mode);
    gate.abort = () => transaction.abort();
    const done = committed(transaction);
    done.catch(() => {});
    const value = await work(transaction.objectStore(STORE));
    await done;
    return { value };
  })();
  const outcome = await inTime(
    run.catch((error) => {
      warn(error);
      return null;
    }),
    null,
  );
  if (outcome === null) {
    gate.over = true;
    try {
      gate.abort();
    } catch {
      // It had finished already: it committed, which the next read of the store shows, or it failed.
    }
  }
  return outcome;
}

/** Keep `entry`. An entry whose key is kept already is that one, and is not written over (another tab may have it on its
 * way). Settles with the entry the store holds for the key, or null when it kept nothing. */
async function persist(entry) {
  const done = await transact("readwrite", async (store) => {
    const found = await answered(store.get(entry.id));
    if (found !== undefined) {
      return found;
    }
    store.put(entry);
    return entry;
  });
  return done === null ? null : /** @type {import("./outboxrules.js").Entry} */ (done.value);
}

/** Write `entry` as it is now, if the store still holds it: another tab may have sent it, or the owner may have let it go
 * there, and it is not brought back. */
async function record(entry) {
  await transact("readwrite", async (store) => {
    if ((await answered(store.get(entry.id))) !== undefined) {
      store.put(entry);
    }
  });
}

/** Let go of an entry; whether the store did. */
async function erase(id) {
  return (
    (await transact("readwrite", async (store) => {
      store.delete(id);
    })) !== null
  );
}

/** Take an entry to send it, in the one transaction that decides which tab sends it: `{ won }` with the entry as it is on
 * its way; `{ other }` with the entry as the store holds it, when another tab has it on its way or the owner decided it
 * there, or null when it is gone; and null when the store did not answer. */
async function claim(id) {
  const done = await transact("readwrite", async (store) => {
    const found = await answered(store.get(id));
    if (found === undefined) {
      return { other: null };
    }
    if (!claimable(found, Date.now())) {
      return { other: found };
    }
    const mine = claimed(found, Date.now());
    store.put(mine);
    return { won: mine };
  });
  return done === null ? null : done.value;
}

/** Let go of the entry `id` and keep `entry` in its place, in one transaction (Send again); whether the store did. */
async function replace(id, entry) {
  return (
    (await transact("readwrite", async (store) => {
      store.delete(id);
      store.put(entry);
    })) !== null
  );
}

/** What the store holds now, or null when it could not be read. */
async function read() {
  const done = await transact("readonly", (store) => answered(store.getAll()));
  const found = done === null ? null : done.value;
  return Array.isArray(found) ? found.filter((entry) => entry !== null && typeof entry === "object" && typeof entry.id === "string") : null;
}

/** Take up what other tabs kept, and let go of what they sent or the owner discarded there (`merged`). */
async function adopt() {
  const stored = await read();
  if (stored === null) {
    return;
  }
  const next = merged(entries, stored, Date.now());
  if (next.length !== entries.length || next.some((entry, index) => entry.id !== entries[index].id)) {
    entries = next;
    paint();
  }
}

/** Load what is kept, once, and start answering the link's return. Settles when the entries are known. */
export function loadOutbox() {
  // The outbox is the phone's (item 1523): a page that is not a phone's touch screen sends at once, as it always did.
  if (!phoneScreen()) {
    return Promise.resolve();
  }
  if (loading === null) {
    loading = (async () => {
      const found = (await read()) ?? [];
      // What was on its way when a page was killed waits again, in the store too: its key makes a second send harmless.
      // What another tab claimed within its lease is left alone, in the store and here (`afterKill`).
      const kept = afterKill(found, Date.now());
      const reset = kept.filter((entry) => entry.state === "waiting" && found.find((was) => was.id === entry.id)?.state === "sending");
      await Promise.all(reset.map(record));
      entries = kept;
      seq = entries.reduce((highest, entry) => Math.max(highest, entry.seq), Date.now());
      await leaveWhatIsOld();
      paint();
      window.addEventListener("online", flush);
      document.addEventListener("visibilitychange", flush);
      onLive(flush);
      flush();
    })();
  }
  return loading;
}

/**
 * Run `listener` with the entries (all chats' entries) now and whenever they change. Returns the function that stops it.
 * @param {(entries: import("./outboxrules.js").Entry[]) => void} listener
 */
export function onOutbox(listener) {
  listeners.add(listener);
  listener(entries);
  return () => listeners.delete(listener);
}

/** How many entries wait to be sent, in all chats. */
export function waiting() {
  return waitingCount(entries);
}

/** Whether `chat` has an entry that waits or is on its way: what is done in it now goes behind them, to keep the order. */
function holds(chat) {
  return ofChat(entries, chat).some((entry) => entry.state === "waiting" || entry.state === "sending");
}

/**
 * Keep something done with no link, to be sent when it is back; returns the entry. It is shown, and the composer that made
 * it may be cleared, only once the store has it: when it could not be kept, nothing is, and `NotKeptError` says so.
 * @param {{ id?: string, kind: import("./outboxrules.js").Entry["kind"], chat: string, method: string, path: string, body: unknown, text?: string }} made
 * @returns {Promise<import("./outboxrules.js").Entry>}
 */
export async function keep(made) {
  await loadOutbox();
  // Over every chat and every tab, in the order they were made: not one count a tab began at its load.
  seq = Math.max(seq + 1, Date.now());
  const entry = entryOf({ ...made, id: made.id ?? crypto.randomUUID(), now: Date.now(), seq });
  const held = entries.find((have) => have.id === entry.id);
  if (held !== undefined) {
    return held;
  }
  // Written before it is shown, so that the row appears with the entry safe, and the composer that made it is cleared in
  // the same turn: Edit pressed on the row can never be answered by a box that is cleared after it.
  const stored = await persist(entry);
  if (stored === null) {
    throw new NotKeptError(entry.kind);
  }
  if (stored.state === "waiting") {
    entries = added(entries, stored);
    paint();
    flush();
  }
  return stored;
}

/**
 * Do `send`, which asks Dot, and when there is no link, or Dot cannot be reached, keep what it was for and say that it was:
 * `{ kept }` with the entry. What Dot refuses is thrown as it is. While an earlier thing of the same chat waits, this one
 * goes behind it without being tried, so that what the owner did is sent in the order they did it.
 * @template T
 * @param {{ id?: string, kind: import("./outboxrules.js").Entry["kind"], chat: string, method: string, path: string, body: unknown, text?: string }} made
 * @param {() => Promise<T>} send
 * @returns {Promise<T | { kept: import("./outboxrules.js").Entry }>}
 */
export async function viaOutbox(made, send) {
  if (!phoneScreen()) {
    return send();
  }
  await loadOutbox();
  if (!navigator.onLine || holds(made.chat)) {
    return { kept: await keep(made) };
  }
  try {
    return await send();
  } catch (error) {
    if (unreachable(error)) {
      return { kept: await keep(made) };
    }
    throw error;
  }
}

/** Say what came of an entry that the daemon answered for in words the owner reads (an answer to a card that was closed, a
 * change that Dot did not take). */
function say(verdict) {
  if (verdict.told === "expired") {
    toast("error", t("outbox.expired"));
  } else if (verdict.told === "answered") {
    toast("ok", t("outbox.answered"));
  } else if (verdict.told === "refused") {
    toast("error", verdict.why === "" ? t("outbox.refusedNoWhy") : t("outbox.refused", { why: verdict.why }));
  }
}

/** What waited more than a day is the owner's now (the daemon has forgotten its key): its row says so. */
async function leaveWhatIsOld() {
  const left = leaveOld(entries, Date.now(), t("outbox.left"));
  const changed = left.filter((entry, index) => entry !== entries[index]);
  if (changed.length > 0) {
    entries = left;
    paint();
    await Promise.all(changed.map(record));
  }
}

/** Send what is due, one entry at a time, until nothing is: the order of a chat is kept, a failure that may pass holds it. */
export async function flush() {
  if (flushing) {
    flushAgain = true;
    return;
  }
  flushing = true;
  clearTimeout(timer);
  try {
    await loadOutbox();
    do {
      flushAgain = false;
      for (;;) {
        await leaveWhatIsOld();
        await adopt();
        const next = nextDue(entries, { linkUp: navigator.onLine, visible: document.visibilityState === "visible" });
        if (next === null) {
          break;
        }
        const taken = await claim(next.id);
        if (taken === null) {
          // The store did not answer: nothing was claimed, so nothing is sent; try again.
          retryLater();
          return;
        }
        if ("other" in taken) {
          // Another tab sent it or has it on its way (it is not held here: it comes back if that tab is put away and its
          // lease is over), or the owner decided it there (what the store holds of it is what is held).
          const decided = taken.other !== null && taken.other.state !== "sending" ? taken.other : null;
          entries = entries.flatMap((entry) => (entry.id !== next.id ? [entry] : decided === null ? [] : [decided]));
          paint();
          continue;
        }
        entries = entries.map((entry) => (entry.id === next.id ? taken.won : entry));
        paint();
        /** @type {import("./outboxrules.js").Verdict} */
        let verdict;
        try {
          await request(next.method, next.path, next.body);
          verdict = verdictOf(next, { ok: true });
        } catch (error) {
          const status = error !== null && typeof error === "object" && "status" in error && typeof error.status === "number" ? error.status : 0;
          const message = error instanceof Error ? error.message : "";
          verdict = verdictOf(next, { status, message });
        }
        entries = settled(entries, next.id, verdict);
        if ("done" in verdict && "told" in verdict) {
          say(verdict);
        }
        paint();
        const after = entries.find((entry) => entry.id === next.id);
        await (after === undefined ? erase(next.id) : record(after));
        if ("again" in verdict) {
          // The link or the daemon is the trouble: wait, longer each time, and try again; nothing behind it goes first.
          retryLater();
          return;
        }
        breaks = 0;
      }
    } while (flushAgain);
  } finally {
    flushing = false;
  }
}

function retryLater() {
  clearTimeout(timer);
  timer = setTimeout(flush, reconnectWait(breaks));
  breaks += 1;
}

/** Send what waits at once, without waiting for the next try (Retry now). */
export function retryNow() {
  breaks = 0;
  return flush();
}

/** Say that the store did not take a change the owner asked for: nothing changed. */
function notChanged() {
  toast("error", t("outbox.notChanged"));
}

/** Let go of an entry (Discard); whether it went. */
export async function discard(id) {
  await loadOutbox();
  if (!(await erase(id))) {
    notChanged();
    return false;
  }
  entries = entries.filter((entry) => entry.id !== id);
  paint();
  return true;
}

/**
 * Take an entry back, to be edited: it leaves the outbox, and what the owner wrote is returned. Nothing is returned while
 * the entry stays, so that it is not both in the outbox and in the composer.
 * @returns {Promise<import("./outboxrules.js").Entry | null>}
 */
export async function takeBack(id) {
  await loadOutbox();
  const entry = entries.find((held) => held.id === id) ?? null;
  if (entry === null || entry.state === "sending") {
    return null;
  }
  return (await discard(id)) ? entry : null;
}

/** A message that was left or refused is sent again, under a new key (Send again). */
export async function again(id) {
  await loadOutbox();
  seq = Math.max(seq + 1, Date.now());
  const fresh = crypto.randomUUID();
  const next = sendAgain(entries, id, fresh, Date.now(), seq);
  const made = next.find((entry) => entry.id === fresh);
  if (made === undefined) {
    return;
  }
  if (!(await replace(id, made))) {
    notChanged();
    return;
  }
  entries = next;
  paint();
  flush();
}
