#!/bin/zsh
# Archive Dot Next and upload it to TestFlight (app "Dot Next Agent", internal group "Owner", automatic distribution),
# so the owner's iPhone takes the build wherever it is. Run from the repository on the Mac whose Xcode is signed in to
# team 79DZ4AA4DW: `ios/Next/scripts/testflight.sh`. The build number is the time, so every upload is newer.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
BUILD="$(date +%Y%m%d%H%M)"
PLIST="$WORK/ExportOptions.plist"

cat > "$PLIST" <<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>method</key><string>app-store-connect</string>
  <key>destination</key><string>upload</string>
  <key>teamID</key><string>79DZ4AA4DW</string>
  <key>signingStyle</key><string>automatic</string>
  <key>manageAppVersionAndBuildNumber</key><false/>
  <key>testFlightInternalTestingOnly</key><false/>
</dict>
</plist>
XML

cd "$ROOT/ios"
xcodegen generate --quiet
# One Xcode build at a time on this Mac (the UI tests take the same lock).
lockf /tmp/dotnext-xcode.lock xcodebuild -project Dot.xcodeproj -scheme DotNext -configuration Release \
  -destination 'generic/platform=iOS' -archivePath "$WORK/DotNext.xcarchive" -derivedDataPath "$WORK/dd" \
  -allowProvisioningUpdates CURRENT_PROJECT_VERSION="$BUILD" APS_ENVIRONMENT=production archive
lockf /tmp/dotnext-xcode.lock xcodebuild -exportArchive -archivePath "$WORK/DotNext.xcarchive" \
  -exportOptionsPlist "$PLIST" -exportPath "$WORK/export" -allowProvisioningUpdates
echo "uploaded Dot Next build $BUILD; App Store Connect processes it, then TestFlight offers it to the Owner group"
