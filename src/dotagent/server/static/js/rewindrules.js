// The rules of the rewinds that were asked for and not seen to the end (item 3073). A rewind commits on the daemon before its
// answer comes, and the message it takes out of the chat is in that answer only: a page that never got the answer, a
// response lost on a bad link, a page killed before it put the message in a box, would leave the chat without the message and
// the owner without a draft. So the page keeps a note of each rewind it asks for, in the browser's storage and before it
// asks, until the message is in a box for good; the daemon keeps what it answered (`GET /runs/{id}/rewind`), and the note
// says which message to ask for. Pure, so that they run under Node: rewind.js keeps the notes and does the asking.

/** How long a rewind that the daemon has no answer for (it did not make one yet, or it is being made) is waited for before
 * it is taken to have never been made. */
export const WAIT_FOR_ANSWER_MS = 2 * 60_000;
/** How long a note is kept: a rewind whose message was never put in a box in a week is not recovered after it. */
export const KEEP_NOTE_MS = 7 * 24 * 60 * 60 * 1000;
/** How often the tab that asks for a rewind says so in its note while it waits for the answer (item 3073). */
export const BEAT_MS = 10_000;
/** How long a note is the tab's that wrote it after its last word: the notes are shared by every tab of the browser, and
 * a note whose tab said something within this is not recovered, turned into a draft or let go by another tab. */
export const LIVE_MS = 3 * BEAT_MS;

/**
 * What the daemon answered to a rewind (`RewindView`).
 * @typedef {object} Cut
 * @property {string} thread_id
 * @property {string | null} back_to the run the chat ends with now, or null when none is left
 * @property {string} text the message's words
 * @property {{ id: string }[]} files the message's files
 * @property {unknown[]} reverted
 * @property {unknown[]} left
 */

/**
 * A rewind asked for.
 * @typedef {object} Note
 * @property {string} runId the run whose message the chat was rewound to before
 * @property {number} at when it was asked for (ms)
 * @property {string} [tab] the tab that asked for it, which alone sees it through while it is live (item 3073): the notes are
 *   kept in the browser's storage, which every tab of the browser reads; a note with no tab is of a page that is gone
 * @property {number} [beat] when that tab last said it was at it (ms): asked, waiting for the answer, or the answer got
 * @property {Cut} [cut] the answer, once it is known: the message is out of the chat and not yet in a box for good
 */

/**
 * The notes in `text`, as the browser kept them: what does not read is not a note.
 * @param {string | null} text
 * @returns {Note[]}
 */
export function parsed(text) {
  if (text === null) {
    return [];
  }
  try {
    const found = JSON.parse(text);
    return Array.isArray(found)
      ? found.filter((note) => note !== null && typeof note === "object" && typeof note.runId === "string" && typeof note.at === "number")
      : [];
  } catch {
    return [];
  }
}

/**
 * The notes after the tab `tab` asks for a rewind of `runId`: its own note of it is made again (one that already holds the
 * answer stays as it is: the chat was rewound, and a second ask must not take the answer out of the note), and the notes of
 * other tabs are not touched, so that no tab takes another's note away or writes over it (item 3073).
 * @param {Note[]} notes
 * @param {string} runId
 * @param {number} now
 * @param {string} tab
 * @returns {Note[]}
 */
export function begun(notes, runId, now, tab) {
  const own = notes.find((note) => note.runId === runId && note.tab === tab);
  const others = notes.filter((note) => note !== own);
  return [...others, own?.cut !== undefined ? { ...own, beat: now } : { runId, at: now, tab, beat: now }];
}

/**
 * The notes after the tab `tab` has the answer to the rewind of `runId`: its own note holds the answer, and it is the one that
 * is let go when the message is in a box for good. A note of another tab for the same rewind stays as it is.
 * @param {Note[]} notes
 * @param {string} runId
 * @param {Cut} cut
 * @param {number} now
 * @param {string} tab
 * @returns {Note[]}
 */
export function answered(notes, runId, cut, now, tab) {
  const own = notes.find((note) => note.runId === runId && note.tab === tab);
  return [...notes.filter((note) => note !== own), { runId, at: own?.at ?? now, tab, beat: now, cut }];
}

