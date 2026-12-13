import assert from "node:assert/strict";
import { test } from "node:test";

import { appIconFile, appIconOf, spotColour, tabIconSvg } from "../../src/dotagent/server/static/js/appicon.js";
import { DOT_LOOK, lookHex } from "../../src/dotagent/server/static/js/dotlook.js";

test("a saved app icon is kept, and none or an unknown one is the minimal default", () => {
  assert.equal(appIconOf("plush"), "plush");
  assert.equal(appIconOf(null), "minimal");
  assert.equal(appIconOf("sparkly"), "minimal");
});

test("each app icon's files are in its own folder", () => {
  assert.equal(appIconFile("minimal", "touch-icon-180.png"), "/icons/touch-icon-180.png");
  assert.equal(appIconFile("plush", "icon-192.png"), "/icons/plush/icon-192.png");
});

test("the tab's icon names its state and wears a spot only while Dot works or waits", () => {
  const picture = "data:image/png;base64,AAAA";
  for (const state of ["idle", "working", "waiting"]) {
    const svg = tabIconSvg(picture, state);
    assert.match(svg, new RegExp(`data-state="${state}"`));
    assert.match(svg, /<image href="data:image\/png;base64,AAAA"/);
    assert.equal(svg.includes("<circle"), state !== "idle");
  }
});

test("the spot of a waiting Dot is Dot's own colour, never the notification blue (item 2983)", () => {
  const picture = "data:image/png;base64,AAAA";
  assert.equal(lookHex(DOT_LOOK), "#f0b429", "Dot before the owner chooses is amber");
  assert.match(tabIconSvg(picture, "waiting"), /fill="#f0b429"/);
  assert.match(tabIconSvg(picture, "waiting", lookHex({ ...DOT_LOOK, colour: "violet" })), /fill="#8b5cf6"/, "a look the owner chose");
  assert.doesNotMatch(tabIconSvg(picture, "waiting"), /#2496e8/i);
  assert.equal(spotColour("idle", "#123456"), undefined);
  assert.equal(spotColour("working", "#123456"), "#f5a623", "working keeps its amber spot");
});

test("waiting for you never looks like working, even in the amber both share by default (item 2983)", () => {
  const picture = "data:image/png;base64,AAAA";
  const amber = lookHex(DOT_LOOK);
  assert.equal(spotColour("working", amber) === "#f5a623" && amber === "#f0b429", true, "two ambers, near alike");
  const working = tabIconSvg(picture, "working", amber);
  const waiting = tabIconSvg(picture, "waiting", amber);
  assert.equal(working.match(/<circle/g)?.length, 1, "working is one plain spot");
  assert.equal(waiting.match(/<circle/g)?.length, 2, "waiting is a spot with a white centre");
  // A ring, not a colour alone: a white centre smaller than the spot. How wide the ring is the design's to change.
  const radii = [...waiting.matchAll(/<circle[^>]*\sr="(\d+)"/g)].map((found) => Number(found[1]));
  assert.equal(radii.length, 2);
  assert.ok(radii[1] > 0 && radii[1] < radii[0], `the centre (${radii[1]}) is smaller than the spot (${radii[0]})`);
  assert.match(waiting, /<circle[^>]*\sr="\d+" fill="#fff"\/>/, "the centre is white");
});
