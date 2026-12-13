// The rules of the outbox (item 1523): what the phone did with no link is kept and sent once, in order, when the link comes
// back. Pure, so that they run under Node without a page: outbox.js keeps the entries in IndexedDB and does the asking.
// An entry goes with the key the daemon starts a message once by
// (`server/sending.py`: a key is kept a day, a repeat is answered with what the first made, 409 while the first is under
// way), so an answer that was lost after the daemon took it, a page killed while it sent and a link that came back twice
// send it once.


/** How long the daemon keeps a message's key: a message that waited as long is the owner's to send again. */
export const DAY_MS = 24 * 60 * 60 * 1000;

/**
 * What the outbox holds.
 * @typedef {object} Entry
 * @property {string} id the entry's own key; for a message, the key the daemon dedupes it by
 * @property {"message" | "answer" | "stop" | "queue"} kind what was done: a message sent (a new run, a steer, a place in
 *   the queue), an answer to an approval or a question, a Stop, a change of the chat's queue
 * @property {string} chat the chat it belongs to (its thread); the order is kept for each
 * @property {string} method
 * @property {string} path the API path it is sent to
 * @property {unknown} body what it is sent with, the key among it for a message
 * @property {string} text a message's words, as the owner wrote them, for the row that shows it; "" for the others
 * @property {number} seq the order it was made in, over every chat
 * @property {number} madeAt when it was made (ms)
 * @property {number} tries how many times it was sent
 * @property {number} [sentAt] when a tab began to send it (ms): a tab that claims an entry for sending says so in the store,
 *   so that another tab of the same browser does not send it too, until `SENDING_LEASE_MS` has passed (item 3073)
 * @property {number} [failures] the failures in a row that count toward giving up (item 2108): not a 409 "being sent
 *   already", which is waited out; none on an entry kept before it was counted
 * @property {"waiting" | "sending" | "left" | "refused"} state `left`: it waited more than a day, so the daemon has
 *   forgotten its key and the owner decides; `refused`: the daemon would not take it, `why` says why
 * @property {string} [why] the daemon's words, or the page's, for a `refused` or `left` entry
 */

/**
 * A new entry.
 * @param {{ id: string, kind: Entry["kind"], chat: string, method: string, path: string, body: unknown, text?: string, now: number, seq: number }} made
 * @returns {Entry}
 */
export function entryOf(made) {
  return {
    id: made.id,
    kind: made.kind,
    chat: made.chat,
    method: made.method,
    path: made.path,
    body: made.body,
    text: made.text ?? "",
    seq: made.seq,
    madeAt: made.now,
    tries: 0,
    failures: 0,
    state: "waiting",
  };
}

/**
 * The entries after `entry` was added: one send for one key, so an entry whose key is there already (the same message
 * made twice) is not added again.
 * @param {Entry[]} entries
 * @param {Entry} entry
 * @returns {Entry[]}
 */
export function added(entries, entry) {
  return entries.some((held) => held.id === entry.id) ? entries : [...entries, entry];
}

/** How long an entry that a tab claimed for sending stays that tab's: a write the outbox keeps gives up after 30 s
 * (`retryrules.js`), so a claim older than twice that belongs to a tab that was put away or killed while it sent. */
export const SENDING_LEASE_MS = 60_000;

/**
 * Whether a tab may claim `entry`, as the store holds it, to send it: it waits, or a tab claimed it and has held it past
 * the lease. What is `left` or `refused` is the owner's and what is `sending` within its lease is another tab's.
 * @param {Entry} entry
 * @param {number} now
 */
export function claimable(entry, now) {
  return entry.state === "waiting" || (entry.state === "sending" && now - (entry.sentAt ?? 0) > SENDING_LEASE_MS);
}

/**
 * `entry` as it is when a tab claims it to send it: on its way, one more try, and when it began.
 * @param {Entry} entry
 * @param {number} now
 * @returns {Entry}
 */
export function claimed(entry, now) {
  return { ...entry, state: "sending", tries: entry.tries + 1, sentAt: now };
}

