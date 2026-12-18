// Labels for the work log and live status.

// Test-change: Replace the retired flow-summary rules with phone work-log categories and wording.

import assert from "node:assert/strict";
import { test } from "node:test";

import { isExperimentalConnector, isExperimentalTool } from "../../src/dotagent/server/static/js/experimental.js";
import { callKind, describeArguments, shortPaths, stepGroupWords, stepKind, stepWords, toolWords } from "../../src/dotagent/server/static/js/tools.js";

test("a tool's kind: by name, by prefix, else other", () => {
  assert.equal(callKind("shell"), "command");
  assert.equal(callKind("terminal_send"), "command");
  assert.equal(callKind("read_file"), "read");
  assert.equal(callKind("edit_file"), "write");
  assert.equal(callKind("web_fetch"), "page");
  assert.equal(callKind("browser_click"), "browser");
  assert.equal(callKind("desktop_type"), "desktop");
  assert.equal(callKind("memory"), "memory");
  // An older run's step keeps its kind (item 2775).
  assert.equal(callKind("memory_save"), "memory");
  assert.equal(callKind("something_new"), "other");
  // A name that is a property of every object is no tool.
  assert.equal(callKind("constructor"), "other");
});

test("the line for a call's arguments comes from its most telling one", () => {
  assert.equal(describeArguments({ command: "ls -la" }), "ls -la");
  assert.equal(describeArguments({ action: "type", text: "hello" }), "type hello");
  assert.equal(describeArguments({ action: "click" }), "click");
  assert.equal(describeArguments({ count: 3 }), "");
  assert.equal(describeArguments(null), "");
  assert.equal(describeArguments("words"), "");
  assert.equal(describeArguments({ url: `https://example.com/${"a".repeat(300)}` }).length, 200);
});

test("a tool's row names it in words: Dot's in its own, an MCP tool by its server and what it does", () => {
  assert.equal(toolWords("edit_file"), "Edit file");
  assert.equal(toolWords("update_plan"), "Update plan");
  assert.equal(toolWords("web_search"), "Web search");
  assert.equal(toolWords("skill"), "Use skill");
  // The newer tools have their own words too (item 2276), not their names read out ("Browser requests", "Code run").
  assert.equal(toolWords("browser_requests"), "Read page requests");
  assert.equal(toolWords("code_run"), "Run code");
  assert.equal(toolWords("wait_until"), "Wait");
  // OpenCode's own tools on a Zen free model read as the Dot tool that does the same (item 2586), not "Opencode bash".
  assert.equal(toolWords("opencode_bash"), toolWords("shell"));
  assert.equal(toolWords("opencode_read"), "Read file");
  assert.equal(toolWords("opencode_write"), "Edit file");
  assert.equal(toolWords("opencode_todowrite"), "Opencode todowrite");
  // The server's name is taken off the tool's own, and the server is named as a title.
  assert.equal(toolWords("mcp__tavily__tavily_search"), "Tavily · Search");
  assert.equal(toolWords("mcp__linear__create_issue"), "Linear · Create issue");
  assert.equal(toolWords("mcp__microsoft-learn__microsoft_docs_search"), "Microsoft Learn · Microsoft docs search");
  // A tool named for its server alone keeps its name.
  assert.equal(toolWords("mcp__tavily__tavily"), "Tavily · Tavily");
  // Any other tool reads in words of its name, and a name that is a property of every object is no tool's words.
  assert.equal(toolWords("draft_reply"), "Draft reply");
  assert.equal(toolWords("constructor"), "Constructor");
});

test("tools and connectors from the unproven inventory wear the Experimental badge", () => {
  for (const tool of [
    "add_proof", "browser_extension_load", "generate_image", "mcp_resource", "show_cards",
    "safari_act", "theme_apply",
    // The tools of the features item 3131 gave a scorecard row, unproven in docs/maturity.md.
    "browser_captcha", "code_fetch", "recon", "security_scan", "show_page", "skill", "skill_save",
  ]) {
    assert.equal(isExperimentalTool(tool), true, tool);
  }
  for (const tool of ["browser_act", "desktop_act", "web_search", "schedule_list"]) {
    assert.equal(isExperimentalTool(tool), false, tool);
  }
  for (const service of [
    "google-ads", "google-analytics", "google-search-console", "canva", "higgsfield", "datadog", "plaid",
  ]) {
    assert.equal(isExperimentalConnector(service), true, service);
  }
  assert.equal(isExperimentalConnector("google"), false);
  for (const service of ["railway", "otter", "ahrefs"]) {
    assert.equal(isExperimentalConnector(service), false, service);
  }
});

test("the iPhone's unproven tools wear the Experimental badge and its proven reads do not (issue 1959, item 3072)", () => {
  for (const tool of ["phone_status", "phone_snapshot", "phone_screenshot", "phone_act", "phone_contacts_search"]) {
    assert.equal(isExperimentalTool(tool), true, tool);
  }
  for (const tool of ["phone_calendar_events", "phone_location"]) {
    assert.equal(isExperimentalTool(tool), false, tool);
  }
});

test("a helper's task keeps the last two parts of the paths in it (item 669)", () => {
  assert.equal(
    shortPaths("Görevi başlat. Önce `/Users/dogan/Library/Application Support/Dot/workspace/housestory/brief.md` oku."),
    "Görevi başlat. Önce `…/housestory/brief.md` oku.",
  );
  assert.equal(shortPaths("Read /Users/dogan/notes/2026/plan.md first"), "Read …/2026/plan.md first");
  assert.equal(shortPaths("Open /tmp/a and ~/x.md"), "Open /tmp/a and ~/x.md");
  assert.equal(shortPaths("No path here"), "No path here");
});


test("the work log keeps tool categories in call order and names Mac steps", () => {
  assert.equal(stepKind("desktop_act"), "screen");
  assert.equal(stepKind("browser_wait_text"), "web");
  assert.equal(stepKind("wait_until"), "wait");
  assert.equal(stepGroupWords(new Map([["screen", 2]])), "Took 2 steps on the Mac");
  assert.equal(stepGroupWords(new Map([["read", 1], ["command", 2], ["screen", 1]])),
    "Read 1 file, ran 2 commands and took 1 step on the Mac");
});

test("a step row with no target names its tool in the interface's words, not from its id (item 2658)", () => {
  for (const tool of ["browser_click", "desktop_snapshot", "web_search"]) {
    assert.equal(stepWords(tool, stepKind(tool), "", "done"), toolWords(tool));
  }
  // An OpenCode tool reads as its Dot twin.
  assert.equal(stepWords("opencode_bash", stepKind("opencode_bash"), "", "done"), toolWords("shell"));
});
