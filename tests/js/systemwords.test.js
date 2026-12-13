// The System page's tiles, the Chrome card's connection and the "While you were away" badges say their words in the
// interface's language (issue 1961, finding 15): they were written in the code, so a Turkish interface showed "Reading",
// "All granted", "connected" and "working". Each test file runs in a process of its own, so the language is chosen here
// before the modules that read it as they load.

import assert from "node:assert/strict";
import test from "node:test";

import { TR } from "../../src/dotagent/server/static/js/lang/tr.js";

globalThis.localStorage = { getItem: (key) => (key === "dot.uiLanguage" ? "tr" : null), setItem: () => undefined, removeItem: () => undefined };
const { attachStanding, daemonTile, doctorSummary, permissionsTile } = await import("../../src/dotagent/server/static/js/systemwords.js");
const { awayStatus } = await import("../../src/dotagent/server/static/js/awaywords.js");

/** Every word a tile or a badge shows, as one line. */
const said = (tile) => [tile.word, tile.line].join(" | ");

test("the Permissions tile says how the permissions stand in Turkish", () => {
  assert.deepEqual(permissionsTile(null), { tone: "bad", word: TR["views.system.tileCouldNotRead"], line: TR["views.system.tileReadAgainBelow"] });
  assert.equal(permissionsTile([]).word, "Hepsi verildi");
  assert.equal(permissionsTile([]).line, TR["views.system.tileGrantedList"]);
  assert.deepEqual(permissionsTile(["Erişilebilirlik"]), { tone: "warn", word: "Eksik", line: "Erişilebilirlik" });
});

test("the Dot tile says whether the daemon answers and for how long, in Turkish", () => {
  assert.equal(daemonTile({ stream: "live", status: null }, 100).word, "Okunuyor");
  assert.equal(daemonTile({ stream: "lost", status: null }, 100).word, "Yanıt vermiyor");
  const running = daemonTile({ stream: "live", status: { started_at: 40 } }, 100);
  assert.equal(running.tone, "ok");
  assert.equal(running.line, "1m 00s boyunca");
});

test("the Health tile counts the checks in Turkish, and says when they could not run", () => {
  const checks = [
    { ok: true, required: true },
    { ok: true, required: false },
    { ok: false, required: false },
  ];
  assert.equal(doctorSummary(checks).word, "3 denetimden 2 tamam");
  assert.equal(doctorSummary(null).tone, "bad");
  assert.equal(doctorSummary(null).word, "Çalıştırılamadı");
  assert.equal(doctorSummary(null).line, "Aşağıdan yeniden çalıştırın");
});

test("the Chrome card says that Dot is connected in Turkish", () => {
  const connected = attachStanding({ mode: "attach", connected: true });
  assert.equal(connected.word, "bağlı");
  assert.equal(connected.tone, "ok");
  assert.equal(attachStanding({ mode: "own" }), null);
});

test("no tile or badge keeps an English word of its own in Turkish", () => {
  const english = /\b(Reading|Checking|Could not|All granted|Missing|Not answering|connected|working|stopped|done|failed)\b|\bof\b.*\bok\b/;
  const lines = [
    said(permissionsTile(null)),
    said(permissionsTile([])),
    said(permissionsTile(["x"])).split(" | ")[0],
    said(daemonTile({ stream: "live", status: null }, 0)),
    said(daemonTile({ stream: "lost", status: null }, 0)),
    said(daemonTile({ stream: "live", status: { started_at: 0 } }, 5)),
    said(doctorSummary([{ ok: true, required: true }])),
    said(doctorSummary(null)),
    attachStanding({ mode: "attach", connected: true }).word,
    ...["done", "failed", "cancelled", "queued", "running", "blocked"].map((status) => awayStatus(status).word),
  ];
  for (const line of lines) {
    assert.doesNotMatch(line, english, line);
  }
});

test("a run's badge in the away card is said in Turkish, and its tone follows the status", () => {
  assert.deepEqual(awayStatus("done"), { word: "bitti", tone: "b-ok" });
  assert.deepEqual(awayStatus("failed"), { word: "başarısız", tone: "b-bad" });
  assert.deepEqual(awayStatus("cancelled"), { word: "durduruldu", tone: "b-muted" });
  for (const status of ["queued", "running", "blocked"]) {
    assert.deepEqual(awayStatus(status), { word: "çalışıyor", tone: "b-info" });
  }
  assert.deepEqual(awayStatus("switched off"), { word: "switched off", tone: "b-muted" });
});

test("the daemon's facts say on, off, stopped and watching in Turkish", async () => {
  const { desktopWord, notificationsWord, onOffWord, remoteDebuggingWord, schedulerWord } = await import("../../src/dotagent/server/static/js/systemwords.js");
  assert.deepEqual([onOffWord(true), onOffWord(false)], ["açık", "kapalı"]);
  assert.deepEqual([schedulerWord(true), schedulerWord(false)], ["çalışıyor", "durdu"]);
  assert.deepEqual(["down", "ok", "none"].map(notificationsWord), ["durdu", "izliyor", "kapalı"]);
  assert.deepEqual([{ desktop_enabled: true }, { desktop_enabled: false }, { desktop_enabled: true, failsafe_engaged: true }].map(desktopWord), ["açık", "kapalı", TR["views.system.blockedByTheEmergencyStop"]]);
  assert.equal(remoteDebuggingWord({ remote_debugging: false, port: null }), "kapalı");
  assert.equal(remoteDebuggingWord({ remote_debugging: true, port: 9222 }), "açık, port 9222");
  assert.equal(remoteDebuggingWord({ remote_debugging: true, port: null }), "açık");
});
