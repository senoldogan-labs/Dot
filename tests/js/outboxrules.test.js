import assert from "node:assert/strict";
import { test } from "node:test";

import {
  MOST_ANSWERED,
  MOST_UNANSWERED,
  added,
  afterKill,
  claimable,
  claimed,
  DAY_MS,
  entryOf,
  leaseEnd,
  liveClaim,
  leaveOld,
  merged,
  nextDue,
  ofChat,
  sameClaim,
  SENDING_ALREADY,
  SENDING_LEASE_MS,
  sendAgain,
  sendingAlready,
  settled,
  tooOld,
  verdictOf,
  waitingCount,
} from "../../src/dotagent/server/static/js/outboxrules.js";

let seq = 0;
function make(id, chat, kind = "message", now = 1000) {
  seq += 1;
  return entryOf({ id, kind, chat, method: "POST", path: `/threads/${chat}/queue`, body: { text: id, key: id }, text: id, now, seq });
}

const UP = { linkUp: true, visible: true };

test("a new entry waits, with its key, its chat and the order it was made in", () => {
  const entry = make("k1", "thread_a");
  assert.equal(entry.state, "waiting");
  assert.equal(entry.tries, 0);
  assert.equal(entry.id, "k1");
  assert.equal(entry.chat, "thread_a");
  assert.equal(entry.text, "k1");
});

test("one send for one key: the same key made twice is one entry", () => {
  const first = make("k1", "thread_a");
  const again = { ...first, text: "other words" };
  const entries = added(added([], first), again);
  assert.equal(entries.length, 1);
  assert.equal(entries[0].text, "k1");
});

test("nothing is due while the phone has no link or the page is out of view", () => {
  const entries = [make("k1", "a")];
  assert.equal(nextDue(entries, { linkUp: false, visible: true }), null);
  assert.equal(nextDue(entries, { linkUp: true, visible: false }), null);
  assert.equal(nextDue(entries, UP).id, "k1");
});

test("a chat's entries go in the order they were made, and the first holds the ones behind it", () => {
  const one = make("one", "a");
  const two = make("two", "a");
  const three = make("three", "a");
  assert.equal(nextDue([three, one, two], UP).id, "one");
  // While the first is on its way nothing else is sent.
  const sending = [{ ...one, state: "sending" }, two, three];
  assert.equal(nextDue(sending, UP), null);
  // Once it is done, the second is next.
  assert.equal(nextDue(settled(sending, "one", { done: true }), UP).id, "two");
});

test("an entry that waits for the link holds the ones behind it in its chat, not those of another chat", () => {
  const a1 = make("a1", "a");
  const a2 = make("a2", "a");
  const b1 = make("b1", "b");
  const waiting = settled([{ ...a1, state: "sending" }, a2, b1], "a1", { again: true });
  assert.equal(waiting.find((entry) => entry.id === "a1").state, "waiting");
  assert.equal(nextDue(waiting, UP).id, "a1");
});

test("of the chats' heads the oldest goes first", () => {
  const b1 = make("b1", "b");
  const a1 = make("a1", "a");
  const b2 = make("b2", "b");
  assert.equal(nextDue([a1, b1, b2], UP).id, "b1");
});

test("an entry that was refused or left does not hold the next one", () => {
  const first = { ...make("first", "a"), state: "refused", why: "no" };
  const second = make("second", "a");
  assert.equal(nextDue([first, second], UP).id, "second");
  const left = { ...make("left", "a"), state: "left" };
  assert.equal(nextDue([left, second], UP).id, "second");
});

test("a message that waited more than a day is left to the owner: Dot keeps its key a day", () => {
  const old = make("old", "a", "message", 0);
  const fresh = make("fresh", "a", "message", DAY_MS);
  assert.equal(tooOld(old, DAY_MS), false);
  assert.equal(tooOld(old, DAY_MS + 1), true);
  assert.equal(tooOld(fresh, DAY_MS + 1), false);
  const left = leaveOld([old, fresh], DAY_MS + 1, "It waited more than a day.");
  assert.equal(left[0].state, "left");
  assert.equal(left[0].why, "It waited more than a day.");
  assert.equal(left[1].state, "waiting");
  // A left entry is not sent, and does not hold the one behind it.
  assert.equal(nextDue(left, UP).id, "fresh");
});

