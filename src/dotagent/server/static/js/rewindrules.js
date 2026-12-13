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
 * The notes after a rewind of `runId` is asked for.
 * @param {Note[]} notes
 * @param {string} runId
 * @param {number} now
 * @returns {Note[]}
 */
export function begun(notes, runId, now) {
  return [...ended(notes, runId), { runId, at: now }];
}

/**
 * The notes after the answer to the rewind of `runId` is known.
 * @param {Note[]} notes
 * @param {string} runId
 * @param {Cut} cut
 * @param {number} now
 * @returns {Note[]}
 */
export function answered(notes, runId, cut, now) {
  const held = notes.find((note) => note.runId === runId);
  return [...ended(notes, runId), { runId, at: held?.at ?? now, cut }];
}

/**
 * The notes without the one of `runId`: its message is in a box for good, or the chat was never rewound.
 * @param {Note[]} notes
 * @param {string} runId
 * @returns {Note[]}
 */
export function ended(notes, runId) {
  return notes.filter((note) => note.runId !== runId);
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
