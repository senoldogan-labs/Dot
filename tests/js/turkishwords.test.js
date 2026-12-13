// A few more words of the interface that were written in the code and read English on a Turkish one (issue 1961, finding
// 15): "yesterday" in a time since, and "ran" and "failed" in a rule's try-out. Each test file runs in a process of its
// own, so the language is chosen here before the modules that read it as they load.

import assert from "node:assert/strict";
import test from "node:test";

globalThis.localStorage = { getItem: (key) => (key === "dot.uiLanguage" ? "tr" : null), setItem: () => undefined, removeItem: () => undefined };
const { ago } = await import("../../src/dotagent/server/static/js/dom.js");
const { outcomeLabel } = await import("../../src/dotagent/server/static/js/rulepreview.js");

test("a time between one and two days ago is said in Turkish", () => {
  const ago30h = Date.now() / 1000 - 30 * 3600;
  assert.equal(ago(ago30h), "dün");
  assert.equal(ago(Date.now() / 1000 - 3 * 3600), "3 sa önce");
});

test("what a rule's try-out says a step did is said in Turkish", () => {
  assert.equal(outcomeLabel(null, true, false), "çalıştı");
  assert.equal(outcomeLabel(null, false, false), "başarısız");
  assert.equal(outcomeLabel({ answered_by: "nobody" }, true, false), "çalıştı");
  assert.equal(outcomeLabel({ answered_by: "nobody" }, false, false), "başarısız");
});
