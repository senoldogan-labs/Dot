import assert from "node:assert/strict";
import { test } from "node:test";

import {
  answered,
  BEAT_MS,
  beaten,
  begun,
  dropped,
  ended,
  heldElsewhere,
  LIVE_MS,
  lookAgainAt,
  refused,
  fresh,
  joinedDraft,
  KEEP_NOTE_MS,
  neverMade,
  parsed,
  unknownWhether,
  WAIT_FOR_ANSWER_MS,
} from "../../src/dotagent/server/static/js/rewindrules.js";

const CUT = { thread_id: "thread_a", back_to: "run_1", text: "the message", files: [{ id: "att_1" }], reverted: [], left: [] };

test("a note is made before the rewind is asked for, and keeps when the answer came", () => {
  const asked = begun([], "run_2", 1000, "tab_a");
  assert.deepEqual(asked, [{ runId: "run_2", at: 1000, tab: "tab_a", beat: 1000 }]);
  const known = answered(asked, "run_2", CUT, 5000, "tab_a");
  assert.deepEqual(known, [{ runId: "run_2", at: 1000, tab: "tab_a", beat: 5000, cut: CUT }], "it is still the note of the rewind asked for at 1000");
  assert.deepEqual(ended(known, "run_2"), []);
});

test("a rewind asked for twice by a tab is one note, and the notes of others stay", () => {
  const notes = begun(begun([], "run_2", 1000, "tab_a"), "run_3", 1500, "tab_a");
  assert.deepEqual(begun(notes, "run_2", 2000, "tab_a").map((note) => [note.runId, note.at]), [
    ["run_3", 1500],
    ["run_2", 2000],
  ]);
});

test("notes read back as they were kept, and what does not read is no note", () => {
  const kept = JSON.stringify([{ runId: "run_2", at: 1, cut: CUT }, { runId: 3 }, null, "x"]);
  assert.deepEqual(parsed(kept), [{ runId: "run_2", at: 1, cut: CUT }]);
  assert.deepEqual(parsed(null), []);
  assert.deepEqual(parsed("{not json"), []);
  assert.deepEqual(parsed('{"runId":"run_2"}'), []);
});

test("a note older than a week is not recovered", () => {
  const notes = [{ runId: "old", at: 0 }, { runId: "new", at: KEEP_NOTE_MS }];
  assert.deepEqual(fresh(notes, KEEP_NOTE_MS + 1).map((note) => note.runId), ["new"]);
});

test("a rewind the daemon has no answer for was never made only after it has had time to make one", () => {
  const note = { runId: "run_2", at: 1000 };
  assert.equal(neverMade(note, 1000 + WAIT_FOR_ANSWER_MS), false);
  assert.equal(neverMade(note, 1001 + WAIT_FOR_ANSWER_MS), true);
});

test("a failure with no answer, a timeout or a fault of the daemon leaves it unknown whether the chat was rewound; a refusal does not", () => {
  assert.equal(unknownWhether({ status: 0, message: "Dot could not be reached" }), true);
  assert.equal(unknownWhether({ status: 408 }), true);
  assert.equal(unknownWhether({ status: 500 }), true);
  assert.equal(unknownWhether({ status: 502 }), true);
  assert.equal(unknownWhether(new TypeError("a fault of the page")), true);
  assert.equal(unknownWhether({ status: 409 }), false);
  assert.equal(unknownWhether({ status: 404 }), false);
  assert.equal(unknownWhether({ status: 422 }), false);
});

test("a recovered message goes in an empty box as it was, and ahead of what the box holds, with the files of both", () => {
  assert.deepEqual(joinedDraft(null, CUT), { text: "the message", files: [{ id: "att_1" }] });
  assert.deepEqual(joinedDraft({ text: "  ", files: [] }, CUT), { text: "the message", files: [{ id: "att_1" }] });
  assert.deepEqual(joinedDraft({ text: "the message", files: [{ id: "att_1" }] }, CUT), { text: "the message", files: [{ id: "att_1" }] }, "the same words are not put twice");
  assert.deepEqual(joinedDraft({ text: "typed since", files: [{ id: "att_9" }, { id: "att_1" }] }, CUT), {
    text: "the message\n\ntyped since",
    files: [{ id: "att_1" }, { id: "att_9" }],
  });
});

test("a tab that asks for a rewind another tab asked for does not take that tab's note, or the answer in it (item 3073)", () => {
  const first = answered(begun([], "run_2", 1000, "tab_a"), "run_2", CUT, 2000, "tab_a");
  const second = begun(first, "run_2", 3000, "tab_b");
  assert.deepEqual(second.find((note) => note.tab === "tab_a"), first[0], "the first tab's note is as it was, with its answer");
  assert.equal(second.length, 2);
  // A tab that asks again for a rewind it holds the answer of keeps the answer.
  const again = begun(first, "run_2", 3000, "tab_a");
  assert.deepEqual(again, [{ ...first[0], beat: 3000 }]);
});

test("the daemon's refusal lets go of the tab's own note and not of one another tab keeps, or one that holds the answer (item 3073)", () => {
  const mine = begun([], "run_2", 1000, "tab_b");
  const theirs = answered(begun([], "run_2", 500, "tab_a"), "run_2", CUT, 900, "tab_a");
  assert.deepEqual(refused([...theirs, ...mine], "run_2", "tab_b"), theirs);
  assert.deepEqual(refused(theirs, "run_2", "tab_a"), theirs, "a note that holds the answer stays, whoever was refused");
  assert.deepEqual(ended([...theirs, ...mine], "run_2"), [], "the message in a box for good ends them all");
  assert.deepEqual(dropped([...theirs, ...mine], mine[0]), theirs);
});

test("another tab's note is its own while its tab has said something within a while, and the tab that left it may look again then (item 3073)", () => {
  const note = beaten(begun([], "run_2", 1000, "tab_a"), "run_2", 5000, "tab_a")[0];
  assert.equal(note.beat, 5000);
  assert.equal(heldElsewhere(note, "tab_b", 5000 + LIVE_MS), true);
  assert.equal(heldElsewhere(note, "tab_b", 5001 + LIVE_MS), false, "past that its tab was put away or killed");
  assert.equal(heldElsewhere(note, "tab_a", 5000), false, "a tab's own note is its own");
  assert.equal(heldElsewhere({ runId: "run_9", at: 1 }, "tab_b", 2), false, "a note of a page that is gone is nobody's");
  assert.equal(lookAgainAt([note], "tab_b", 6000), 5000 + LIVE_MS + 1);
  assert.equal(lookAgainAt([note], "tab_a", 6000), null);
  assert.equal(lookAgainAt([], "tab_b", 6000), null);
  assert.ok(BEAT_MS < LIVE_MS, "a tab says it is at it more than once within the time it is believed");
});
