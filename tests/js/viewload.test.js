import assert from "node:assert/strict";
import { test } from "node:test";

import { loadView } from "../../src/dotagent/server/static/js/viewload.js";

/** A link the test turns on and off: the phone's state, where its page stands, the calls waiting for the link, the reloads. */
function phone(hash, online) {
  const state = { hash, online, waiting: [], reloads: 0 };
  return {
    state,
    link: {
      online: () => state.online,
      place: () => state.hash,
      whenOnline: (then) => state.waiting.push(then),
      reload: () => {
        state.reloads += 1;
      },
    },
    /** The link comes back: every call that waited for it is made once. */
    comesBack() {
      state.online = true;
      for (const then of state.waiting.splice(0)) {
        then();
      }
    },
  };
}

/** Whether the promise has settled after the other work of this turn and a few more. */
async function settled(promise) {
  let done = false;
  promise.then(
    () => {
      done = true;
    },
    () => {
      done = true;
    },
  );
  for (let turn = 0; turn < 20; turn += 1) {
    await new Promise((resolve) => setImmediate(resolve));
  }
  return done;
}

test("a page that loads is returned", async () => {
  const { link, state } = phone("#/runs/run_1", true);
  const view = { mount() {} };
  assert.equal(await loadView(async () => view, link), view);
  assert.equal(state.waiting.length, 0);
});

test("a page that fails to load with a link is the page's own failure and is thrown", async () => {
  const { link, state } = phone("#/runs/run_1", true);
  const failure = new Error("syntax error in the page");
  await assert.rejects(
    loadView(async () => {
      throw failure;
    }, link),
    (error) => error === failure,
  );
  assert.equal(state.waiting.length, 0, "nothing waits for a link that is there");
  assert.equal(state.reloads, 0);
});

test("a page opened with no link at all waits, never shows an error, and loads Dot again when the link is back", async () => {
  const { link, state, comesBack } = phone("#/runs/run_1", false);
  const opening = loadView(async () => {
    throw new TypeError("Failed to fetch dynamically imported module");
  }, link);
  assert.equal(await settled(opening), false, "the page neither opens nor fails while there is no link");
  assert.equal(state.reloads, 0, "no reload before the link is back");
  assert.equal(state.waiting.length, 1);
  comesBack();
  assert.equal(state.reloads, 1, "the link coming back loads Dot again");
  assert.equal(await settled(opening), false, "the waiting page is dropped by its ticket, never settled");
});

test("a page the owner left while the link was away is not loaded again", async () => {
  const { link, state, comesBack } = phone("#/runs/run_1", false);
  void loadView(async () => {
    throw new TypeError("Failed to fetch dynamically imported module");
  }, link);
  await settled(Promise.resolve());
  state.hash = "#/settings";
  comesBack();
  assert.equal(state.reloads, 0);
});
