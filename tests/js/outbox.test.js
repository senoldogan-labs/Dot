// The outbox as two tabs of one browser use it (item 3073): its store is shared, each tab holds a copy, and what the owner
// was told was kept stays kept. The page's own modules, a fake IndexedDB shared by the tabs (fakeidb.js, tabs.js) and a
// daemon that starts a message once by its key.

import assert from "node:assert/strict";
import { test } from "node:test";

import { Browser } from "./tabs.js";

/** A message as the run page makes it: the key is the entry's id. */
function message(key, words, chat = "thread_a") {
  return { id: key, kind: "message", chat, method: "POST", path: "/runs", body: { goal: words, key }, text: words };
}

const later = (ms = 80) => new Promise((resolve) => setTimeout(resolve, ms));

/** The ids the store keeps, sorted. */
const stored = (browser) => browser.world.rows("outbox").map((entry) => entry.id).sort();

test("two tabs that each keep a message offline keep both", async () => {
  const browser = new Browser();
  const a = await browser.open("a1");
  const b = await browser.open("b1");
  browser.online = false;

  await a.outbox.keep(message("k-a", "from tab a"));
  await b.outbox.keep(message("k-b", "from tab b"));

  assert.deepEqual(stored(browser), ["k-a", "k-b"]);
});

test("a tab that lets go of its message does not let go of the other tab's", async () => {
  const browser = new Browser();
  const a = await browser.open("a2");
  const b = await browser.open("b2");
  browser.online = false;
  await a.outbox.keep(message("k-a", "stays"));
  await b.outbox.keep(message("k-b", "goes"));

  assert.equal(await b.outbox.discard("k-b"), true);

  assert.deepEqual(stored(browser), ["k-a"]);
});

test("two tabs kept a message each offline and were closed: a page opened offline shows both, and when the link is back each is sent once", async () => {
  const browser = new Browser();
  const a = await browser.open("a3");
  const b = await browser.open("b3");
  browser.online = false;
  await a.outbox.keep(message("k-a", "first, from tab a"));
  await b.outbox.keep(message("k-b", "second, from tab b"));
  await a.close();
  await b.close();

  const c = await browser.open("c3");
  assert.deepEqual(c.shown(), ["k-a", "k-b"]);
  assert.deepEqual(browser.daemon.requests, [], "nothing is asked while the link is down");

  browser.setOnline(true);
  await later();

  assert.deepEqual(browser.daemon.words().sort(), ["first, from tab a", "second, from tab b"]);
  assert.deepEqual(browser.daemon.requests.map((request) => request.key).sort(), ["k-a", "k-b"], "one request for each key");
  assert.deepEqual(stored(browser), []);
  assert.deepEqual(c.shown(), []);
});

test("two tabs that stay open when the link returns send each message once between them", async () => {
  const browser = new Browser();
  const a = await browser.open("a4");
  const b = await browser.open("b4");
  browser.online = false;
  await a.outbox.keep(message("k-a", "from tab a"));
  await b.outbox.keep(message("k-b", "from tab b"));

  browser.setOnline(true);
  await later(150);

  assert.deepEqual(browser.daemon.requests.map((request) => request.key).sort(), ["k-a", "k-b"]);
  assert.deepEqual(stored(browser), []);
  assert.deepEqual(a.shown(), []);
  assert.deepEqual(b.shown(), []);
});

test("a tab sends a message another tab kept after it loaded", async () => {
  const browser = new Browser();
  const a = await browser.open("a5");
  const b = await browser.open("b5");
  browser.online = false;
  await a.outbox.keep(message("k-a", "kept in the other tab"));
  await a.close();

  browser.setOnline(true);
  await later();

  assert.deepEqual(browser.daemon.words(), ["kept in the other tab"]);
  assert.deepEqual(b.shown(), []);
});

test("an answer lost after the daemon took a message leaves it kept, and the next send is the same key", async () => {
  const browser = new Browser();
  const a = await browser.open("a6");
  browser.online = false;
  await a.outbox.keep(message("k-a", "taken, answer lost"));
  browser.daemon.lose = true;
  browser.setOnline(true);
  await later();
  assert.deepEqual(stored(browser), ["k-a"], "kept while its answer is unknown");
  await a.close();

  browser.daemon.lose = false;
  const b = await browser.open("b6");
  await b.outbox.retryNow();
  await later();

  assert.deepEqual(browser.daemon.words(), ["taken, answer lost"], "the daemon has it once");
  assert.deepEqual(stored(browser), []);
});

