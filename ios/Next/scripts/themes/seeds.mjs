// The seed colours of the phone's generated themes in hex. Graphite is authored in Swift instead.
// Keep the shared seeds in parity with the web while both surfaces ship (tests/js/phonethemes.test.js).
// Columns, in each row: the three surfaces, the four inks, action/label, and warning/failure.
const ROLES = [
  "--bg", "--surface", "--surface-2",
  "--text", "--text-2", "--muted", "--faint",
  "--accent", "--on-accent",
  "--warn", "--warn-weak", "--bad",
];

const SEEDS = {
  // Phone only. Pearl is a strong dark-scheme action; its darker warm counterpart reads on Porcelain.
  obsidian: {
    light: "f6f6f8 ffffff eae8e7 202023 46454b 5e5c64 6d6972 6d4c36 ffffff 794500 f6e8cc ab3026",
    dark: "050608 141519 222328 f7f4ef c5c1bb a39f9b 8f8b86 e7d5c0 191513 f2bc4e 382c1b f18c85",
  },
  neutral: {
    light: "f3f3f3 ffffff ebebec 18181b 3f3f46 5f5f69 66666f 1b4ed8 ffffff a14a07 fdf3df b91c1c",
    dark: "000000 111111 1a1a1a f5f5f5 d4d4d4 a3a3a3 929299 346bf1 ffffff fbbf24 2a210a f87171",
  },
  paper: {
    light: "f3f2ee fffefb ebeae3 141413 3d3d3a 66655e 69685f b5532f ffffff 8f5600 fbefd3 b3261e",
    dark: "262624 30302e 383735 faf9f5 dcd9cd b9b7ab b3b1a5 d97757 1f1e1d f0b955 3b2c10 ff8f86",
  },
  clean: {
    light: "fcfcfc ffffff f4f4f5 27272a 48484e 71717b 85858d 1b4ed8 ffffff bb4d00 fcf4e8 c10007",
    dark: "0a0a0a 111111 141414 f5f5f5 c1c1c1 818181 6f6f6f 346bf1 ffffff ffb900 312108 ff6467",
  },
  rose: {
    light: "fdf7fd faf3fb f3e6f5 501854 79175d ac1668 b8387e db2777 ffffff b05109 fcf0ea 9d174d",
    dark: "1f1a24 29232d 463753 f9f8fb f1e6ed e7d0dd c9b5c1 a3004c fbd0e8 fbbf24 412f20 fbd0e8",
  },
  grove: {
    light: "f3f7f4 f3f7f4 d5e6dd 241523 483c47 746c73 7e777d 8f6410 fffaff b64a00 f4f0e1 c10007",
    dark: "1b2821 233129 325c46 fffaff d7d6d8 a5aaa9 a3aaa8 e3b34e 241523 ffb900 3f3a1c ff6768",
  },
  ocean: {
    light: "f5f7f8 f5f7f8 d8e4ee 241523 483c48 746c75 7e777f 0a6f75 fffaff b64b00 f6efe4 c10007",
    dark: "17212b 1f2934 324e66 fffaff d3d1d7 9d9fa7 9c9fa8 5bd0d6 241523 ffb900 3c3424 ff6467",
  },
  ember: {
    light: "f9f7f5 f9f7f5 eee0d9 241523 493c47 766c74 80787e b23535 fffaff b74a00 f9efe2 c10007",
    dark: "291e1a 322622 644330 fffaff d7d0d3 a59c9d a59c9c f78a7a 241523 ffb900 4b3215 ff6467",
  },
  iris: {
    light: "f8f7f9 f8f7f9 e5e0f0 241523 493c48 766c76 807780 a82c87 fffaff b74a00 f8efe5 c10007",
    dark: "1d1929 252132 433765 fffaff cecad2 938f9a 938f9b f099d8 241523 ffb900 412e23 ff6467",
  },
  midnight: {
    light: "f5f8fc ffffff e6edf7 14213d 313e58 556179 6d788d 2457c5 ffffff 9a5b00 fdf3e1 b4232a",
    dark: "0b1220 111a2e 18233b e6ecf7 bec7d8 8e9ab3 7a869d 5b8cff 0b1220 ffc56b 33260f ff8a8e",
  },
  nord: {
    light: "eceff4 f6f8fb e0e5ed 2e3440 3c4353 4c566a 646d7f 4c6d96 ffffff 9a5233 f6ebe4 a3434c",
    dark: "2e3440 3b4252 434c5e eceff4 cbd0da a3abbb a1a8b8 88c0d0 2e3440 ebcb8b 463f33 e48a91",
  },
  solarized: {
    light: "fdf6e3 fffbef eee8d5 073642 2b4f59 586e75 708285 1f6fa8 ffffff 876400 f6ecc9 b02623",
    dark: "002b36 073642 0c3f4d eee8d5 c5c8be 93a1a1 7d8f91 3ba0e6 002b36 d9a70f 2d3418 f2615d",
  },
  sepia: {
    light: "f4ecd8 faf4e6 e8dcc0 3b2f22 524332 6e5c45 82725b 8b5a2b ffffff 8a5a00 f5e7c8 9c2a1f",
    dark: "211b14 2a231a 342b20 efe4cf d4c6ae b3a185 9d8d74 d39a5e 211b14 ebbc63 3a2d14 f08f80",
  },
  forest: {
    light: "f3f6f1 fbfdfa e3ebdf 1d2a1f 364438 546456 6c7a6d 2f7d4a ffffff 8f5d00 f8eeda a83232",
    dark: "111a14 17221a 1e2b21 e3ede4 bdccbf 8fa392 7c8e7f 5cc489 0c140f f5c56e 3a2e14 ff8f8f",
  },
  contrast: {
    light: "ffffff ffffff ebebeb 000000 000000 1f1f1f 2a2a2a 0033cc ffffff 7a4300 fff2db a30000",
    dark: "000000 0a0a0a 1f1f1f ffffff f1f1f1 e0e0e0 bebebe ffd400 000000 ffc94d 332300 ff8080",
  },
};

/** The hex seeds the generator applies its phone-specific contrast rules to. */
export function themeSeeds(id, scheme) {
  const row = Object.hasOwn(SEEDS, id) ? SEEDS[id][scheme] : undefined;
  if (row === undefined) {
    throw new Error("no phone theme seed colours for " + id + "/" + scheme);
  }
  const colours = row.split(" ");
  if (colours.length !== ROLES.length) {
    throw new Error("wrong number of seed colours for " + id + "/" + scheme);
  }
  return Object.fromEntries(ROLES.map((role, index) => [role, "#" + colours[index]]));
}
