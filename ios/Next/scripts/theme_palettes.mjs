// Build Dot Next's light, dark and Increase Contrast palettes from its own seed colours (items 2282 and 3404).
// The script and its inputs under themes/ do not read the web interface. Graphite remains hand-made in Swift.
// While both interfaces exist, tests/js/phonethemes.test.js checks the seed colours against the web.
//
// A hue the web names (the page, the cards, the inks, the action, the warning and the failure) is kept; only its
// lightness moves, and only where a phone rule needs it: a card that is not lighter than the page in light, a nested
// fill too close to the page, an ink under its contrast minimum on one of the five surfaces (4.5:1 for words, 3:1 for
// glyphs, the rule `ContrastAudit` holds every palette to). Every role so moved is named in the palette's comment.
//
// Usage: node ios/Next/scripts/theme_palettes.mjs        (writes the Swift file)

import { realpathSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { contrast, luminance, mix, oklchToRgb, readableOn, rgb, rgbToOklch, toHex } from "./themes/colour.mjs";
import { themeSeeds } from "./themes/seeds.mjs";

const OUTPUT = new URL("../Design/ThemePalettes.swift", import.meta.url);

/** The web's themes in its own order (theme.js `THEMES`), as the phone's `AppTheme` cases name them. */
export const THEME_IDS = [
  "neutral",
  "paper",
  "clean",
  "rose",
  "grove",
  "ocean",
  "ember",
  "iris",
  "midnight",
  "nord",
  "solarized",
  "sepia",
  "forest",
  "graphite",
  "contrast",
];
/** The theme the phone draws by hand (its colours predate the themes and stay exactly as they were). */
const HAND_MADE = "graphite";
const SWIFT_CASES = { contrast: "highContrast" };
const NAMES = { contrast: "High contrast" };

const TEXT = 4.5;
const GLYPH = 3;
// A little over each minimum, so that rounding to a hex never lands a pair under it.
const HEADROOM = 0.05;
// One step between two surfaces in OKLCH lightness: the light page under its cards, the nested fill under the page.
const PAGE_STEP = 0.035;
const NESTED_STEP = 0.025;
// The helper-at-work blue of the graphite family, solved on each theme's surfaces (the web has no such role).
const LIVE = { light: "#0a5fb8", dark: "#5ab0f0" };
// Increase Contrast: how far the surfaces spread and what each ink reads at (the graphite family's own steps).
const INCREASED = {
  light: { ground: -0.02, nested: -0.03 },
  dark: { ground: -0.04, nested: 0.02 },
  text: 10,
  secondary: 7,
  tertiary: 6,
  glyph: 4.5,
  // The action is a fill with its label on it (3:1, the rule of a control): moving it toward white would leave the
  // theme's own label unreadable on it.
  action: GLYPH,
  signal: 6,
  onAction: 4.5,
};

/** A colour rounded to the hex it is written as, so that every measure is of what the Swift file holds. */
function rounded(colour) {
  return rgb(toHex(colour));
}

function withLightness(colour, lightness) {
  return rounded(oklchToRgb({ ...rgbToOklch(colour), L: Math.min(1, Math.max(0, lightness)) }));
}

function stepped(colour, step) {
  return withLightness(colour, rgbToOklch(colour).L + step);
}

/** `colour` solved to read at `least` on every one of `surfaces`, moved in lightness away from the worst one; null when no lightness does. */
function reachedOn(colour, surfaces, least) {
  let solved = rounded(colour);
  for (let round = 0; round < 4; round += 1) {
    const worst = surfaces.reduce((one, other) => (contrast(solved, other) < contrast(solved, one) ? other : one));
    if (contrast(solved, worst) >= least) {
      return solved;
    }
    solved = rounded(readableOn(solved, worst, least + HEADROOM));
  }
  return null;
}

function solvedOn(colour, surfaces, least) {
  const solved = reachedOn(colour, surfaces, least);
  if (solved === null) {
    throw new Error(`no lightness of ${toHex(colour)} reads at ${least} on ${surfaces.map(toHex).join(", ")}`);
  }
  return solved;
}

/** `colour` moved toward `least` on every surface as far as its lightness goes: the Increase Contrast inks, which reach
 * their stronger ratio where a lightness does and stop at black or white where none does. */
function strongestOn(colour, surfaces, least) {
  let solved = rounded(colour);
  for (let round = 0; round < 4; round += 1) {
    const worst = surfaces.reduce((one, other) => (contrast(solved, other) < contrast(solved, one) ? other : one));
    if (contrast(solved, worst) >= least) {
      return solved;
    }
    solved = rounded(readableOn(solved, worst, least + HEADROOM));
  }
  return solved;
}

/** The label on the action: the web's, or the page's own colour where the action had to move past the web's label. */
function labelOn(label, ground, action, least) {
  return reachedOn(label, [action], least) ?? solvedOn(ground, [action], least);
}

/** The five surfaces of a phone palette from the web's tokens: the page, the card, the nested fill, the sheet, the glass. */
function surfaces(tokens, scheme, lightPageStep) {
  const page = rgb(tokens["--bg"]);
  const surface = rgb(tokens["--surface"]);
  const second = rgb(tokens["--surface-2"]);
  if (scheme === "dark") {
    // The web steps a dark card above its page and the second surface above the card already.
    const card = rounded(surface);
    const nested = luminance(second) > luminance(card) ? rounded(second) : stepped(card, PAGE_STEP);
    return { ground: rounded(page), card, nested, sheet: rounded(mix(page, card, 0.5)), glassFallback: rounded(mix(card, nested, 0.5)) };
  }
  // In light a card is never darker than the page: the lighter of the two is the card, the page a step under it in its
  // own hue, and the nested fill a step under the page.
  const card = rounded(luminance(surface) >= luminance(page) ? surface : page);
  const cardLightness = rgbToOklch(card).L;
  const ground = rgbToOklch(page).L <= cardLightness - lightPageStep ? rounded(page) : withLightness(page, cardLightness - lightPageStep);
  const groundLightness = rgbToOklch(ground).L;
  const nested = rgbToOklch(second).L <= groundLightness - NESTED_STEP ? rounded(second) : withLightness(second, groundLightness - NESTED_STEP);
  return { ground, card, nested, sheet: ground, glassFallback: rounded(mix(card, ground, 0.4)) };
}

/** The inks of a palette on its surfaces, each at its least ratio. */
function inks(tokens, surface, scheme, least, solve) {
  const all = [surface.ground, surface.card, surface.nested, surface.sheet, surface.glassFallback];
  const action = solve(rgb(tokens["--accent"]), all, least.action);
  const warnFill = rounded(rgb(tokens["--warn-weak"]));
  return {
    text: solve(rgb(tokens["--text"]), all, least.text),
    secondary: solve(rgb(tokens["--text-2"]), all, least.secondary),
    tertiary: solve(rgb(tokens["--muted"]), all, least.tertiary),
    glyph: solve(rgb(tokens["--faint"]), all, least.glyph),
    action,
    onAction: labelOn(rgb(tokens["--on-accent"]), surface.ground, action, least.onAction),
    // The amber reads on every surface, on its own fill, and under the page's colour (the tab badge).
    warn: solve(rgb(tokens["--warn"]), [...all, warnFill], least.signal),
    warnFill,
    failure: solve(rgb(tokens["--bad"]), all, least.signal),
    live: solve(rgb(LIVE[scheme]), all, least.signal),
  };
}

const NORMAL_LEAST = { text: TEXT, secondary: TEXT, tertiary: TEXT, glyph: GLYPH, action: GLYPH, onAction: TEXT, signal: TEXT };

/** A palette of a theme for a scheme, the Increase Contrast step too, with the roles moved from the web's own colour. */
function palettes(id, scheme) {
  const tokens = themeSeeds(id, scheme);
  // Porcelain is intentionally just off white: keep its exact ground below the white card.
  const surface = surfaces(tokens, scheme, id === "obsidian" ? 0.02 : PAGE_STEP);
  const ink = inks(tokens, surface, scheme, NORMAL_LEAST, solvedOn);
  const normal = { ...surface, ...ink, separatorOpacity: 0.06 };
  const spread = INCREASED[scheme];
  // The page spreads from the cards unless that would cost an ink tier its ratio on it (an ink at black or white
  // already, as High contrast's): then it stays where it was.
  const spreadGround = stepped(surface.ground, spread.ground);
  const keepsRatio = ["text", "secondary", "tertiary", "glyph"].every(
    (role) => reachedOn(ink[role], [spreadGround], contrast(ink[role], surface.ground) + 0.02) !== null,
  );
  const ground = keepsRatio ? spreadGround : surface.ground;
  const nested = stepped(surface.nested, spread.nested);
  const increasedSurface =
    scheme === "dark"
      ? { ground, card: surface.card, nested, sheet: rounded(mix(ground, surface.card, 0.5)), glassFallback: surface.glassFallback }
      : { ground, card: surface.card, nested, sheet: ground, glassFallback: surface.card };
  // An ink tier reads at least as well on the darker or lighter page of Increase Contrast as it did on the page before.
  const kept = (role) => toHex(strongestOn(ink[role], [ground], contrast(ink[role], surface.ground) + 0.02));
  const increasedTokens = {
    ...tokens,
    "--text": kept("text"),
    "--text-2": kept("secondary"),
    "--muted": kept("tertiary"),
    "--faint": kept("glyph"),
    "--accent": toHex(ink.action),
    "--on-accent": toHex(ink.onAction),
    "--warn": toHex(ink.warn),
    "--bad": toHex(ink.failure),
  };
  const increasedInk = inks(increasedTokens, increasedSurface, scheme, INCREASED, strongestOn);
  const increased = { ...increasedSurface, ...increasedInk, warnFill: ink.warnFill, separatorOpacity: 0.14 };
  const sources = {
    ground: tokens["--bg"],
    card: tokens["--surface"],
    nested: tokens["--surface-2"],
    text: tokens["--text"],
    secondary: tokens["--text-2"],
    tertiary: tokens["--muted"],
    glyph: tokens["--faint"],
    action: tokens["--accent"],
    onAction: tokens["--on-accent"],
    warn: tokens["--warn"],
    failure: tokens["--bad"],
  };
  // A light page whose card is the web's page (the web draws its cards on the page) is the card, not a move.
  const moved = Object.entries(sources)
    .filter(([role, source]) => toHex(normal[role]) !== source.toLowerCase())
    .filter(([role]) => !(role === "card" && scheme === "light" && toHex(normal.card) === tokens["--bg"].toLowerCase()))
    .map(([role]) => role);
  return { normal, increased, moved };
}

const ROLES = [
  ["ground", "card", "nested"],
  ["sheet", "glassFallback"],
  ["text", "secondary", "tertiary"],
  ["glyph", "action", "onAction"],
  ["warn", "warnFill", "failure"],
  ["live"],
];

function swiftHex(colour) {
  return `RGB(hex: 0x${toHex(colour).slice(1).toUpperCase()})`;
}

function swiftPalette(name, palette, comment) {
  const lines = ROLES.map((group) => group.map((role) => `${role}: ${swiftHex(palette[role])}`).join(", "));
  lines[lines.length - 1] += `, separatorOpacity: ${palette.separatorOpacity.toFixed(2)}`;
  return [`    /// ${comment}`, `    static let ${name}: Palette = Palette(`, ...lines.map((line, index) => `        ${line}${index < lines.length - 1 ? "," : ")"}`)].join("\n");
}

function swiftCase(id) {
  return SWIFT_CASES[id] ?? id;
}

function themeName(id) {
  return NAMES[id] ?? capitalised(id);
}

function capitalised(id) {
  return id.charAt(0).toUpperCase() + id.slice(1);
}

/** The Swift source of every generated palette and the switch that picks one by theme and variant. */
export function swiftSource() {
  const blocks = [];
  const cases = [];
  for (const id of [...THEME_IDS, "obsidian"]) {
    if (id === HAND_MADE) {
      cases.push(`        case (.${id}, _): of(variant)`);
      continue;
    }
    const name = swiftCase(id);
    for (const scheme of ["light", "dark"]) {
      const { normal, increased, moved } = palettes(id, scheme);
      const prefix = `${name}${capitalised(scheme)}`;
      const note = moved.length === 0 ? "none" : moved.join(", ");
      const description = id === "obsidian"
        ? (scheme === "light" ? "Porcelain Light: the phone's light ground and warm action." : "Obsidian Dark: the phone's dark ground and pearl action.")
        : `${themeName(id)}, ${scheme}. Moved in lightness from the web's colour: ${note}.`;
      blocks.push(swiftPalette(prefix, normal, description));
      blocks.push(swiftPalette(`${prefix}Increased`, increased, `${themeName(id)}, ${scheme}, Increase Contrast.`));
      cases.push(`        case (.${name}, .${scheme}): ${prefix}`);
      cases.push(`        case (.${name}, .${scheme}Increased): ${prefix}Increased`);
    }
  }
  return [
    "// Generated by ios/Next/scripts/theme_palettes.mjs from the phone's theme seeds; do not edit by hand.",
    "",
    "extension Palette {",
    "    /// The palette of `theme` in `variant`: Graphite's own four, or the generated theme colours.",
    "    static func of(_ theme: AppTheme, _ variant: PaletteVariant) -> Palette {",
    "        switch (theme, variant) {",
    ...cases,
    "        }",
    "    }",
    "",
    blocks.join("\n\n"),
    "}",
    "",
  ].join("\n");
}

// Compared as real paths: a script reached through a symlink (macOS /var is /private/var) is still this one.
if (process.argv[1] !== undefined && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  writeFileSync(OUTPUT, swiftSource());
  console.log(`wrote ${fileURLToPath(OUTPUT)}`);
}