test("a page killed while it sent: the message waits again for the next page once its lease is over", async () => {
  const browser = new Browser();
  const a = await browser.open("a7");
  browser.online = false;
  await a.outbox.keep(message("k-a", "on its way"));
  // The page sent it (claimed it in the store) and was killed before the daemon answered.
  browser.world.rows("outbox")[0].state = "sending";
  const row = browser.world.rows("outbox")[0];
  row.state = "sending";
  browser.world.databases.get("dot-cache").stores.get("outbox").rows.set("k-a", { ...row, sentAt: Date.now() - 61_000 });
  await a.close();

  browser.setOnline(true);
  const b = await browser.open("b7");
  await later();

  assert.deepEqual(browser.daemon.words(), ["on its way"]);
  assert.deepEqual(stored(browser), []);
  assert.deepEqual(b.shown(), []);
});

test("with no IndexedDB nothing is kept: the owner is told, and nothing is shown or sent", async () => {
  const browser = new Browser();
  const a = await browser.open("a8");
  browser.online = false;
  globalThis.indexedDB = undefined;
  try {
    await assert.rejects(a.outbox.keep(message("k-a", "not kept")), (error) => {
      assert.equal(error.name, "NotKeptError");
      assert.match(error.message, /still in the box/);
      return true;
    });
    assert.deepEqual(a.shown(), []);
    assert.equal(a.state.waiting, 0);
    assert.deepEqual(browser.daemon.requests, []);
  } finally {
    globalThis.indexedDB = browser.world.indexedDB;
  }
});

test("a store that fails its writes keeps nothing: kept is not reported", async (t) => {
  t.mock.method(console, "warn", () => {});
  const browser = new Browser();
  const a = await browser.open("a9");
  browser.online = false;
  browser.world.failWrites = true;

  await assert.rejects(a.outbox.keep(message("k-a", "not kept")), { name: "NotKeptError" });

  assert.deepEqual(a.shown(), []);
  assert.deepEqual(stored(browser), []);
});

test("a store that does not commit in time keeps nothing, now or later", async (t) => {
  t.mock.method(console, "warn", () => {});
  const browser = new Browser();
  const a = await browser.open("a10");
  browser.online = false;
  browser.world.holdCommits = true;

  await assert.rejects(a.outbox.keep(message("k-a", "too late")), { name: "NotKeptError" });
  browser.world.release();
  await later();

  assert.deepEqual(stored(browser), [], "the write that did not answer in time never lands behind the owner's back");
  assert.deepEqual(a.shown(), []);
});

test("through the outbox: no link and nothing kept is an error, not a kept message", async (t) => {
  t.mock.method(console, "warn", () => {});
  const browser = new Browser();
  const a = await browser.open("a11");
  browser.world.failWrites = true;
  browser.online = false;
  let sent = 0;

  await assert.rejects(
    a.outbox.viaOutbox(message("k-a", "offline"), async () => {
      sent += 1;
      return { id: "run" };
    }),
    { name: "NotKeptError" },
  );
  assert.equal(sent, 0);
});

test("through the outbox: a message kept is reported kept, and goes once the link is back", async () => {
  const browser = new Browser();
  const a = await browser.open("a12");
  browser.online = false;

  const result = await a.outbox.viaOutbox(message("k-a", "kept"), async () => ({ id: "run" }));
  assert.equal(result.kept.id, "k-a");
  assert.deepEqual(stored(browser), ["k-a"]);

  browser.setOnline(true);
  await later();
  assert.deepEqual(browser.daemon.words(), ["kept"]);
});

test("a tab that opens while another tab holds a fresh claim leaves it sending, and only one request goes out", async () => {
  const browser = new Browser();
  const a = await browser.open("a13");
  browser.online = false;
  await a.outbox.keep(message("k-a", "claimed by tab a"));
  // Tab a claimed it a moment ago and its request is still on its way.
  const rows = browser.world.databases.get("dot-cache").stores.get("outbox").rows;
  rows.set("k-a", { ...rows.get("k-a"), state: "sending", tries: 1, sentAt: Date.now() - 1000 });
  await a.close();

  browser.setOnline(true);
  const b = await browser.open("b13");
  await later();

  assert.equal(browser.world.rows("outbox")[0].state, "sending", "the claim is not turned back to waiting in the store");
  assert.equal(browser.world.rows("outbox")[0].sentAt, rows.get("k-a").sentAt, "and not written over");
  assert.deepEqual(browser.daemon.requests, [], "the second tab sends nothing while the lease holds");
  assert.deepEqual(b.shown(), []);

  // The first tab finishes: the daemon took it and the claim is let go.
  await a.outbox.discard("k-a");
  await later();
  assert.deepEqual(browser.daemon.requests, []);
  assert.deepEqual(stored(browser), []);
});
