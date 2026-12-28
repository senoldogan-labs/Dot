# Design principles

How Dot Next looks and behaves. [Phone](phone.md) has each screen, and the values live in
[ios/Next/Design](https://github.com/senoldogann/Dot/tree/main/ios/Next/Design).

## One plain design

- Few words, few buttons. A message shows no buttons under it; a hold opens what it can do. The composer's send button
  stops the run while a run works and the box is empty. One exception, for a video alone (the owner's ask of
  2026-12-24, item 4057): the card of a video an answer names has Save video, Share and ⋯ under its picture.
- Each bot and each group chat has one chat. Start fresh leaves it for an empty one, and the old chat stays listed.
  Its other chats that wait, work or just ended stand as branches under its row on the home, and open from its name in a
  chat, so that going between them takes no way back.
- Build a page from the shared parts: `SettingsScroll` and `GroupedSection` for settings, `EmptyState` for nothing to
  show. A page brings no look of its own.
- One typing sign: the three dots (`TypingDots`). While a run works, the live line is one quiet row: the face and
  the current activity (item 4127).
- Dot is one character. Where it stands as someone it is the mascot: its clips in the chat's head, the empty chat, the
  profile and the call, moving pictures of them in the Live Activity, else its round portrait (`DotFace`). The disc with two eyes is only its sign: the app icon, the
  mark of the chats list's head and the mark beside a tool's words (item 4108).
- An answer's words show once they are whole. With **Response streaming** on, they appear as they are written. While a
  task writes with streaming off, the live line says **Writing**; a whole message arrives as a bubble.
- Liquid Glass is for floating controls and the chat list's filters only (the owner's ask of 2026-12-24, item 4065),
  never for pages or cards, with a solid fill under Reduce Transparency (`Glass.swift`).

## Colour

- Take colours from `Tone` (`Tokens.swift`), not from system colours or literals.
- The surfaces are `ground`, `card`, `nested`, `sheet` and `glassFallback`; the inks are `text`, `secondary`,
  `tertiary` and `glyph`; the primary control is `action` with `onAction` (`Palette.swift`). No surface has a stroke.
  A chat draws on `chatGround`, `chatCard` and `ownerBubble`, and what waits on the owner on `attentionFill`.
- Three tones carry state: `warn` waits on the owner, `failure` failed, `live` is a helper at work and a message's
  read ticks. Add no other.
- Light and dark both, each with Increase Contrast, in every theme. Text keeps 4.5:1 and glyphs 3:1 on every surface
  (`ContrastAudit`, held by `DesignSystemTests`).

## Type, space and shape

- Text takes a role, not a size of its own: `textRole(_:)` or `dotRole(_:)` (`Typography.swift`).
- Spacing takes `Space` and corners take `Radius`, drawn continuous (`Tokens.swift`).
- What answers a tap is at least 44 pt (`Metric.hit`); only the rows of a chat's work log answer over their whole line on
  30 pt (`Metric.stepRow`, item 4036).
- Motion uses `MotionToken` and stops under Reduce Motion (`Motion.swift`). A message that arrives after the chat
  has opened rises into the stream on a soft spring; Reduce Motion shows it at once (item 4127).

## Symbols

- Draw a glyph with `Symbol(name:context:)`, whose context sets its size, with `AppGlyph` where a size is chosen, or
  with `Image(pen:)` at the font of the words beside it (`Symbols.swift`).
- One pen draws every icon, bold and round, a little larger than the words beside it: 24 points in a row or a bar, and
  1.2 times the words' size where it takes their font (the owner, 2026-12-28, items 4361 and 4364).
  Filled is for a thing that is on, never for a look. Draw no system symbol: every name is in `AppSymbol.table`
  (`SymbolMappingTests`), and a new one gets a drawing of the set (`ios/DotLook/scripts/icons.py`).

## Words and access

- Turkish and English both. Write every string as `String(localized:comment:)`, with its Turkish in the String Catalog;
  `ios/Next/scripts/check_strings.sh` fails a pull request that misses one.
- Text grows with every Dynamic Type size, the accessibility sizes too, without clipping.
- VoiceOver names every control. A glyph is hidden from it, and the row or button around it speaks.

## Checking a screen

- See it in the Simulator in light and dark, in both languages and at an accessibility text size
  ([run-dot-next](https://github.com/senoldogann/Dot/blob/main/.claude/skills/run-dot-next/SKILL.md)).
- A pull request that changes native files compiles the app and checks the strings. The app's unit and UI tests, the
  accessibility audit among them, do not hold its merge: the night runs them ([Development](development.md)).