test("what the daemon takes is done", () => {
  assert.deepEqual(verdictOf(make("m", "a"), { ok: true }), { done: true });
});

test("no answer, a busy daemon and a message still being sent wait: the entry is kept and holds the order", () => {
  const message = make("m", "a");
  for (const status of [0, 408, 429, 500, 502, 503, 504]) {
    assert.deepEqual(verdictOf(message, { status }), { again: true, counted: true }, String(status));
  }
  // 409 saying that the message is being sent already is the first sending of it still under way: it is waited out.
  assert.deepEqual(verdictOf(message, { status: 409, message: SENDING_ALREADY }), { again: true });
  assert.equal(sendingAlready("The message is being sent already."), true);
});

test("a full disk on the Mac and a failure that does not pass are the owner's, never an unseen wait (item 2108)", () => {
  const message = make("m", "a");
  // 507 (the disk below the floor Dot keeps free) and 413 (too large) do not pass by asking again.
  assert.deepEqual(verdictOf(message, { status: 507, message: "the disk is nearly full" }), { refused: true, why: "the disk is nearly full" });
  assert.deepEqual(verdictOf(message, { status: 413 }), { refused: true, why: "" });
  // A 5xx is tried MOST_ANSWERED times, no answer MOST_UNANSWERED times; then the message stays with the words.
  assert.deepEqual(verdictOf({ ...message, failures: MOST_ANSWERED - 2 }, { status: 503 }), { again: true, counted: true });
  assert.deepEqual(verdictOf({ ...message, failures: MOST_ANSWERED - 1 }, { status: 503, message: "busy" }), { refused: true, why: "busy" });
  assert.deepEqual(verdictOf({ ...message, failures: MOST_UNANSWERED - 2 }, { status: 0 }), { again: true, counted: true });
  assert.deepEqual(verdictOf({ ...message, failures: MOST_UNANSWERED - 1 }, { status: 0 }), { refused: true, why: "" });
  assert.deepEqual(verdictOf({ ...message, failures: 50 }, { status: 409, message: SENDING_ALREADY }), { again: true });
  // Waits for a message still being sent count nothing: after many of them one 503 is still the first failure.
  let entries = [{ ...message, state: "sending" }];
  for (let wait = 0; wait < 5; wait += 1) {
    entries = settled(entries, "m", verdictOf(entries[0], { status: 409, message: SENDING_ALREADY }));
  }
  entries = settled(entries, "m", verdictOf(entries[0], { status: 503 }));
  assert.equal(entries[0].state, "waiting");
  assert.equal(entries[0].failures, 1);
});

test("a 409 that is Dot's refusal is not waited out for a day: the message stays with Dot's words and holds nothing", () => {
  const message = make("m", "a");
  // A steer to a run that has ended, a next run in a chat that has one at work: nothing changes them with time.
  for (const why of ["the run has ended", "this chat already has a run at work", ""]) {
    assert.deepEqual(verdictOf(message, { status: 409, message: why }), { refused: true, why });
  }
  assert.equal(sendingAlready(undefined), false);
  const after = settled([message], "m", verdictOf(message, { status: 409, message: "the run has ended" }));
  assert.equal(after[0].state, "refused");
  assert.equal(nextDue(after, UP), null, "a refused message holds no one");
});

test("an answer to a card that is closed is told: expired, or answered on the Mac", () => {
  const answer = make("a", "a", "answer");
  assert.deepEqual(verdictOf(answer, { status: 404 }), { done: true, told: "expired" });
  assert.deepEqual(verdictOf(answer, { status: 409 }), { done: true, told: "answered" });
});

test("a stop or a change of the queue that finds nothing to do is done", () => {
  for (const kind of ["stop", "queue"]) {
    const entry = make(kind, "a", kind);
    assert.deepEqual(verdictOf(entry, { status: 404 }), { done: true, told: "gone" });
    assert.deepEqual(verdictOf(entry, { status: 409 }), { done: true, told: "gone" });
  }
});