/**
 * When the lease of the claim `entry` holds ends: the first moment (ms) at which another tab may claim it. A tab that sees a
 * claim of another tab wakes then (item 3073), because nothing else is bound to.
 * @param {Entry} entry
 */
export function leaseEnd(entry) {
  return (entry.sentAt ?? 0) + SENDING_LEASE_MS + 1;
}

/**
 * Whether `entry`, as the store holds it, is on its way in a tab within its lease: it is not to be taken back, discarded or
 * written over by another tab (item 3073).
 * @param {Entry} entry
 * @param {number} now
 */
export function liveClaim(entry, now) {
  return entry.state === "sending" && !claimable(entry, now);
}

/**
 * Whether `now` is the state of the entry that `was` was read as: it has not been claimed, settled or left since (item 3073).
 * A tab writes a change of an entry only over the state it made the change from.
 * @param {Entry} now
 * @param {Entry} was
 */
export function sameClaim(now, was) {
  return now.state === was.state && now.sentAt === was.sentAt && now.tries === was.tries;
}

/**
 * What a tab holds after it read the store (item 3073), when other tabs of the browser keep, send and let go of entries
 * too: the store is what is true. An entry it holds and the store no longer does is let go (another tab sent it, or the owner
 * discarded it there), and one the store holds and it does not is taken up; one the store holds in another state than the
 * tab's copy (another tab claimed it, or the owner decided it there) is the store's. An entry that another tab is sending
 * within its lease stays here as `sending`, so that it holds back the later entries of its chat (`nextDue`) and the owner is
 * not told it is waiting; one whose lease is over waits again. An entry this tab is sending (`mine`) is never let go or
 * changed: this tab is the one that settles it.
 * @param {Entry[]} held
 * @param {Entry[]} stored
 * @param {number} now
 * @param {string | null} [mine] the id of the entry this tab is sending now
 * @returns {Entry[]}
 */
export function merged(held, stored, now, mine = null) {
  const have = new Map(held.map((entry) => [entry.id, entry]));
  const still = held.flatMap((entry) => {
    if (entry.id === mine) {
      return [entry];
    }
    const found = stored.find((one) => one.id === entry.id);
    if (found === undefined) {
      return [];
    }
    const view = lapsed(found, now);
    return [sameClaim(view, entry) ? entry : view];
  });
  const taken = stored.filter((entry) => !have.has(entry.id) && entry.id !== mine).map((entry) => lapsed(entry, now));
  return [...still, ...taken];
}

/**
 * `entry` as a tab that did not claim it sees it: a claim whose lease is over waits again.
 * @param {Entry} entry
 * @param {number} now
 * @returns {Entry}
 */
function lapsed(entry, now) {
  return entry.state === "sending" && claimable(entry, now) ? { ...entry, state: /** @type {const} */ ("waiting") } : entry;
}

/**
 * Whether an entry has waited so long that the daemon has forgotten its key: sending it again could make a second message.
 * @param {Entry} entry
 * @param {number} now
 */
export function tooOld(entry, now) {
  return entry.state === "waiting" && now - entry.madeAt > DAY_MS;
}

/**
 * The entries that have waited more than a day become `left` for the owner, with the words that say so; the others are as
 * they were.
 * @param {Entry[]} entries
 * @param {number} now
 * @param {string} words
 * @returns {Entry[]}
 */
export function leaveOld(entries, now, words) {
  return entries.map((entry) => (tooOld(entry, now) ? { ...entry, state: /** @type {const} */ ("left"), why: words } : entry));
}

/**
 * The entry to send next, or null: none while the phone has no link or the page is out of view; each chat's entries go in
 * the order they were made, the one that waits at the head of its chat holding the ones behind it, and so does an entry that
 * is on its way (in this tab or, within its lease, in another: item 3073), so that the next of its chat is not sent before
 * it is settled (an entry that is `left` or `refused` does not hold, it is not waiting any more); of the chats' heads the
 * oldest goes first.
 * @param {Entry[]} entries
 * @param {{ linkUp: boolean, visible: boolean }} facts
 * @returns {Entry | null}
 */
