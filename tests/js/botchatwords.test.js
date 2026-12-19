// What the Chats sheet over a phone's composer lists (botchatwords.js, item 2722): the chats of the bot the open chat is
// with, in the order the phone's sheet has them. Pure, so it runs under Node.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { botChatRows, chatStand, mainChatId, mayHaveMore, nextLimit, otherChatsAttention, READ_LIMIT, selectableChats, selectAllChats, standWords } from "../../src/dotagent/server/static/js/botchatwords.js";

/** A row of `GET /threads/view`; each test changes what it is about. */
function row(id, changes = {}, asks = 0) {
  return {
    asks,
    summary: {
      id,
      latest_run_id: `run-${id}`,
      title: `Chat ${id}`,
      source: "web",
      latest_status: "done",
      unread: false,
      updated_at: 1,
      hidden_at: null,
      actor_id: null,
      team: null,
      ...changes,
    },
  };
}

test("a chat stands as it waits on the owner, works, is unread or rests", () => {
  assert.equal(chatStand(row("a", {}, 1), false, false), "needs");
  assert.equal(chatStand(row("a", { latest_status: "blocked" }), false, false), "needs");
  for (const status of ["queued", "running", "ending"]) {
    assert.equal(chatStand(row("a", { latest_status: status }), false, false), "working");
  }
  assert.equal(chatStand(row("a", { unread: true }), false, false), "unread");
  assert.equal(chatStand(row("a"), false, false), "rest");
  // Work that is still going beats the unread mark.
  assert.equal(chatStand(row("a", { latest_status: "running", unread: true }), false, false), "working");
});

test("the sheet lists every chat of the bot: waits and works first, then unread, then the rest by latest move", () => {
  const rows = [
    row("old", { updated_at: 1 }),
    row("open", { updated_at: 2 }),
    row("unread", { updated_at: 3, unread: true }),
    row("work", { updated_at: 4, latest_status: "running" }),
    row("ask", { updated_at: 5 }, 1),
    row("newer", { updated_at: 6 }),
  ];
  const listed = botChatRows(rows, "open", false);
  assert.deepEqual(
    listed.map((chat) => chat.id),
    ["ask", "work", "unread", "newer", "open", "old"],
  );
  assert.deepEqual(
    listed.map((chat) => chat.stand),
    ["needs", "working", "unread", "rest", "rest", "rest"],
  );
  assert.deepEqual(
    listed.filter((chat) => chat.current).map((chat) => chat.id),
    ["open"],
  );
  assert.equal(listed[0].runId, "run-ask");
});

test("another bot's chats, a bot's own work and hidden chats are left out, the open chat never", () => {
  const rows = [
    row("open", { actor_id: "agt_a", source: "schedule" }),
    row("same", { actor_id: "agt_a" }),
    row("other", { actor_id: "agt_b" }),
    row("dots", { actor_id: null }),
    row("review", { actor_id: "agt_a", source: "review" }),
    row("hidden", { actor_id: "agt_a", hidden_at: 9 }),
  ];
  assert.deepEqual(
    botChatRows(rows, "open", false).map((chat) => chat.id),
    // Same last move: the later id first.
    ["same", "open"],
  );
  // Dot's chats are those with no actor; a team's are its own.
  assert.deepEqual(
    botChatRows([row("d1"), row("d2", { updated_at: 2 }), row("x", { actor_id: "agt_b" })], "d1", false).map((chat) => chat.id),
    ["d2", "d1"],
  );
  const team = { id: "team_1" };
  const led = [row("t1", { actor_id: "team_1", team }), row("t2", { actor_id: "team_1", team, updated_at: 2 }), row("lead", { actor_id: "team_1", team: null })];
  assert.deepEqual(
    botChatRows(led, "t1", false).map((chat) => chat.id),
    ["t2", "t1"],
    "a chat a team leads goes with the team's chats, not its lead's",
  );
  assert.deepEqual(botChatRows(rows, "gone", false), [], "a chat that is not listed has no sheet");
});

