// The composer's pickers, read by slash.js as the phone reads them (DotNext's PickerTests.swift): pure functions, so
// they run under Node without a page.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  completing,
  composerCommand,
  dotCommands,
  messagePicks,
  PICKER_LIMIT,
  pickerCatalog,
  pickerSections,
  pickerTrigger,
  readBox,
  rowName,
  withoutWord,
} from "../../src/dotagent/server/static/js/slash.js";
import { splitQuote } from "../../src/dotagent/server/static/js/quotebutton.js";

const NOW = Date.UTC(2026, 10, 28, 12) / 1000;
const SOURCES = {
  palette: {
    skills: [{ name: "pdf", description: "Read and make PDFs" }],
    accounts: [{ address: "me@example.com", provider_name: "Google", reads: "mail" }],
    servers: [{ name: "tavily", tools: [{}, {}] }],
  },
  agents: [
    { record: { id: "dot", name: "Dot", role: "Your assistant" } },
    { record: { id: "agt_1", name: "Lead Researcher", role: "Finds sources" } },
  ],
  teams: [{ record: { id: "team_1", name: "Launch", agents: ["agt_1"], purpose: "Ships the release" } }],
  // As `GET /api/threads/mentions` answers (item 2755): every chat, a bot's task among them, the newest first.
  chats: [
    { id: "thr_here", title: "This one", latest_at: NOW, agent_id: "dot", team_id: null },
    { id: "thr_new", title: "Café plans", latest_at: NOW - 60, agent_id: "dot", team_id: null },
    { id: "thr_team", title: "Kickoff", latest_at: NOW - 3600, agent_id: "dot", team_id: "team_1" },
    { id: "thr_task", title: "Dentist", latest_at: NOW - 86400 * 3, agent_id: "agt_1", team_id: null },
    { id: "thr_gone", title: "Taxes", latest_at: NOW - 86400 * 9, agent_id: "agt_gone", team_id: null },
  ],
  changes: { files: [{ path: "~/site/ci.yml", added: 3, removed: 1 }] },
};
const CATALOG = pickerCatalog(SOURCES, "thr_here", (ts) => `at ${ts}`);
const EMPTY_CATALOG = { skills: [], prompts: [], agents: [], teams: [], chats: [], accounts: [], apps: [], files: [] };

/** The kinds and row names of the sections for `text` typed with the caret at its end. */
function shown(text) {
  return pickerSections(pickerTrigger(text, text.length), dotCommands(), CATALOG, PICKER_LIMIT).map((section) => [section.kind, section.items.map(rowName)]);
}

test("a trigger opens at the start of a word the caret ends, and an address or a path opens nothing", () => {
  assert.deepEqual(pickerTrigger("/", 1), { trigger: "/", word: "", start: 0 });
  assert.deepEqual(pickerTrigger("look at #ci", 11), { trigger: "#", word: "ci", start: 8 });
  assert.deepEqual(pickerTrigger("ask\n@res", 8), { trigger: "@", word: "res", start: 4 });
  assert.equal(pickerTrigger("me@example", 10), null, "an address is no mention");
  assert.equal(pickerTrigger("a/b", 3), null, "a path is no command");
  assert.equal(pickerTrigger("done ", 5), null, "a finished word closes the panel");
  // An account's token holds a second "@": the word stays open while it is typed.
  assert.deepEqual(pickerTrigger("@me@ex", 6), { trigger: "@", word: "me@ex", start: 0 });
  // The caret, not the end of the text, says which word is typed (a desktop moves it with the arrows and the mouse).
  assert.deepEqual(pickerTrigger("/pd and more", 3), { trigger: "/", word: "pd", start: 0 });
});

test("slash lists Dot's commands, then the skills; at the agents, the teams, the chats, the accounts; hash the files", () => {
  assert.deepEqual(shown("/"), [
    ["command", ["/btw", "/side", "/loop", "/plan", "/model", "/stop"]],
    ["skill", ["/pdf"]],
  ]);
  assert.deepEqual(shown("@"), [
    ["agent", ["Dot", "Lead Researcher"]],
    ["team", ["Launch"]],
    ["chat", ["Café plans", "Kickoff", "Dentist", "Taxes"]],
    ["account", ["me@example.com"]],
    ["app", ["tavily"]],
  ]);
  assert.deepEqual(shown("#"), [["file", ["~/site/ci.yml"]]]);
});