test("a message the daemon refuses stays, with its words, and is not tried again", () => {
  const message = make("m", "a");
  assert.deepEqual(verdictOf(message, { status: 422, message: "That model is not available" }), {
    refused: true,
    why: "That model is not available",
  });
  assert.deepEqual(verdictOf(message, { status: 404, message: "no such chat" }), { refused: true, why: "no such chat" });
  const settledOnes = settled([message], "m", { refused: true, why: "no" });
  assert.equal(settledOnes[0].state, "refused");
  assert.equal(settledOnes[0].why, "no");
  assert.equal(nextDue(settledOnes, UP), null);
});

test("a message the daemon refuses stays with its words; a change with no row to stay in is told and let go", () => {
  const message = make("m", "a");
  assert.deepEqual(verdictOf(message, { status: 422, message: "bad order" }), { refused: true, why: "bad order" });
  assert.deepEqual(verdictOf(message, { status: 401, message: "" }), { refused: true, why: "" });
  // An answer, a Stop and a change of the queue have no row that holds them: kept as refused they would sit in the store
  // for ever, unseen and with no Discard.
  for (const kind of ["answer", "stop", "queue"]) {
    const entry = make(kind, "a", kind);
    assert.deepEqual(verdictOf(entry, { status: 422, message: "bad order" }), { done: true, told: "refused", why: "bad order" });
    assert.deepEqual(verdictOf(entry, { status: 403, message: "" }), { done: true, told: "refused", why: "" });
    assert.deepEqual(settled([entry], kind, verdictOf(entry, { status: 403, message: "" })), []);
  }
});

test("a message sent again after it was left or refused has a new key, a new place in the order and a new day", () => {
  const left = { ...make("old-key", "a", "message", 0), state: "left" };
  const after = sendAgain([left], "old-key", "new-key", 5 * DAY_MS, 99);
  assert.equal(after[0].id, "new-key");
  assert.equal(after[0].body.key, "new-key");
  assert.equal(after[0].state, "waiting");
  assert.equal(after[0].madeAt, 5 * DAY_MS);
  assert.equal(after[0].seq, 99);
  assert.equal(tooOld(after[0], 5 * DAY_MS + 1000), false);
  // One that waits is not sent again under a new key: it is sent as it is.
  const waiting = make("w", "a");
  assert.deepEqual(sendAgain([waiting], "w", "x", 1, 1), [waiting]);
});

test("what waits is counted for the line; what is the owner's to decide is not", () => {
  const entries = [
    make("a", "a"),
    { ...make("b", "a"), state: "sending" },
    { ...make("c", "a"), state: "left" },
    { ...make("d", "a"), state: "refused" },
  ];
  assert.equal(waitingCount(entries), 2);
  assert.equal(waitingCount([]), 0);
});

test("a chat's entries are listed in the order they were made", () => {
  const second = make("second", "a");
  const other = make("other", "b");
  const third = make("third", "a");
  assert.deepEqual(
    ofChat([third, other, second], "a").map((entry) => entry.id),
    ["second", "third"],
  );
});

test("an entry whose lease is over waits again, and its key makes the second send harmless; a fresh claim stays another tab's, on its way", () => {
  const now = 1_000_000;
  const entries = afterKill(
    [
      { ...make("stale", "a"), state: "sending", sentAt: now - SENDING_LEASE_MS - 1 },
      { ...make("none", "a"), state: "sending" },
      { ...make("fresh", "a"), state: "sending", sentAt: now - 1000 },
      { ...make("b", "a"), state: "refused" },
      make("c", "a"),
    ],
    now,
  );
  assert.deepEqual(
    entries.map((entry) => [entry.id, entry.state]),
    [
      ["stale", "waiting"],
      ["none", "waiting"],
      ["fresh", "sending"],
      ["b", "refused"],
      ["c", "waiting"],
    ],
  );
});

test("three messages made with no link are sent once each, in order, whatever the answers do", () => {
  // The scenario of the iPhone app's tests: three messages, one answer lost after the daemon took it.
  let entries = [];
  for (const id of ["one", "two", "three"]) {
    entries = added(entries, make(id, "chat"));
  }
  const sent = [];
  const answers = [{ status: 0 }, { ok: true }, { ok: true }, { ok: true }];
  while (entries.length > 0) {
    const entry = nextDue(entries, UP);
    assert.ok(entry !== null);
    entries = entries.map((held) => (held.id === entry.id ? { ...held, state: "sending", tries: held.tries + 1 } : held));
    sent.push(entry.id);
    entries = settled(entries, entry.id, verdictOf(entry, answers.shift()));
  }
  // The first was sent twice (its answer was lost: the daemon's key makes that one message), the rest once, in order.
  assert.deepEqual(sent, ["one", "one", "two", "three"]);
});

