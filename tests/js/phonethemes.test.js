// Item 3228 can remove this web parity test with the interface; run the imported phone-only checks directly.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import "../../ios/Next/scripts/theme_palettes.test.mjs";
import { THEME_IDS } from "../../ios/Next/scripts/theme_palettes.mjs";
import { themeSeeds } from "../../ios/Next/scripts/themes/seeds.mjs";

function webLookTokens(css, id, scheme) {
  const selector = { neutral: ":root", paper: ':root[data-theme="paper"]' }[id];
  assert.ok(selector, "no web CSS selector for " + id);
  const block = css.split("\n" + selector + " {").slice(1)
    .map((rest) => rest.slice(0, rest.indexOf("\n}")))
    .find((body) => /^\s*--bg:/m.test(body));
  assert.ok(block, "no web CSS colour block for " + id);
  const pairs = block.matchAll(/^\s*(--[a-z0-9-]+):\s*light-dark\((#[0-9a-f]{6}),\s*(#[0-9a-f]{6})\);/gim);
  return Object.fromEntries(Array.from(pairs, (pair) => [pair[1], pair[scheme === "light" ? 2 : 3]]));
}

test("the phone lists the same themes in order and keeps their original seed colours", async () => {
  const staticRoot = new URL("../../src/dotagent/server/static/", import.meta.url);
  const { PALETTES } = await import(new URL("js/appearance/palettes.js", staticRoot));
  const { MORE_PALETTES, MORE_THEMES } = await import(new URL("js/appearance/palettes-more.js", staticRoot));
  const { paletteTokens } = await import(new URL("js/appearance/tokens.js", staticRoot));
  const css = readFileSync(new URL("css/themes.css", staticRoot), "utf8");
  assert.deepEqual(THEME_IDS, ["neutral", "paper", ...Object.keys(PALETTES), ...MORE_THEMES.map(([id]) => id)]);
  for (const id of THEME_IDS.filter((theme) => theme !== "graphite")) {
    for (const scheme of ["light", "dark"]) {
      const palette = PALETTES[id] ?? MORE_PALETTES[id];
      const web = palette === undefined ? webLookTokens(css, id, scheme) : paletteTokens(palette[scheme]);
      const phone = themeSeeds(id, scheme);
      assert.deepEqual(phone, Object.fromEntries(Object.keys(phone).map((role) => [role, web[role]])), id + "/" + scheme);
    }
  }
});