export function nextDue(entries, facts) {
  if (!facts.linkUp || !facts.visible) {
    return null;
  }
  const onItsWay = new Set(entries.filter((entry) => entry.state === "sending").map((entry) => entry.chat));
  /** @type {Map<string, Entry>} */
  const heads = new Map();
  for (const entry of [...entries].sort((a, b) => a.seq - b.seq)) {
    if (entry.state === "waiting" && !heads.has(entry.chat) && !onItsWay.has(entry.chat)) {
      heads.set(entry.chat, entry);
    }
  }
  let first = null;
  for (const head of heads.values()) {
    if (first === null || head.seq < first.seq) {
      first = head;
    }
  }
  return first;
}

// What the daemon says (`server/sending.py`) while the first sending of a message is still under way: the one 409 of a message
// that passes with time. Every other 409 of the routes a message goes by (a steer to a run that has ended, a next run in a
// chat that has one at work) is Dot's refusal, and asking again for a day does not change it.
export const SENDING_ALREADY = "the message is being sent already";

/**
 * Whether `message`, what a 409 said, is the daemon's word that the first sending of the message is still under way.
 * @param {string | undefined} message
 */
export function sendingAlready(message) {
  return typeof message === "string" && message.toLowerCase().includes(SENDING_ALREADY);
}

/** The most tries an entry gets when Dot answered with a failure that may pass (a 5xx, 408, 429), as on the phone (item 2108). */
export const MOST_ANSWERED = 3;
/** The most tries an entry gets when no answer came while the browser was online, as on the phone (item 2108). */
export const MOST_UNANSWERED = 5;

/**
 * What came of sending an entry, and what is done about it.
 * @typedef {{ done: true } | { done: true, told: "expired" | "answered" | "gone" } | { done: true, told: "refused", why: string } | { again: true, counted?: boolean } | { refused: true, why: string }} Verdict
 */

/**
 * What the daemon's answer to an entry means. `status` is 0 for no answer at all (the link, the daemon down, a read that
 * ran out of time).
 * - It took it (`ok`): done.
 * - 507 or 413: they do not pass by asking again: the entry stays, refused, with Dot's words (item 2108).
 * - No answer, 408, 429, a 5xx: the link or the daemon is the trouble and may pass: the entry waits, and holds the ones
 *   behind it, for `MOST_ANSWERED` tries (`MOST_UNANSWERED` with no answer at all); then it stays, refused, with the words.
 * - 409 on a message that says it is being sent already: the daemon is still sending the first of it: it waits it out.
 *   Any other 409 on a message is Dot's refusal (a run that has ended, a chat with a run at work): the message stays, with
 *   Dot's words, and does not hold the next.
 * - 409 or 404 on an answer: the card is closed already, expired or answered on the Mac: told, and done.
 * - 409 or 404 on a Stop or a change of the queue: there was nothing left to stop or change: done.
 * - Any other refusal of a message: the daemon will not take it, whatever is tried: it stays, with its words, and does not
 *   hold the next. Of an answer, a Stop or a change of the queue, which have no row to stay in: it is told, and let go.
 * @param {Entry} entry
 * @param {{ ok: true } | { ok?: false, status: number, message?: string }} outcome
 * @returns {Verdict}
 */
