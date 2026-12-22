// What the page tells the daemon while it shows a value of the vault (item 3772): nothing is drawn before the daemon noted
// it, the next note goes as the last is answered, a failed one hides, and the last value to leave sends one more.

import assert from "node:assert/strict";
import { test } from "node:test";

import { NOTE_HELD_S, NOTE_LATE_MS, noNotes, shownNotes } from "../../src/dotagent/server/static/js/vaultshown.js";

/** A daemon whose answers the test gives: `asked` holds each note's time and how to answer or fail it. */
function daemon() {
  const asked = [];
  const ask = (heldS) =>
    new Promise((resolve, reject) => {
      asked.push({ heldS, answer: () => resolve(undefined), fail: (words) => reject(new Error(words)) });
    });
  return { asked, ask };
}

const turns = () => new Promise((resolve) => setImmediate(resolve));

test("a value is held only once the daemon noted it, and the next note goes as the last is answered", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { asked, ask } = daemon();
  const notes = shownNotes(ask, () => assert.fail("nothing failed"));
  let held = null;
  void notes.hold("number").then((answer) => (held = answer));
  await turns();
  assert.equal(held, null, "nothing may be drawn before the answer");
  assert.deepEqual(asked.map((one) => one.heldS), [0]);
  asked[0].answer();
  await turns();
  assert.equal(held, true);
  assert.deepEqual(asked.map((one) => one.heldS), [0, NOTE_HELD_S]);
  asked[1].answer();
  await turns();
  assert.equal(asked.length, 3);
  // A second box joins the round: the daemon has heard of it already.
  assert.equal(await notes.hold("name"), true);
  assert.equal(asked.length, 3);
});

test("the last value to leave the screen sends one more note and no renewal after it", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { asked, ask } = daemon();
  const notes = shownNotes(ask, () => assert.fail("nothing failed"));
  void notes.hold("number");
  void notes.hold("name");
  asked[0].answer();
  await turns();
  notes.drop("number");
  assert.equal(asked.length, 2, "another box still shows");
  notes.drop("name");
  assert.deepEqual(asked.map((one) => one.heldS), [0, NOTE_HELD_S, 0]);
  asked[1].answer();
  asked[2].answer();
  await turns();
  assert.equal(asked.length, 3);
  notes.close();
  assert.equal(asked.length, 3, "nothing is shown, so nothing more is said");
});

test("a dialog that closes while its first note is on its way shows nothing", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { asked, ask } = daemon();
  const notes = shownNotes(ask, () => assert.fail("nothing failed"));
  const held = notes.hold("number");
  notes.close();
  asked[0].answer();
  assert.equal(await held, false);
  await turns();
  assert.deepEqual(asked.map((one) => one.heldS), [0, 0]);
});

test("a first note the daemon does not take is thrown, and a renewal that fails hides what is shown", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { asked, ask } = daemon();
  const lost = [];
  const notes = shownNotes(ask, (error) => lost.push(error.message));
  const refused = notes.hold("number");
  asked[0].fail("no answer");
  await assert.rejects(refused, /no answer/);
  assert.equal(notes.holds("number"), false);
  const held = notes.hold("number");
  asked[1].answer();
  assert.equal(await held, true);
  await turns();
  asked[2].fail("the daemon is gone");
  await turns();
  assert.deepEqual(lost, ["the daemon is gone"]);
  assert.equal(notes.holds("number"), false);
  assert.equal(asked.length, 3);
});

test("a note that is not answered in time counts as failed", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { asked, ask } = daemon();
  const notes = shownNotes(ask, () => assert.fail("the first note fails in the box's own hands"));
  const refused = assert.rejects(notes.hold("number"), Error);
  t.mock.timers.tick(NOTE_LATE_MS);
  await refused;
  assert.equal(asked.length, 1);
});

test("a page on a phone tells the Mac nothing", async () => {
  const notes = noNotes();
  assert.equal(await notes.hold("number"), true);
  assert.equal(notes.holds("number"), true);
  notes.close();
  assert.equal(notes.holds("number"), false);
});
