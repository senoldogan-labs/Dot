// Source-boundary checks complement the iPhone's run-time DesignSystemTests and UI tests.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

const source = (path) => readFileSync(new URL("../" + path + ".swift", import.meta.url), "utf8");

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

test("the chat header mascot stands on the chat, larger and lower, with no bar over Dot's chat (items 3504, 3570 and 3605)", () => {
  const head = source("Components/MascotView").split("struct MascotHead")[1].split("struct TypingBubble")[0];
  // Only the name and status word stand on a capsule (item 3629), filled as the composer is, so that they read over the
  // text scrolled under them (item 3699); the face itself wears no glass or background.
  assert.equal((head.match(/composerGlass|interactiveGlass|glassEffect|\.background\(/g) ?? []).length, 1);
  assert.match(head, /\.composerGlass\(in: Capsule\(\)\)/);
  assert.match(head, /DotMascot\(session: session, feed: feed, size: size\.head, restsWhenIdle: true\)/);
  assert.match(head, /\.frame\(minWidth: Metric\.hit, minHeight: Metric\.hit\)/);
  // Settings › Chat › Size (item 4064): Medium, the size before the setting, is 64 pt and stands 28 pt lower.
  const sizes = source("Settings/SettingsPrefs").split("enum MascotSize")[1].split("var hero")[0];
  const side = Number(sizes.match(/case \.medium: (\d+)/)[1]);
  assert.equal(side, 64, "the header mascot is 64 pt (item 3605), bigger than the 40 pt glass circle it was in");
  assert.match(source("Settings/SettingsPrefs"), /var drop: CGFloat \{ head \/ 2 - 4 \}/, "and its head stands lower (item 3629)");
  assert.match(head, /\.offset\(y: showsPlayer \? size\.drop : 0\)/);
  const chat = source("App/ChatScreen");
  assert.match(chat, /\.toolbarBackground\(\.hidden, for: \.navigationBar\)/);
  assert.match(chat, /\.scrollEdgeEffectStyle\(\.hard, for: \.top\)/);
  // In Dot's own chat the band itself is the background the owner asked away (item 3605): no lighter bar, no
  // hairline, in light and dark alike. Other chats keep the hard edge item 3570 gave them.
  // Only under the mascot's head: a chat whose title is a pill keeps the band (item 3867).
  assert.match(chat, /\.scrollEdgeEffectHidden\(wearsMascotHead, for: \.top\)/);
  assert.match(chat, /var wearsMascotHead: Bool \{ showsMascot && withDot && botChat != nil \}/);
  assert.match(source("App/Live"), /\.scrollEdgeEffectHidden\(true, for: \.top\)/, "the new chat's day strip too");
  // Nothing beside Back, the call and the ⋯ may join the bar: a third button moved the whole head aside (item 4039). The
  // way to the live picture stands in the ⋯ menu (item 4163).
  assert.doesNotMatch(source("Watch/RunLive"), /ToolbarItem\(placement: \.topBarTrailing\)[\s\S]{0,400}chat\.watchLive/);
  assert.match(source("App/BotChat"), /identifier: "chat\.watchLive"/);
  assert.match(head, /\.frame\(maxWidth: Metric\.headerHeadWidth\)/, "the name and status word fit the bar's middle");
  // Under the head the transcript fades itself out, at every text size, and nothing is painted over it: the chat's
  // ground drawn there read as a bar (item 4074, which replaces item 4039's drawing over it).
  const fade = chat.split("struct EndsUnderHead")[1].split("/// When a chat looks")[0];
  assert.match(fade, /content\.mask \{/);
  assert.doesNotMatch(fade, /isAccessibilitySize|Tone\.|\.overlay/);
  // The head's room is a top safe-area bar, not an inset, so the hard edge's band extends under the mascot head where
  // it hangs below the navigation bar, instead of its line crossing the status word.
  const topBar = /\.safeAreaBar\s*\(\s*edge\s*:\s*\.top\s*[,)]/;
  const topInset = /\.safeAreaInset\s*\(\s*edge\s*:\s*\.top\s*[,)]/;
  assert.match(chat, topBar);
  assert.doesNotMatch(chat, /ChatSwitcherBar/, "no strip of the helpers' chats under the header (item 3954)");
  assert.doesNotMatch(chat, topInset, "the chat header uses a top bar, not a top inset");
  assert.match(chat, /headerClearance\(work, hero: mascotHero\(items: items, placeholder: false\)\)/);
  assert.match(source("Settings/SettingsKit"), /\.scrollEdgeEffectStyle\(\.hard, for: \.top\)/);
  const header = source("App/BotChat");
  const sharedBar = header.split("struct ChatHeaderBar")[1]?.split("\n}")[0] ?? "";
  assert.match(sharedBar, topBar, "the shared chat header uses a top bar");
  assert.doesNotMatch(sharedBar, topInset, "the shared chat header does not add a top inset");
  const usesChatHeaderBar = /\.modifier\s*\(\s*ChatHeaderBar\s*\(/;
  assert.match(chat, usesChatHeaderBar, "the open chat uses the shared header bar");
  const emptyHeader = header.split("struct EmptyBotHeader:")[1]?.split("\n}")[0] ?? "";
  assert.match(emptyHeader, usesChatHeaderBar, "the empty chat uses the shared header bar too");
  for (const [file, screen] of [["App/Live", "BotNewChat"], ["App/GroupChat", "TeamNewChat"]]) {
    const body = source(file).split("struct " + screen + ":")[1]?.split("\n}")[0] ?? "";
    assert.match(body, /\.modifier\s*\(\s*EmptyBotHeader\s*\(/, screen + " uses the shared empty chat header");
  }
  assert.match(header, /\.accessibilityIdentifier\("botChat\.pill"\)/);
  assert.match(header, /\.accessibilityIdentifier\("botChat\.menu"\)/);
  // The pill and the controls, in a bot's header and in a task's (item 3909).
  assert.equal(header.match(/\.sharedBackgroundVisibility\(\.hidden\)/g).length, 4);
  // The call and ⋯ share one capsule (item 3802), which with ⋯ alone is a circle.
  assert.match(header, /\.accessibilityIdentifier\("botChat\.menu"\)\s*\n\s*\}\s*\n\s*\.interactiveGlass\(in: Capsule\(\)\)/);
});

test("the composer's @ rows wear each agent's own coloured face (item 3508)", () => {
  const words = source("App/Words");
  assert.match(words, /owner: \.bot\(id: bot\.record\.id\)/, "an agent row names its bot");
  assert.match(words, /owner: \.group\(id: team\.record\.id\)/, "a group row names its group");
  const composer = source("Components/Composer");
  const mark = composer.split("func pickerMark")[1].split("\n}")[0];
  assert.match(mark, /case \.bot\(let id\) where id == dotAgentId:\s*\n\s*DotFace\(size: Metric\.slotFace\)/);
  assert.match(mark, /BotFace\(id: id, look: app\.agents\.first \{ \$0\.record\.id == id \}\?\.record\.look, size: Metric\.slotFace\)/);
  assert.match(mark, /TeamFaces\(members: app\.teams\.first \{ \$0\.record\.id == id \}\?\.members \?\? \[\]/);
  assert.match(composer, /pickerMark\(item\)\.iconSlot\(\)/, "the face keeps the row's mark slot");
  const list = composer.split("var suggestionList")[1].split("extension ComposerView")[0];
  assert.match(list, /\.frame\(minHeight: Metric\.hit\)/, "the row height is unchanged");
  assert.match(composer, /\.accessibilityIdentifier\("picker\.row"\)/, "the row identifier is unchanged");
});

test("the chat's notices and events begin at the left and stand plain, in the chat's own inks (items 3806 and 4269)", () => {
  const drawn = source("Components/ChatNotices");
  const notice = drawn.split("struct ChatNotice<")[1].split("struct ChatEvent")[0];
  assert.match(notice, /VStack\(alignment: \.leading/);
  assert.match(notice, /text\(line\)[^\n]*\.textSelection\(\.enabled\)/, "the lines stay selectable");
  assert.match(notice, /\.fontWeight\(\.medium\)\.foregroundStyle\(Tone\.secondary\)/, "the title is the stronger line, behind the messages");
  assert.match(notice, /text\(line\)\.foregroundStyle\(Tone\.tertiary\)/);
  assert.match(notice, /\.accessibilityAddTraits\(titleTraits\)/);
  const event = drawn.split("struct ChatEvent")[1].split("struct NoticeButtonStyle")[0];
  for (const shape of [notice, event]) {
    assert.match(shape, /\.frame\(maxWidth: \.infinity, alignment: \.leading\)/);
    assert.doesNotMatch(shape, /multilineTextAlignment/);
  }
  for (const shape of [notice, event]) assert.doesNotMatch(shape, /\.background\(|Symbol\(name:|Tone\.(warn|failure)/);
  const ends = source("Components/RunEndCards");
  assert.match(ends, /titleIdentifier: "end\.line", titleTraits: \.isHeader/, "every end keeps its end.line id and is a heading");
  assert.doesNotMatch(ends, /Tone\.(warn|failure)|exclamationmark\.triangle", context/, "no end wears a warning colour");
  assert.match(source("Components/WorkLog"), /anchorStandsAsNotice\(status: anchor\.status, severity: anchor\.severity\)/);
});

test("every page pulled down reads to its end (item 3953)", () => {
  const root = new URL("../", import.meta.url);
  const bare = readdirSync(root, { recursive: true })
    .filter((path) => path.endsWith(".swift") && /\.refreshable\b/.test(readFileSync(new URL(path, root), "utf8")));
  assert.deepEqual(bare, [], "SwiftUI cancels a bare pull when its read redraws the page: use pullsToRefresh");
});

test("a group of steps starts folded and opens flush with its own line, while a run works and after (item 4075)", () => {
  const log = source("Components/WorkLog");
  const run = log.split("struct StepRun")[1].split("struct ToolGroupRow")[0];
  assert.doesNotMatch(run, /foldSteps/, "Fold steps folds a finished run's \"Worked for\" line, never opens a group");
  const group = log.split("struct ToolGroupRow")[1].split("func groupSymbol")[0];
  assert.match(group, /@State private var open: Bool = false/);
  assert.doesNotMatch(group, /\.padding\(\.leading/, "the rows stand under the line's own icon and words");
  const fold = log.split("struct WorkFoldView")[1].split("enum PlanRunState")[0];
  assert.doesNotMatch(fold, /\.padding\(\.leading/, "so do the rows under \"Worked for\"");
});
