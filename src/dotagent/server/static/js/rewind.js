// Rewinding a chat so that the message it takes out is never lost (item 3073). The daemon rewinds the chat before it answers,
// and the message goes back to the owner in that answer: the page keeps a note of each rewind before it asks for it
// (rewindrules.js), asks the daemon again for what it answered when the answer is lost (`GET /runs/{id}/rewind`), and, for a
// page that never learns it (the link, a page put away), puts the message in the box it belongs in when it next can, as a
// draft the owner sees. The note is let go only when the message is in a box for good, or sent and taken by the daemon.

import { api, ApiError } from "./api.js";
import { t } from "./i18n.js";
import { goTo } from "./hop.js";
import { readPref, removePref, writePref } from "./prefs.js";
import { answered, begun, ended, fresh, joinedDraft, neverMade, parsed, unknownWhether } from "./rewindrules.js";
import { toast } from "./ui.js";

const NOTES_KEY = "dot.rewinds";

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

/** Let go of the note of the rewind of `runId`: its message is in a box for good, or the chat was never rewound. */
export function endRewind(runId) {
  keepNotes(ended(notes(), runId));
}

/** Note that the answer of the rewind of `runId` is known, and its message is not in a box for good yet. */
function noteRewound(runId, cut) {
  keepNotes(answered(notes(), runId, cut, Date.now()));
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

// The rewinds this page is asking for now: their notes are not recovered under them.
/** @type {Set<string>} */
const asking = new Set();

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
  keepNotes(begun(notes(), runId, Date.now()));
  asking.add(runId);
  try {
    const cut = await api.post(`/runs/${runId}/rewind`, { files });
    noteRewound(runId, cut);
    return cut;
  } catch (error) {
    // The daemon's refusal (a 409: the chat was rewound already, by another page or an earlier try) is its word that it made
    // nothing now, and is told as it is: the receipt of that earlier rewind is not this page's to take, or its message would
    // be given back a second time. Only when it is unknown whether the chat was rewound (no answer, a fault of the daemon's,
    // item 3073) is the daemon asked what it answered.
    if (!unknownWhether(error)) {
      endRewind(runId);
      throw error;
    }
    const made = await receiptOf(runId);
    if ("cut" in made) {
      noteRewound(runId, made.cut);
      return made.cut;
    }
    throw error;
  } finally {
    asking.delete(runId);
  }
}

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
  for (const note of notes().filter((held) => !asking.has(held.runId))) {
    let cut = note.cut;
    if (cut === undefined) {
      const made = await receiptOf(note.runId);
      if ("cut" in made) {
        cut = made.cut;
      } else {
        if ("absent" in made && neverMade(note, Date.now())) {
          endRewind(note.runId);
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
