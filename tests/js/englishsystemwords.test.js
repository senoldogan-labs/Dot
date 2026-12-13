// In English the System page's tiles, the Chrome card's connection and the away card's badges read as they always did
// (issue 1961, finding 15): the words went through the catalogue, which holds the same text.

import assert from "node:assert/strict";
import test from "node:test";

import { awayStatus } from "../../src/dotagent/server/static/js/awaywords.js";
import { attachStanding, daemonTile, doctorSummary, permissionsTile } from "../../src/dotagent/server/static/js/systemwords.js";

test("the tiles read as they always did", () => {
  assert.deepEqual(permissionsTile(null), { tone: "bad", word: "Could not read", line: "Read them again below" });
  assert.deepEqual(permissionsTile([]), { tone: "ok", word: "All granted", line: "Accessibility, input, screen capture" });
  assert.deepEqual(permissionsTile(["Accessibility", "Input"]), { tone: "warn", word: "Missing", line: "Accessibility, Input" });
  assert.deepEqual(daemonTile({ stream: "live", status: null }, 1), { tone: "warn", word: "Reading", line: "" });
  assert.deepEqual(daemonTile({ stream: "lost", status: null }, 1), { tone: "warn", word: "Not answering", line: "" });
  assert.equal(daemonTile({ stream: "live", status: { started_at: 0 } }, 90).line, "For 1m 30s");
  assert.deepEqual(doctorSummary(null), { tone: "bad", word: "Could not run", line: "Run them again below" });
  assert.equal(doctorSummary([{ ok: true, required: true }, { ok: true, required: false }]).word, "2 of 2 ok");
  assert.equal(attachStanding({ mode: "attach", connected: true }).word, "connected");
});

test("the away card's badges read as they always did", () => {
  assert.deepEqual(["done", "failed", "cancelled", "queued", "running", "blocked"].map((status) => awayStatus(status).word), ["done", "failed", "stopped", "working", "working", "working"]);
  assert.equal(awayStatus("waiting").word, "waiting");
});

test("a time since and a rule's try-out read as they always did", async () => {
  const { ago } = await import("../../src/dotagent/server/static/js/dom.js");
  const { outcomeLabel } = await import("../../src/dotagent/server/static/js/rulepreview.js");
  assert.equal(ago(Date.now() / 1000 - 30 * 3600), "yesterday");
  assert.equal(outcomeLabel(null, true, false), "ran");
  assert.equal(outcomeLabel(null, false, false), "failed");
  assert.equal(outcomeLabel({ answered_by: "nobody" }, false, false), "failed");
});

test("the daemon's facts read as they always did", async () => {
  const { desktopWord, notificationsWord, onOffWord, remoteDebuggingWord, schedulerWord } = await import("../../src/dotagent/server/static/js/systemwords.js");
  assert.deepEqual([onOffWord(true), onOffWord(false)], ["on", "off"]);
  assert.deepEqual([schedulerWord(true), schedulerWord(false)], ["running", "stopped"]);
  assert.deepEqual(["down", "ok", "none"].map(notificationsWord), ["stopped", "watching", "off"]);
  assert.deepEqual([{ desktop_enabled: true }, { desktop_enabled: false }].map(desktopWord), ["enabled", "disabled"]);
  assert.equal(remoteDebuggingWord({ remote_debugging: false, port: null }), "off");
  assert.equal(remoteDebuggingWord({ remote_debugging: true, port: 9222 }), "on, port 9222");
  assert.equal(remoteDebuggingWord({ remote_debugging: true, port: null }), "on");
});
