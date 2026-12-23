import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const source = (name) => readFileSync(new URL("../../ios/Next/" + name + ".swift", import.meta.url), "utf8");

test("only root scroll content makes up a missing floating-bar inset", () => {
  const tabs = source("App/Tabs");
  assert.ok(tabs.includes("max(0, viewportBottom - barTop + gap)"), "only the unfunded part of the gap is reserved");
  assert.ok(tabs.includes("$0.frame(in: .global).maxY - $0.safeAreaInsets.bottom"), "use the viewport's already-inset edge");
  assert.ok(tabs.includes("$0.frame(in: .global).minY"), "measure the real floating bar");
  assert.ok(tabs.includes("visible ? barTop : nil"), "no reservation for a hidden bar");
  assert.equal((source("App/Home").match(/\.floatingHomeBar\(/g) || []).length, 2, "one native inset per shell branch");
  assert.ok(source("App/Home").includes(".clearHomeBarAtScrollEnd()"), "Chats and Today");
  assert.ok(source("Settings/SettingsRoot").includes(".clearHomeBarAtScrollEnd(!showsClose)"), "Settings root and its search results");
  assert.ok(!source("App/ChatTasks").includes(".clearHomeBarAtScrollEnd()"), "the current Tasks sheet has no root bar");
});

test("a pushed page takes the floating bar's whole height (item 3893)", () => {
  const tabs = source("App/Tabs");
  assert.ok(tabs.includes("$0.size.height } action: { barHeight = $0 }"), "measure the bar's own height");
  assert.ok(tabs.includes("visible ? barHeight : 0"), "no reservation for a hidden bar");
  assert.ok(tabs.includes(".safeAreaPadding(.bottom, barHeight > 0 ? barHeight + Space.s : 0)"), "the page reads nothing of itself");
  const chrome = source("Settings/SettingsKit").split("func pushedPageChrome")[1]?.split("\n}")[0] ?? "";
  assert.ok(chrome.includes(".clearHomeBarOnPushedPage()"), "every pushed page of Settings, in one place");
  // The pages pushed below another page, each by its own link.
  const pushes = [
    ["App/Live", "HiddenChatsList(scope: scope, query: hiddenQuery).textArea(.list)"],
    ["App/NeedBox", "BotTemplatePage(template: pick.template, made: made)"],
    ["Activity/ActivityHome", "MacPage()"],
    ["Activity/ActivityHome", "InitiativePage(actions: actions)"],
    ["Activity/ActivityHome", "WatchersPage(actions: actions)"],
  ];
  for (const [file, page] of pushes) assert.ok(source(file).includes(`${page}.pushedPageChrome(clearPushes)`), page);
});

test("a pushed page has an opaque bar in the page's own colour and its native back button (item 3700)", () => {
  const kit = source("Settings/SettingsKit");
  const chrome = kit.split("func pushedPageChrome")[1]?.split("\n}")[0] ?? "";
  assert.ok(chrome.includes(".toolbarBackground(Tone.ground, for: .navigationBar)"), "the page's own colour, no band");
  assert.ok(chrome.includes(".toolbarBackgroundVisibility(.visible, for: .navigationBar)"), "no text behind the title and the clock");
  assert.ok(chrome.includes(".scrollEdgeEffectHidden(true, for: .top)"), "the system's edge would tint the bar");
  // iOS puts a search field with no place of its own at the foot, where the floating bar stands over it.
  for (const page of ["Settings/SavedPages", "App/Teams", "Settings/VaultPages", "Settings/SettingsRoot"]) {
    assert.match(source(page), /\.searchable\([\s\S]{0,400}?placement: \.navigationBarDrawer\(displayMode: \.always\)/, page);
  }
  assert.doesNotMatch(chrome, /navigationBarBackButtonHidden|\.toolbar\(\.hidden/);
  assert.ok(source("Settings/SettingsRoot").includes(".pushedPageChrome(!showsClose)"), "keep the settings sheet's own chrome");
  assert.ok(source("App/BotProfile").includes("var clearPushes: Bool = true"), "a profile pushed over its chat");
});

test("style follows direct push destinations, not modal roots or rows elsewhere", () => {
  const rows = source("Components/Rows").split("struct NavigationRow")[1].split("struct InkSwitchStyle")[0];
  assert.ok(rows.includes("destination().pushedPageChrome(clearPushes)"), "a closure destination opens with the stack's opt-in");
  assert.ok(source("Settings/SettingsKit").includes("@Entry var clearNestedPushes: Bool = false"), "opt out by default");
  assert.ok(source("Settings/SettingsRoot").includes(".environment(\\.clearNestedPushes, !showsClose)"), "a modal settings stack resets the opt-in");
  assert.ok(source("Settings/SchedulesPages").includes("ScheduleHistoryPage(schedule: schedule).pushedPageChrome(clearPushes)"), "schedule history is also a push");
  assert.ok(source("Settings/ConnectAppsSheet").includes(".environment(\\.clearNestedPushes, false)"), "the apps sheet resets the stack policy");
  assert.ok(source("App/BotProfile").includes("BotEditPage(botId: botId).pushedPageChrome(clearPushes)"), "the profile's separate edit push");
});
