---
name: run-dot-next
description: Build Dot Next (the iPhone app) for the Simulator and open the screen a change touches, on fixture data or against a throwaway daemon, to see the change working before it lands. Use when asked to run, screenshot or verify a Dot Next screen.
---

# Run Dot Next and look at a screen

Dot Next can open any screen on fixture data, with no Mac and no pairing. This is how to look at the screen a
change touches, in the language and look the owner uses. Nothing here touches the owner's Dot.

## 1. Build

One xcodebuild at a time on this Mac, at background priority, in derived data of the worktree's own:

```sh
(cd ios && xcodegen generate -q)
lockf /tmp/dotnext-xcode.lock taskpolicy -b xcodebuild build-for-testing -project ios/Dot.xcodeproj -scheme DotNextCI \
  -destination 'generic/platform=iOS Simulator' -configuration Debug ARCHS=arm64 COMPILER_INDEX_STORE_ENABLE=NO \
  CODE_SIGN_IDENTITY=- -derivedDataPath "$DD" -quiet
```

The app is `$DD/Build/Products/Debug-iphonesimulator/DotNext.app`, bundle id `dev.dotagent.phone.next`. Only a Debug
build reads a scene; a Release build opens normally.

## 2. Open a scene

Use one simulator. When the host offers device tools, drive it with them (`device_open`, then its
`agent-device` command), not `simctl`, so the owner can watch:

```sh
agent-device install dev.dotagent.phone.next "$DD/Build/Products/Debug-iphonesimulator/DotNext.app"
agent-device open dev.dotagent.phone.next --relaunch "--launch-args=-DotNextScene" "--launch-args=settings-home"
agent-device settings appearance dark   # or light; the owner reads Turkish, so check tr first
```

Pass each launch argument in the `--launch-args=<word>` form. Then `device_screenshot` to look, and `agent-device
snapshot -i` to read the accessibility tree (labels, identifiers, the Turkish words).

A scene name is one of:

- a gallery page: `GalleryPage` in `ios/Next/App/Gallery.swift`;
- a chat fixture (`n2-…`): `ChatFixture` in `ios/Next/App/Fixtures.swift`;
- a settings fixture (`settings-home`, `settings-access`, `settings-mac`, …): `SettingsFixture` in
  `ios/Next/Settings/SettingsFixture.swift`;
- `chat`, `chat-agents`, `chat-background`: the gallery's sample chat.

`LaunchScene.named` in `DotNextApp.swift` is the full list. A name it does not know opens the app normally, which
for an unpaired simulator is the pairing screen: if that is what you see, the name is wrong. `settings` and
`live-chat` are live scenes that need a paired daemon; use `settings-home` for Settings on fixtures.

## 3. Live flows

When the screen needs a real daemon (sending, streaming, approvals, settings that write), use the end-to-end scripts
in `ios/Next/scripts/` (`e2e_chats.sh`, `e2e_settings.sh`, `e2e_streaming.sh`, …). Each starts `e2e_daemon.py`, a
throwaway daemon with a scripted model, in three `mktemp` folders (`DOT_HOME`, `DOT_LOG_DIR`, `DOT_CHROME_DIR`), so
no model is called and nothing leaves this Mac. Their UI tests run in CI; run one locally only when the change needs
it, one at a time.

`ios/Next/scripts/shots.sh` takes every scene in light and dark, at two text sizes, for the design audits.

## What to report

Name the scene, the language and look you opened, and what you saw on the screen the change touches. A screenshot of
fixture data may go in a PR; a screenshot of the owner's own app never leaves the Mac.