test("a tab claims an entry that waits, or one whose claim is older than the lease; not one another tab is sending (item 3073)", () => {
  const waiting = make("k1", "thread_a");
  assert.equal(claimable(waiting, 5000), true);
  const taken = claimed(waiting, 5000);
  assert.equal(taken.state, "sending");
  assert.equal(taken.tries, 1);
  assert.equal(taken.sentAt, 5000);
  assert.equal(claimable(taken, 5000 + SENDING_LEASE_MS), false, "within the lease it is the other tab's");
  assert.equal(claimable(taken, 5001 + SENDING_LEASE_MS), true, "past it the tab that held it was put away or killed");
  assert.equal(claimable({ ...waiting, state: "refused" }, 5000), false, "what is refused or left is the owner's");
  assert.equal(claimable({ ...waiting, state: "left" }, 5000), false);
});

test("a tab takes up what other tabs kept and lets go of what they sent, and never of what it is sending (item 3073)", () => {
  const mine = make("mine", "thread_a");
  const sent = make("sent", "thread_a");
  const theirs = make("theirs", "thread_a");
  const onItsWay = claimed(make("busy", "thread_a"), 69_000);
  const forgotten = claimed(make("forgotten", "thread_a"), 1000);
  const sending = claimed(make("sending", "thread_a"), 69_000);

  const after = merged([mine, sent, sending], [mine, theirs, onItsWay, forgotten, sending], 70_000, "sending");

  assert.deepEqual(
    after.map((entry) => [entry.id, entry.state]),
    [
      ["mine", "waiting"],
      ["sending", "sending"],
      ["theirs", "waiting"],
      ["busy", "sending"],
      ["forgotten", "waiting"],
    ],
  );
  assert.equal(after[0], mine, "an entry that is held stays the one held");
});

test("an entry on its way holds back the later entries of its own chat and no other chat (item 3073)", () => {
  const first = { ...make("x", "a"), state: "sending", sentAt: 1000 };
  const second = { ...make("y", "a"), seq: 2 };
  const other = { ...make("z", "b"), seq: 3 };
  assert.equal(nextDue([first, second, other], UP).id, "z", "the chat that is not on its way goes");
  assert.equal(nextDue([first, second], UP), null, "the second of the chat waits for the first");
  assert.equal(nextDue([settled([first, second], "x", { done: true })[0]], UP).id, "y");
});

test("the end of a claim's lease, a claim that is live, and the state an entry was read as (item 3073)", () => {
  const taken = claimed(make("k", "a"), 5000);
  assert.equal(leaseEnd(taken), 5000 + SENDING_LEASE_MS + 1);
  assert.equal(claimable(taken, leaseEnd(taken)), true, "at that moment another tab may claim it");
  assert.equal(liveClaim(taken, 5000 + SENDING_LEASE_MS), true);
  assert.equal(liveClaim(taken, leaseEnd(taken)), false);
  assert.equal(liveClaim(make("k", "a"), 5000), false, "what waits is not on its way");
  assert.equal(sameClaim(taken, taken), true);
  assert.equal(sameClaim(claimed(taken, 9000), taken), false, "claimed again since");
  assert.equal(sameClaim({ ...taken, state: "waiting" }, taken), false);
});

test("a tab takes the store's state of an entry it holds: another tab's claim shows, and a lapsed claim waits again (item 3073)", () => {
  const waiting = make("k", "a");
  const theirs = claimed(waiting, 10_000);
  assert.equal(merged([waiting], [theirs], 20_000, null)[0].state, "sending");
  assert.equal(merged([waiting], [theirs], 10_000 + SENDING_LEASE_MS + 1, null)[0].state, "waiting");
  assert.equal(merged([theirs], [theirs], 20_000, null)[0], theirs, "unchanged: the same one");
  assert.equal(merged([waiting], [theirs], 20_000, "k")[0], waiting, "the one this tab sends is left as it is");
});
