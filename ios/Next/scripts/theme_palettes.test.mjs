// The phone-only generator checks remain when the web parity test is removed (item 3228).

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

import { swiftSource } from "./theme_palettes.mjs";
import { contrast, mix, rgb } from "./themes/colour.mjs";

test("the checked-in Swift matches the generated phone palettes", () => {
  const written = readFileSync(new URL("../Design/ThemePalettes.swift", import.meta.url), "utf8");
  assert.equal(written, swiftSource(), "run `node ios/Next/scripts/theme_palettes.mjs` and commit what it writes");
});

test("the generator writes the whole Swift catalogue without the web files", (context) => {
  const checkout = mkdtempSync(join(tmpdir(), "dot-phone-themes-"));
  context.after(() => rmSync(checkout, { recursive: true, force: true }));
  const next = join(checkout, "ios", "Next");
  mkdirSync(join(next, "Design"), { recursive: true });
  const scripts = join(next, "scripts");
  cpSync(new URL(".", import.meta.url), scripts, { recursive: true });

  execFileSync(process.execPath, [join(scripts, "theme_palettes.mjs")], { cwd: checkout });
  const expected = readFileSync(new URL("../Design/ThemePalettes.swift", import.meta.url));
  assert.deepEqual(readFileSync(join(next, "Design", "ThemePalettes.swift")), expected);
});

test("the phone's default family emits Porcelain and Obsidian, including both contrast steps", () => {
  const swift = swiftSource();
  const sections = swift.split("\n\n");
  for (const [variant, ground, action] of [
    ["Light", "F6F6F8", "6D4C36"], ["Dark", "050608", "E7D5C0"],
  ]) {
    const name = "obsidian" + variant;
    for (const suffix of ["", "Increased"]) {
      const section = sections.find((part) => part.includes(`static let ${name}${suffix}: Palette = Palette(`));
      assert.ok(section, `missing generated ${name}${suffix} palette`);
      assert.ok(swift.includes(`case (.obsidian, .${variant.toLowerCase()}${suffix}): ${name}${suffix}`));
      const tokens = Object.fromEntries([...section.matchAll(/(\w+): RGB\(hex: 0x([0-9A-F]{6})\)/g)].map(([, key, hex]) => [key, "#" + hex]));
      if (suffix === "") {
        assert.equal(tokens.ground, "#" + ground);
        assert.equal(tokens.action, "#" + action);
      }
      const p = Object.fromEntries(Object.entries(tokens).map(([key, hex]) => [key, rgb(hex)]));
      p.attentionFill = mix(p.card, p.warn, 0.06);
      function reads(ink, background, minimum) {
        const ratio = contrast(p[ink], p[background]);
        assert.ok(ratio >= minimum, `${name}${suffix}: ${ink} on ${background} = ${ratio} < ${minimum}`);
      }
      for (const surface of ["ground", "card", "nested", "sheet", "glassFallback"]) {
        for (const ink of ["text", "secondary", "tertiary", "warn", "failure", "live"]) reads(ink, surface, 4.5);
        for (const icon of ["action", "glyph"]) reads(icon, surface, 3);
      }
      reads("onAction", "action", 4.5);
      reads("warn", "warnFill", 4.5);
      for (const ink of ["text", "secondary", "warn"]) reads(ink, "attentionFill", 4.5);
      reads("ground", "warn", 4.5);
    }
  }
});