test("the sheet counts unread as the phone's home does: muted, a group's work chats, a blocked work chat (item 3084)", () => {
  const rows = [
    row("open", { updated_at: 1 }),
    row("unread", { updated_at: 2, unread: true }),
    row("ask", { updated_at: 3 }, 1),
    row("blocked", { updated_at: 4, latest_status: "blocked", source: "schedule" }),
    row("work", { updated_at: 5, unread: true, source: "schedule" }),
  ];
  assert.deepEqual(
    botChatRows(rows, "open", false).map((chat) => chat.id),
    ["blocked", "ask", "unread", "open"],
    "a blocked work chat is listed; a work chat only unread is not a bot's conversation",
  );
  assert.equal(otherChatsAttention(botChatRows(rows, "open", false)), 3);
  assert.deepEqual(
    botChatRows(rows, "open", true).map((chat) => chat.stand),
    ["needs", "needs", "rest", "rest"],
    "muted: the unread chat stands at rest, the asks still wait",
  );
  assert.equal(otherChatsAttention(botChatRows(rows, "open", true)), 2, "muted: only the asks count");
  const team = { id: "team_1" };
  const led = rows.map((entry) => ({ ...entry, summary: { ...entry.summary, actor_id: "team_1", team } }));
  assert.deepEqual(
    botChatRows(led, "open", false).map((chat) => chat.id),
    ["blocked", "ask", "work", "unread", "open"],
    "a group's chats all count, a work source's among them",
  );
  assert.deepEqual(
    botChatRows(led, "open", false).map((chat) => chat.stand),
    ["needs", "needs", "unread", "unread", "rest"],
  );
  assert.equal(otherChatsAttention(botChatRows(led, "open", true)), 2);
});

test("a hidden chat that waits on the owner stays listed, a hidden work chat stays out even in a group (item 3084)", () => {
  const team = { id: "team_1" };
  const rows = [
    row("open", { actor_id: "team_1", team }),
    row("asks", { actor_id: "team_1", team, hidden_at: 2 }, 1),
    row("blocked", { actor_id: "team_1", team, hidden_at: 3, latest_status: "blocked", source: "schedule" }),
    row("work", { actor_id: "team_1", team, hidden_at: 4, source: "schedule", unread: true }),
  ];
  assert.deepEqual(botChatRows(rows, "open", false).map((chat) => chat.id), ["blocked", "asks", "open"]);
  const notLed = [row("open", { actor_id: "agt_a", team }), row("work", { actor_id: "agt_a", team, source: "schedule", unread: true })];
  assert.deepEqual(botChatRows(notLed, "open", false).map((chat) => chat.id), ["open"], "a bot in a team is not the group: its own work stays out");
});

test("the button counts the other chats that work, wait for the owner or are unread", () => {
  const rows = [row("open", { latest_status: "running" }), row("work", { latest_status: "running" }), row("unread", { unread: true }), row("rest")];
  assert.equal(otherChatsAttention(botChatRows(rows, "open", false)), 2);
  assert.equal(otherChatsAttention(botChatRows([row("open"), row("rest")], "open", false)), 0);
});

test("a chat at rest says nothing of how it stands; the others do, in the tasks' words", () => {
  assert.equal(standWords("rest"), null);
  assert.equal(standWords("working"), "Working");
  assert.equal(standWords("needs"), "Waits for you");
  assert.equal(standWords("unread"), "Unread");
});

test("Select all ticks the chats that can be deleted, or clears them when every one is ticked (item 2983)", () => {
  const chats = botChatRows([row("open"), row("one", { updated_at: 3 }), row("two", { updated_at: 2 })], "open", false);
  const all = selectableChats(chats, null);
  assert.deepEqual(selectAllChats(all, new Set()).sort(), ["one", "open", "two"]);
  assert.deepEqual(selectAllChats(all, new Set(["one"])).sort(), ["one", "open", "two"], "a part ticked becomes all");
  assert.deepEqual(selectAllChats(all, new Set(["one", "open", "two"])), [], "all ticked becomes none");
  assert.deepEqual(selectAllChats([], new Set()), []);
});

