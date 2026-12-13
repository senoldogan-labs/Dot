// Rewinding a chat so that the message it takes out is never lost (item 3073). The daemon rewinds the chat before it answers,
// and the message goes back to the owner in that answer: the page keeps a note of each rewind before it asks for it
// (rewindrules.js), asks the daemon again for what it answered when the answer is lost (`GET /runs/{id}/rewind`), and, for a
// page that never learns it (the link, a page put away), puts the message in the box it belongs in when it next can, as a
// draft the owner sees. The note is let go only when the message is in a box for good, or sent and taken by the daemon.

import { api, ApiError } from "./api.js";
import { t } from "./i18n.js";
import { goTo } from "./hop.js";
import { readPref, removePref, writePref } from "./prefs.js";
import { answered, BEAT_MS, beaten, begun, dropped, ended, fresh, heldElsewhere, joinedDraft, lookAgainAt, neverMade, parsed, refused, unknownWhether } from "./rewindrules.js";
import { toast } from "./ui.js";

const NOTES_KEY = "dot.rewinds";
// This tab, for its notes (item 3073): the notes are in the browser's storage, which every tab of the browser reads, and a tab
// does not turn another tab's message into a draft, or let its note go, while that tab is at the rewind.
const TAB = crypto.randomUUID();

/** @returns {import("./rewindrules.js").Note[]} */
function notes() {
  return fresh(parsed(readPref(NOTES_KEY)), Date.now());
}

/** @param {import("./rewindrules.js").Note[]} next */
function keepNotes(next) {
  if (next.length === 0) {
    removePref(NOTES_KEY);
  } else {
    writePref(NOTES_KEY, JSON.stringify(next));
  }
}

/** Let go of the notes of the rewind of `runId`: its message is in a box for good. */
export function endRewind(runId) {
  releaseRewind(runId);
  keepNotes(ended(notes(), runId));
}

/** Let go of this tab's note of the rewind of `runId` that the daemon refused: the chat was rewound already, by another tab or
 * an earlier try, and what that one noted is not this tab's to let go of. */
function refusedRewind(runId) {
  keepNotes(refused(notes(), runId, TAB));
}

/** Note that the answer of the rewind of `runId` is known, and its message is not in a box for good yet. */
function noteRewound(runId, cut) {
  keepNotes(answered(notes(), runId, cut, Date.now(), TAB));
}

/**
 * What the daemon answered to the rewind of `runId`: `{ cut }`, or `{ absent: true }` when it made none (yet), or
 * `{ unknown: true }` when it could not be asked.
 * @param {string} runId
 * @returns {Promise<{ cut: import("./rewindrules.js").Cut } | { absent: true } | { unknown: true }>}
 */
async function receiptOf(runId) {
  try {
    return { cut: await api.get(`/runs/${runId}/rewind`) };
  } catch (error) {
    return error instanceof ApiError && error.status === 404 ? { absent: true } : { unknown: true };
  }
}

// Retry still owns the note while sending the message again, even after the rewind answered.
/** @type {Map<string, number>} */
const asking = new Map();

/** Stop telling the other tabs this page owns the rewind. On a lost answer the note stays for recovery. */
function releaseRewind(runId) {
  clearInterval(asking.get(runId));
  asking.delete(runId);
}

/**
 * Rewind the chat to before the message of the run `runId` (Edit from here, Retry) and give the daemon's answer: the message
 * to put back and where. A response that is lost after the daemon rewound the chat is not the end of it: the daemon is asked
 * what it answered, and if it cannot be reached, the note kept before the request (`recoverRewinds`) brings the message back
 * later. The note stays until the caller says the message is in a box for good (`endRewind`) or the daemon refused.
 * @param {string} runId
 * @param {"revert" | "keep"} files
 * @returns {Promise<import("./rewindrules.js").Cut>}
 */
