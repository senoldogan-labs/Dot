import assert from "node:assert/strict";
import { test } from "node:test";

import {
  answered,
  begun,
  ended,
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
  const asked = begun([], "run_2", 1000);
  assert.deepEqual(asked, [{ runId: "run_2", at: 1000 }]);
  const known = answered(asked, "run_2", CUT, 5000);
  assert.deepEqual(known, [{ runId: "run_2", at: 1000, cut: CUT }], "it is still the note of the rewind asked for at 1000");
  assert.deepEqual(ended(known, "run_2"), []);
});

test("a rewind asked for twice is one note, and the notes of others stay", () => {
  const notes = begun(begun([], "run_2", 1000), "run_3", 1500);
  assert.deepEqual(begun(notes, "run_2", 2000).map((note) => [note.runId, note.at]), [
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
