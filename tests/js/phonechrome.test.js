// Source-boundary checks complement the iPhone's run-time DesignSystemTests and UI tests.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const source = (path) => readFileSync(new URL("../../ios/Next/" + path + ".swift", import.meta.url), "utf8");

test("glass is interactive chrome, and Reduce Transparency uses an opaque backing", () => {
  const view = source("Design/Glass");
  assert.doesNotMatch(view, /func floatingGlass/);
  assert.match(view, /if reduceTransparency \{\s*content\.background\(Tone\.glassFallback, in: shape\)/);
  assert.match(view, /\.glassEffect\(\.regular\.interactive\(\), in: shape\)/);
});

test("chat floats the ask island; the watch sheet explicitly retains its solid card", () => {
  assert.match(source("App/ChatScreen"), /placement: \.floating/);
  assert.match(source("Watch/RunLive"), /placement: \.sheet/);
  assert.match(source("Components/AskDock"), /case \.sheet:[\s\S]*background\(Tone\.chatCard/);
});

test("call buttons keep their backing opaque when the camera is disabled", () => {
  const call = source("Components/CallScreen");
  assert.match(call, /GlassEffectContainer/);
  assert.doesNotMatch(call, /\.disabled\([^\n]*\)\s*\.opacity\(/);
  assert.match(call, /\.accessibilityIdentifier\("call\.showdot"\)/);
  assert.match(call, /\.accessibilityAddTraits\(talk\.muted \? \.isSelected/);
});

test("content cards do not draw decorative separator outlines", () => {
  for (const card of ["ShownActionCard", "ShownChartCard", "ShownPostsCard", "ChoiceCard", "LoadEarlierPill"]) {
    assert.doesNotMatch(source("Components/" + card), /\.strokeBorder\(Tone\.separator/, card);
  }
  assert.match(source("Components/ShownChartCard"), /AxisGridLine\(\)/);
});
