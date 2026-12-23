# Dot for iPhone and iPad

Dot Next (`DotNext` in Xcode) is Dot's native SwiftUI app for iOS and iPadOS 26 or later. See
[phone setup](../docs/phone.md) for pairing, notifications and what the app does, and the
[Dot Next developer guide](Next/README.md) for the source layout, tests and CI.

**Experimental (Deneysel).** Dot Next is being rewritten and has not yet passed its parity list on the owner's iPhone
([Maturity](../docs/maturity.md)).

## Install from Xcode

1. Install XcodeGen with `brew install xcodegen`. In this folder, run `xcodegen generate` and open
   `Dot.xcodeproj`.
2. Select the `DotNext` scheme and your iPhone or iPad. Sign in to the team's Apple account in
   Xcode › Settings › Accounts. See [APNs and signing](../docs/phone.md#dotnext-push-and-live-activities)
   for the app and widget identifiers and profiles.
3. Trust the Mac from the connected device and enable Developer Mode in Settings › Privacy & Security.
   Choose Run in Xcode.
4. Turn on Tailscale on the device. On the Mac, open Dot's Settings › Devices and scan the pairing QR code
   from Dot Next, or type the Mac's tailnet address and pairing code in the app.
