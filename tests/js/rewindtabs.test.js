// The rewinds as two tabs of one browser use them (item 3073): the notes of the rewinds asked for are in the browser's
// storage, which both tabs read, and a tab must not turn into a draft, take away or write over the note of a rewind the other
// tab is at. The page's own rewind.js and rewindrules.js, per tab (tabs.js), the storage and the drafts shared.

import assert from "node:assert/strict";
import { test } from "node:test";

import { LIVE_MS } from "../../src/dotagent/server/static/js/rewindrules.js";
import { Browser } from "./tabs.js";

const CUT = { thread_id: "thread_a", back_to: "run_1", text: "the message", files: [], reverted: [], left: [] };
const later = (ms = 60) => new Promise((resolve) => setTimeout(resolve, ms));
const notes = (browser) => JSON.parse(browser.storage.get("dot.rewinds") ?? "[]");

/** A tab whose rewind request waits for the test to answer it: `answer(value)`, or `refuse(status)`. */
function holdsRewind(tab) {
  const held = { answer: () => {}, refuse: () => {} };
  tab.state.request = (method) =>
    method === "POST"
      ? new Promise((resolve, reject) => {
          held.answer = resolve;
          held.refuse = (status) => reject({ status, message: "refused" });
        })
      : Promise.reject({ status: 404, message: "not found" });
  return held;
}

/** The daemon that rewound the chat and kept its answer: asked for it, it gives it. */
function hasAnswer(tab) {
  tab.state.requests = [];
  tab.state.request = async (method, path) => {
    tab.state.requests.push(`${method} ${path}`);
    return CUT;
  };
}

test("a tab does not turn the message of a rewind another tab is at into a draft", async () => {
  const browser = new Browser();
  const a = await browser.openRewinds("ra1");
  const b = await browser.openRewinds("rb1");
  const held = holdsRewind(a);
  const asking = a.rewind.rewindChat("run_2", "keep");
  await later();
  hasAnswer(b);

  await b.rewind.recoverRewinds();

  assert.deepEqual([...browser.drafts], [], "no draft: the first tab is at it and gives the message to its own caller");
  assert.deepEqual(b.state.requests, [], "and the second tab does not even ask for the receipt");
  held.answer(CUT);
  assert.deepEqual(await asking, CUT);
  assert.equal(notes(browser).length, 1);
  assert.deepEqual(notes(browser)[0].cut, CUT);
  a.rewind.endRewind("run_2");
});

test("reconnecting during Retry does not draft the message that is still being sent", async () => {
  const browser = new Browser();
  const a = await browser.openRewinds("retry");
  const b = await browser.openRewinds("watch");
  hasAnswer(a);
  hasAnswer(b);
  await a.rewind.rewindChat("run_2", "keep");
  try {
    await a.rewind.recoverRewinds();
    await b.rewind.recoverRewinds();
    assert.deepEqual([...browser.drafts], []);
    assert.deepEqual(notes(browser).map((note) => note.cut), [CUT]);
  } finally {
    a.rewind.endRewind("run_2");
    await b.close();
  }
  assert.deepEqual(notes(browser), []);
});

test("a daemon's refusal in a stale tab does not let go of the note the first tab needs", async () => {
  const browser = new Browser();
  const a = await browser.openRewinds("ra2");
  const b = await browser.openRewinds("rb2");
  const held = holdsRewind(a);
  const first = a.rewind.rewindChat("run_2", "keep");
  await later();
  b.state.request = async () => {
    throw { status: 409, message: "the chat was rewound already" };
  };

  await assert.rejects(b.rewind.rewindChat("run_2", "keep"), { status: 409 });

  assert.equal(notes(browser).length, 1, "the first tab's note is still there");
  held.answer(CUT);
  await first;
  assert.deepEqual(notes(browser).map((note) => note.cut), [CUT], "and holds the answer");
  a.rewind.endRewind("run_2");
});

test("a tab that asks for a rewind another tab has the answer of does not drop the answer from its note", async () => {
  const browser = new Browser();
  const a = await browser.openRewinds("ra3");
  const b = await browser.openRewinds("rb3");
  a.state.request = async () => CUT;
  await a.rewind.rewindChat("run_2", "keep");
  assert.deepEqual(notes(browser).map((note) => note.cut), [CUT], "the message is out of the chat and in no box yet");
  b.state.request = async () => {
    throw { status: 409, message: "the chat was rewound already" };
  };

  await assert.rejects(b.rewind.rewindChat("run_2", "keep"), { status: 409 });

  assert.deepEqual(notes(browser).map((note) => note.cut), [CUT]);
  a.rewind.endRewind("run_2");
});

test("the note of a tab that was killed is recovered by another tab: the message becomes a draft", async () => {
  const browser = new Browser();
  const a = await browser.openRewinds("ra4");
  const held = holdsRewind(a);
  void a.rewind.rewindChat("run_2", "keep").catch(() => {});
  await later();
  void held;
  await a.close();
  // Its last word was long ago.
  const stale = notes(browser).map((note) => ({ ...note, beat: Date.now() - LIVE_MS - 1000 }));
  browser.storage.set("dot.rewinds", JSON.stringify(stale));
  const b = await browser.openRewinds("rb4");
  hasAnswer(b);

  await b.rewind.recoverRewinds();

  assert.deepEqual(browser.drafts.get("run_1"), { text: "the message", files: [] });
  assert.deepEqual(notes(browser), []);
});

test("a tab looks again at the note of a tab it left alone, when that tab has said nothing for a while", async () => {
  const browser = new Browser();
  const b = await browser.openRewinds("rb5");
  hasAnswer(b);
  // Another tab said it was at it a moment ago, and is gone: its word holds for 150 ms more.
  browser.storage.set("dot.rewinds", JSON.stringify([{ runId: "run_2", at: Date.now() - 1000, tab: "ra5", beat: Date.now() - LIVE_MS + 150 }]));

  await b.rewind.recoverRewinds();
  assert.deepEqual([...browser.drafts], []);

  await later(500);

  assert.deepEqual(browser.drafts.get("run_1"), { text: "the message", files: [] }, "with no event to bring the tab back");
  assert.deepEqual(notes(browser), []);
});

test("a retry after a lost response leaves no second note for another tab to recover", async () => {
  const browser = new Browser();
  const a = await browser.openRewinds("lost");
  const b = await browser.openRewinds("observer");
  a.state.request = async () => {
    throw new Error("offline");
  };
  await assert.rejects(a.rewind.rewindChat("run_2", "keep"), /offline/);
  const held = holdsRewind(a);
  const retry = a.rewind.rewindChat("run_2", "keep");
  hasAnswer(b);
  try {
    await b.rewind.recoverRewinds();
    assert.deepEqual(b.state.requests, []);
    assert.equal(notes(browser).length, 1);
  } finally {
    held.answer(CUT);
    await retry;
    a.rewind.endRewind("run_2");
    await b.close();
  }
});