test("Select all leaves out the chats at work and the main chat, as the phone does, so the delete succeeds", () => {
  const chats = botChatRows(
    [
      row("open", { latest_status: "running" }),
      row("main", { updated_at: 5 }),
      row("busy", { latest_status: "queued", updated_at: 4 }),
      row("stuck", { latest_status: "blocked", updated_at: 3 }),
      row("asks", { updated_at: 2 }, 1),
      row("plain", { updated_at: 1 }),
    ],
    "open",
    false,
  );
  assert.deepEqual(selectableChats(chats, "main").map((chat) => chat.id).sort(), ["asks", "plain"], "an ask left for the owner holds no work");
  assert.deepEqual(selectableChats(chats, null).map((chat) => chat.id).sort(), ["asks", "main", "plain"], "the main chat is not known");
  assert.deepEqual(selectAllChats(selectableChats(chats, "main"), new Set(["asks", "plain"])), [], "all of what Select all ticks, ticked, clears");
});

test("the main chat is the home of the bot or the team the open chat is with", () => {
  const agents = [{ record: { id: "dot" }, home: { id: "dot-main" } }, { record: { id: "bot" }, home: { id: "bot-main" } }, { record: { id: "none" }, home: null }];
  const teams = [{ record: { id: "crew" }, home: { id: "crew-main" } }];
  assert.equal(mainChatId({ actor_id: null, team: null }, agents, teams), "dot-main", "a chat of no bot is Dot's");
  assert.equal(mainChatId({ actor_id: "bot", team: null }, agents, teams), "bot-main");
  assert.equal(mainChatId({ actor_id: "crew", team: { id: "crew" } }, agents, teams), "crew-main", "a team leads its chat");
  assert.equal(mainChatId({ actor_id: "bot", team: { id: "crew" } }, agents, teams), "bot-main", "a bot's chat inside a team is the bot's");
  assert.equal(mainChatId({ actor_id: "none", team: null }, agents, teams), null);
});

test("Show more reads another page of chats while the last read came back full, up to the most the daemon answers", () => {
  assert.equal(nextLimit(READ_LIMIT), 400);
  assert.equal(nextLimit(400), 500);
  assert.equal(nextLimit(500), 500);
  assert.equal(mayHaveMore(READ_LIMIT, READ_LIMIT), true);
  assert.equal(mayHaveMore(37, READ_LIMIT), false, "a read that came back short holds every chat");
  assert.equal(mayHaveMore(500, 500), false, "the daemon answers no more than 500");
});

// The shared cases of tests/fixtures/bot_chat_rows.json (item 3125), which DotEngine's BotChatRowsTests reads too, so
// that the web and the phone cannot drift apart on what the sheet lists or how a chat stands in it.

const BOT_CHAT_ROWS = JSON.parse(readFileSync(new URL("./../fixtures/bot_chat_rows.json", import.meta.url), "utf8"));

for (const one of BOT_CHAT_ROWS.cases) {
  test(`shared sheet case: ${one.name}`, () => {
    const team = one.group ? { id: "team_1" } : null;
    const rows = one.rows.map(({ asks, ...summary }) => ({
      asks,
      summary: { ...summary, title: `Chat ${summary.id}`, latest_run_id: `run-${summary.id}`, actor_id: team?.id ?? null, team },
    }));
    const chats = botChatRows(rows, one.open, one.muted);
    assert.deepEqual(chats.map((chat) => chat.id), one.expect.ids);
    assert.deepEqual(chats.map((chat) => chat.stand), one.expect.stands);
    assert.equal(otherChatsAttention(chats), one.expect.attention);
  });
}