test("the built-in rows describe words the composer actually reads", () => {
  const commands = dotCommands();
  assert.ok(commands.every((row) => row.detail.trim().length > 0));
  const reads = commands.map(({ token }) => readBox(`${token}${({ "/btw": " why", "/side": " why", "/loop": " 30m check" })[token] ?? ""}`, CATALOG));
  assert.deepEqual(reads.map(({ command, read }) => (read.planFirst ? "plan" : command.kind)), ["aside", "aside", "loop", "plan", "model", "stop"]);
  assert.equal(CATALOG.teams[0].detail, "Ships the release");
});

test("letters filter by name or token, case and accents aside, and an empty section is left out", () => {
  assert.deepEqual(shown("/pd"), [["skill", ["/pdf"]]]);
  assert.deepEqual(shown("/LO"), [["command", ["/loop"]]]);
  assert.deepEqual(shown("@cafe"), [["chat", ["Café plans"]]]);
  assert.deepEqual(shown("@lead-res"), [["agent", ["Lead Researcher"]]], "the token's hyphen finds the name's space");
  assert.deepEqual(shown("#zzz"), []);
});

test("each section shows at most eight rows", () => {
  const many = { ...EMPTY_CATALOG, skills: Array.from({ length: 12 }, (_, index) => ({ kind: "skill", token: `/s${index}`, name: `s${index}`, detail: "" })) };
  const [, skills] = pickerSections(pickerTrigger("/", 1), dotCommands(), many, PICKER_LIMIT);
  assert.equal(skills.items.length, 8);
});

test("the catalog's rows carry the phone's tokens and descriptions", () => {
  assert.deepEqual(
    CATALOG.agents.map((item) => [item.token, item.detail]),
    [
      ["@Dot", "Your assistant"],
      ["@Lead-Researcher", "Finds sources"],
    ],
  );
  // Each chat says whose it is: its bot's name and face, the group's for a group chat, only its time for a bot gone.
  assert.deepEqual(CATALOG.chats, [
    { kind: "chat", token: '@"Café plans"', name: "Café plans", detail: `Dot · at ${NOW - 60}`, owner: { kind: "agent", id: "dot" } },
    { kind: "chat", token: '@"Kickoff"', name: "Kickoff", detail: `Launch · at ${NOW - 3600}`, owner: { kind: "team", id: "team_1", agents: ["agt_1"] } },
    { kind: "chat", token: '@"Dentist"', name: "Dentist", detail: `Lead Researcher · at ${NOW - 86400 * 3}`, owner: { kind: "agent", id: "agt_1" } },
    { kind: "chat", token: '@"Taxes"', name: "Taxes", detail: `at ${NOW - 86400 * 9}`, owner: { kind: "agent", id: "agt_gone" } },
  ]);
  assert.equal(CATALOG.accounts[0].detail, "Google · mail");
  assert.equal(CATALOG.files[0].detail, "+3 −1");
  assert.equal(CATALOG.apps[0].detail, "2 actions");
  assert.ok(!CATALOG.chats.some((item) => item.name === "This one"), "the chat itself is not offered");
});

test("a pick puts the token and a space in place of the word; a command that acts takes the word away", () => {
  assert.deepEqual(completing("ask /pd", 4, 7, "/pdf"), { text: "ask /pdf ", caret: 9 });
  assert.deepEqual(completing("@le then", 0, 3, "@Lead-Researcher"), { text: "@Lead-Researcher  then", caret: 17 });
  assert.deepEqual(withoutWord("go /res", 3, 7), { text: "go ", caret: 3 });
});

