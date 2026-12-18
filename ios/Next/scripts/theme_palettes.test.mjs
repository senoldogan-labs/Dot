// The phone-only generator checks remain when the web parity test is removed (item 3228).

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

import { swiftSource } from "./theme_palettes.mjs";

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