/**
 * The notes after the tab `tab` says it is still at the rewind of `runId`.
 * @param {Note[]} notes
 * @param {string} runId
 * @param {number} now
 * @param {string} tab
 * @returns {Note[]}
 */
export function beaten(notes, runId, now, tab) {
  return notes.map((note) => (note.runId === runId && note.tab === tab ? { ...note, beat: now } : note));
}

/**
 * The notes without those of `runId`: its message is in a box for good, so no tab has anything left to give back.
 * @param {Note[]} notes
 * @param {string} runId
 * @returns {Note[]}
 */
export function ended(notes, runId) {
  return notes.filter((note) => note.runId !== runId);
}

/**
 * The notes without `note` itself (the same rewind of the same tab): the daemon had no answer for it for so long that the
 * chat was never rewound. The notes of other tabs for the same run stay.
 * @param {Note[]} notes
 * @param {Note} note
 * @returns {Note[]}
 */
export function dropped(notes, note) {
  return notes.filter((held) => !(held.runId === note.runId && held.tab === note.tab));
}

/**
 * The notes after the daemon refused the tab `tab` its rewind of `runId` (the chat was rewound already, by another tab or an
 * earlier try): the tab's own note goes unless it holds the answer, and the notes of other tabs stay, as they are what those
 * tabs, or a page that opens, give the message back by (item 3073).
 * @param {Note[]} notes
 * @param {string} runId
 * @param {string} tab
 * @returns {Note[]}
 */
export function refused(notes, runId, tab) {
  return notes.filter((note) => !(note.runId === runId && note.tab === tab && note.cut === undefined));
}

/**
 * Whether `note` is another tab's that is at its rewind now: its tab said so within `LIVE_MS`. The tab sees it through, and
 * no other turns its message into a draft or lets its note go meanwhile.
 * @param {Note} note
 * @param {string} tab this tab
 * @param {number} now
 */
export function heldElsewhere(note, tab, now) {
  return note.tab !== undefined && note.tab !== tab && now - (note.beat ?? note.at) <= LIVE_MS;
}

/**
 * When a tab that left a note it holds for another tab (`heldElsewhere`) should look at it again: just after the first of
 * them is no longer live, in case that tab was put away or killed. Null when there is none.
 * @param {Note[]} notes
 * @param {string} tab
 * @param {number} now
 * @returns {number | null}
 */
export function lookAgainAt(notes, tab, now) {
  const ends = notes.filter((note) => heldElsewhere(note, tab, now)).map((note) => (note.beat ?? note.at) + LIVE_MS + 1);
  return ends.length === 0 ? null : Math.min(...ends);
}

/**
 * The notes that are not too old to be recovered.
 * @param {Note[]} notes
 * @param {number} now
 * @returns {Note[]}
 */
export function fresh(notes, now) {
  return notes.filter((note) => now - note.at <= KEEP_NOTE_MS);
}

/**
 * Whether the daemon, which has no answer for a rewind, has had time to make one: past this, the chat was never rewound.
 * @param {Note} note
 * @param {number} now
 */
export function neverMade(note, now) {
  return now - note.at > WAIT_FOR_ANSWER_MS;
}

/**
 * Whether the failure of the request that asked for a rewind leaves it unknown whether the chat was rewound: no answer at
 * all, a timeout or a fault of the daemon's. Any other refusal is the daemon's word that it made nothing.
 * @param {unknown} error
 */
export function unknownWhether(error) {
  if (error === null || typeof error !== "object" || !("status" in error) || typeof error.status !== "number") {
    return true;
  }
  return error.status === 0 || error.status === 408 || error.status >= 500;
}

/**
 * The draft a recovered message makes in the box that is its place: its words ahead of what the box holds already, its files
 * with that box's, so that nothing the owner wrote there since is lost for it.
 * @param {{ text: string, files: { id: string }[] } | null} held what the box holds
 * @param {Cut} cut
 * @returns {{ text: string, files: { id: string }[] }}
 */
export function joinedDraft(held, cut) {
  if (held === null) {
    return { text: cut.text, files: cut.files };
  }
  const same = held.text.trim() === cut.text.trim();
  const text = held.text.trim() === "" || same ? cut.text : `${cut.text}\n\n${held.text}`;
  const known = new Set(cut.files.map((file) => file.id));
  return { text, files: [...cut.files, ...held.files.filter((file) => !known.has(file.id))] };
}