test("at the send a skill's, an account's or an app's token is a pick, /plan first asks a plan, other tokens stay", () => {
  assert.deepEqual(messagePicks('/plan /pdf the invoice for @me@example.com, ask @Lead-Researcher about @"Dentist" #~/site/ci.yml', CATALOG), {
    words: 'the invoice for @me@example.com, ask @Lead-Researcher about @"Dentist" #~/site/ci.yml',
    skills: ["pdf"],
    accounts: [],
    apps: [],
    planFirst: true,
  });
  assert.deepEqual(messagePicks("mail @me@example.com with @tavily /pdf /pdf", CATALOG), {
    words: "mail with",
    skills: ["pdf"],
    accounts: ["me@example.com"],
    apps: ["tavily"],
    planFirst: false,
  });
  assert.equal(messagePicks("see /plan later", CATALOG).planFirst, false, "only the first word asks a plan");
  // A token the panel put at the start of a line is a pick too, and the line break after it goes with it.
  assert.deepEqual(messagePicks("/plan\n/pdf\nread this\nand that", CATALOG), {
    words: "read this\nand that",
    skills: ["pdf"],
    accounts: [],
    apps: [],
    planFirst: true,
  });
});

test("the composer does /btw, /side, /loop, /stop and /model itself, as the phone does", () => {
  assert.deepEqual(composerCommand("/btw what is due?"), { kind: "aside", question: "what is due?" });
  assert.deepEqual(composerCommand("/side\nwhy?"), { kind: "aside", question: "why?" });
  assert.deepEqual(composerCommand("/btw"), { kind: "message" });
  assert.deepEqual(composerCommand("/loop 30 m check the build"), { kind: "loop", every: "30m", message: "check the build" });
  assert.deepEqual(composerCommand("/loop soon"), { kind: "loopHow" });
  assert.deepEqual(composerCommand(" /STOP "), { kind: "stop" });
  assert.deepEqual(composerCommand("/model"), { kind: "model" });
  assert.deepEqual(composerCommand("/models please"), { kind: "message" });
});

test("the commands show whole, the page's own after Dot's six, while a list read from the daemon stops at eight", () => {
  const own = ["/auto", "/task", "/chat", "/research", "/teach"].map((token) => ({ kind: "command", token, name: token, detail: "" }));
  const [commands] = pickerSections(pickerTrigger("/", 1), [...dotCommands(), ...own], EMPTY_CATALOG, PICKER_LIMIT);
  assert.equal(commands.items.length, 11);
  assert.equal(commands.items.at(-1).token, "/teach");
});

// A quote pasted in front of the words (a Markdown quote) stands in the box as `>` lines until a draft is reopened
// and splits it into the chip. The send reads the commands and the picks from the words after it either way
// (item 2708, #1860).
const PASTED = "> an earlier line\n> and another\n\n";

test("a pasted quote does not hide /plan, a pick, /stop or /model from the send", () => {
  const plan = readBox(`${PASTED}/plan /pdf write it`, CATALOG);
  assert.equal(plan.read.planFirst, true);
  assert.deepEqual(plan.read.skills, ["pdf"]);
  assert.equal(plan.read.words, "write it");
  assert.equal(readBox(`${PASTED}/model`, CATALOG).command.kind, "model");
  assert.equal(readBox(`${PASTED}/stop`, CATALOG).command.kind, "stop");
  assert.equal(readBox(`${PASTED}/btw why?`, CATALOG).command.kind, "aside");
});

test("the quote stays where it was typed, and a reopened draft reads as a pasted quote does", () => {
  const typed = `${PASTED}/plan write it`;
  const pasted = readBox(typed, CATALOG);
  assert.equal(pasted.lead, PASTED);
  assert.equal(`${pasted.lead}${pasted.read.words}`, `${PASTED}write it`);
  // Reopened, the draft is the chip and the words after it: the same commands and picks come out.
  const reopened = readBox(splitQuote(typed).words, CATALOG);
  assert.equal(reopened.lead, "");
  assert.deepEqual(reopened.read, pasted.read);
  assert.deepEqual(reopened.command, pasted.command);
});

test("words that only start with > are read whole", () => {
  const read = readBox(">3 files please\n/plan", CATALOG);
  assert.equal(read.lead, "");
  assert.equal(read.words, ">3 files please\n/plan");
  assert.equal(read.read.planFirst, false);
  assert.equal(readBox("/plan go", CATALOG).read.planFirst, true);
});