export async function rewindChat(runId, files) {
  if (asking.has(runId)) {
    throw new Error(t("rewind.busy"));
  }
  keepNotes(begun(notes(), runId, Date.now(), TAB));
  asking.set(runId, setInterval(() => keepNotes(beaten(notes(), runId, Date.now(), TAB)), BEAT_MS));
  try {
    const cut = await requestRewind(runId, files);
    noteRewound(runId, cut);
    return cut;
  } catch (error) {
    releaseRewind(runId);
    // No request is in flight now. A reload has a different tab id and can recover the note immediately.
    keepNotes(notes().map((note) => (note.runId === runId && note.tab === TAB ? { ...note, beat: 0 } : note)));
    throw error;
  }
}

async function requestRewind(runId, files) {
  try {
    return await api.post(`/runs/${runId}/rewind`, { files });
  } catch (error) {
    // The daemon's refusal (a 409: the chat was rewound already, by another page or an earlier try) is its word that it made
    // nothing now, and is told as it is: the receipt of that earlier rewind is not this page's to take, or its message would
    // be given back a second time. Only when it is unknown whether the chat was rewound (no answer, a fault of the daemon's,
    // item 3073) is the daemon asked what it answered.
    if (!unknownWhether(error)) {
      refusedRewind(runId);
      throw error;
    }
    const made = await receiptOf(runId);
    if ("cut" in made) {
      return made.cut;
    }
    throw error;
  }
}

/** The wake-up of the recovery at the end of another tab's turn at a rewind. */
let lookAgain = null;

/** Whether the recovery of the notes has started: its listeners are made once. */
let recovering = false;

/**
 * Bring back the messages of the chats that were rewound and whose answer this page never saw (a note kept by `rewindChat`
 * that is not ended), as drafts in the boxes they belong in, and say so: the chat went back, and the message is in its
 * box, which the toast opens. What the daemon has no answer for is asked again when the link is back, and let go of when
 * it has had time to make one.
 */
export async function recoverRewinds() {
  if (!recovering) {
    recovering = true;
    window.addEventListener("online", () => recoverRewinds().catch((error) => console.warn("a rewound message could not be given back", error)));
  }
  clearTimeout(lookAgain);
  const now = Date.now();
  // What this tab asks for now is its own, and a note of another tab that is at its rewind is that tab's: it is looked at
  // again when that tab has said nothing for a while, in case it was put away or killed (item 3073).
  const due = notes().filter((held) => !asking.has(held.runId) && !heldElsewhere(held, TAB, now));
  const wake = lookAgainAt(notes(), TAB, now);
  if (wake !== null) {
    lookAgain = setTimeout(() => recoverRewinds().catch((error) => console.warn("a rewound message could not be given back", error)), wake - now);
  }
  for (const note of due) {
    let cut = note.cut;
    if (cut === undefined) {
      const made = await receiptOf(note.runId);
      // What the daemon was asked took time: the note may be let go of, or taken by another tab, meanwhile.
      if (!notes().some((held) => held.runId === note.runId && held.tab === note.tab && !heldElsewhere(held, TAB, Date.now()))) {
        continue;
      }
      if ("cut" in made) {
        cut = made.cut;
      } else {
        if ("absent" in made && neverMade(note, Date.now())) {
          keepNotes(dropped(notes(), note));
        }
        continue;
      }
    }
    await giveBack(note.runId, cut);
  }
}

/** Put the message of the rewind `cut` in the box it belongs in, as a draft, and tell the owner. */
async function giveBack(runId, cut) {
  const { keepDraft, NEW_CHAT_DRAFT, readDraft } = await import("./composer.js");
  const place = cut.back_to ?? NEW_CHAT_DRAFT;
  keepDraft(place, joinedDraft(readDraft(place), cut));
  endRewind(runId);
  const target = cut.back_to === null ? "#/runs" : `#/runs/${cut.back_to}`;
  toast("ok", t("rewind.recovered"), { label: t("rewind.open"), run: () => goTo(target) });
}