export function verdictOf(entry, outcome) {
  if (outcome.ok === true) {
    return { done: true };
  }
  const status = outcome.status;
  // This failure is the entry's `failures + 1`-th in a row (item 2108): a failure that will not pass by asking again
  // (507, the Mac's disk below the floor Dot keeps free; 413, too large) is the owner's at once, and one that does not
  // pass in a few tries is theirs then, with Dot's words and Send again: never a message that waits unseen.
  const failures = (entry.failures ?? 0) + 1;
  if (status === 507 || status === 413) {
    return { refused: true, why: outcome.message ?? "" };
  }
  if (status === 0) {
    return failures < MOST_UNANSWERED ? { again: true, counted: true } : { refused: true, why: outcome.message ?? "" };
  }
  if (status === 408 || status === 429 || status >= 500) {
    return failures < MOST_ANSWERED ? { again: true, counted: true } : { refused: true, why: outcome.message ?? "" };
  }
  if (status === 409 && entry.kind === "message") {
    return sendingAlready(outcome.message) ? { again: true } : { refused: true, why: outcome.message ?? "" };
  }
  if (status === 409 || status === 404) {
    if (entry.kind === "answer") {
      return { done: true, told: status === 404 ? "expired" : "answered" };
    }
    if (entry.kind === "message") {
      return { refused: true, why: outcome.message ?? "" };
    }
    return { done: true, told: "gone" };
  }
  return entry.kind === "message" ? { refused: true, why: outcome.message ?? "" } : { done: true, told: "refused", why: outcome.message ?? "" };
}

/**
 * The entries after an entry was sent and `verdict` came of it.
 * @param {Entry[]} entries
 * @param {string} id
 * @param {Verdict} verdict
 * @returns {Entry[]}
 */
export function settled(entries, id, verdict) {
  if ("done" in verdict) {
    return entries.filter((entry) => entry.id !== id);
  }
  return entries.map((entry) => {
    if (entry.id !== id) {
      return entry;
    }
    if ("refused" in verdict) {
      return { ...entry, state: /** @type {const} */ ("refused"), why: verdict.why };
    }
    // A failure that counts toward giving up raises the count; a message still being sent on the Mac does not.
    const failures = (entry.failures ?? 0) + (verdict.counted === true ? 1 : 0);
    return { ...entry, state: /** @type {const} */ ("waiting"), failures };
  });
}

/**
 * The entries a message becomes when the owner presses Send again on one that was `left` or `refused`: a new key, since the
 * daemon may have forgotten the old one; the others are as they were. `fresh` is the new key.
 * @param {Entry[]} entries
 * @param {string} id
 * @param {string} fresh
 * @param {number} now
 * @param {number} seq
 * @returns {Entry[]}
 */
export function sendAgain(entries, id, fresh, now, seq) {
  return entries.map((entry) => {
    if (entry.id !== id || (entry.state !== "left" && entry.state !== "refused")) {
      return entry;
    }
    const body =
      entry.body !== null && typeof entry.body === "object" && "key" in entry.body ? { ...entry.body, key: fresh } : entry.body;
    return { ...entry, id: fresh, body, state: /** @type {const} */ ("waiting"), madeAt: now, seq, tries: 0, failures: 0, why: undefined };
  });
}

/**
 * How many entries wait to be sent: what the line under the bar counts (an entry on its way counts too; one that is `left`
 * or `refused` is the owner's and is not a thing that waits for the link).
 * @param {Entry[]} entries
 */
export function waitingCount(entries) {
  return entries.filter((entry) => entry.state === "waiting" || entry.state === "sending").length;
}

/**
 * The entries of one chat, in the order they were made.
 * @param {Entry[]} entries
 * @param {string} chat
 */
export function ofChat(entries, chat) {
  return entries.filter((entry) => entry.chat === chat).sort((a, b) => a.seq - b.seq);
}

/**
 * What a page that opens takes of the store (item 3073): an entry that was `sending` and whose lease is over (its tab was
 * killed or put away while it sent; `claimable`) waits again, its key making a second send harmless if the daemon took the
 * first. One that another tab claimed within its lease stays `sending`, as it is in the store: it is not written over, it
 * holds back the later entries of its chat, and the page wakes when its lease is over (`leaseEnd`), so that two tabs never
 * send it both and a killed tab's message is not left behind.
 * @param {Entry[]} entries
 * @param {number} now
 * @returns {Entry[]}
 */
export function afterKill(entries, now) {
  return entries.map((entry) => lapsed(entry, now));
}
