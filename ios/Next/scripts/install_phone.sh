#!/bin/zsh
# Build Dot Next in Release and install it on the owner's iPhone with devicectl (over the cable or the same Wi-Fi),
# signed for development with team 79DZ4AA4DW. Run from the repository on the Mac: `ios/Next/scripts/install_phone.sh`.
# With more than one paired iPhone in reach it refuses and names them; pass one's identifier to choose it:
# `ios/Next/scripts/install_phone.sh <device-id>`.
# Away from the Mac, scripts/testflight.sh ships it through TestFlight. Installing over a build signed the same way keeps the app's saved Mac
# address and key; installing over a differently signed build drops them, and the phone must be paired again from
# Dot Pair on the Mac.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
# The phone is picked from devicectl's JSON listing, by what each device is (a paired physical iPhone in reach),
# never from its human table: the first available row there could be an iPad, and a full identifier could be
# missed by a pattern (item 3078). The choice and its refusals are pick_phone's, tested with fixture listings.
xcrun devicectl list devices --json-output "$WORK/devices.json" > /dev/null
DEVICE="$(uv run --project "$ROOT" --locked python -m dotagent.phone.devicectl "$WORK/devices.json" ${1:+"$1"})"

cd "$ROOT/ios"
xcodegen generate --quiet
# One Xcode build at a time on this Mac (the UI tests take the same lock).
lockf /tmp/dotnext-xcode.lock xcodebuild -project Dot.xcodeproj -scheme DotNext -configuration Release \
  -destination 'generic/platform=iOS' -derivedDataPath "$WORK/dd" -allowProvisioningUpdates \
  CURRENT_PROJECT_VERSION="$(date +%Y%m%d%H%M)" APS_ENVIRONMENT=development build
xcrun devicectl device install app --device "$DEVICE" "$WORK/dd/Build/Products/Release-iphoneos/DotNext.app"
echo "installed Dot Next on $DEVICE"
