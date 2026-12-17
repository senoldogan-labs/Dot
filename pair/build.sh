#!/bin/bash
# Makes "Dot Pair.app" (item 3137) in pair/.build/app from the release build of the DotPair executable, with the phone
# app's icon, signed with the identity named by DOT_PAIR_SIGN (a Developer ID name or hash), else ad hoc for this Mac.
# Usage: pair/build.sh
set -euo pipefail
cd "$(dirname "$0")"

swift build -c release --product DotPair
binary="$(swift build -c release --show-bin-path)/DotPair"

app=".build/app/Dot Pair.app"
rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp "$binary" "$app/Contents/MacOS/DotPair"

# The icon: the phone app's 1024-point icon at every size macOS asks of an .icns.
iconset=".build/app/AppIcon.iconset"
rm -rf "$iconset"
mkdir -p "$iconset"
source_icon="../ios/Next/Resources/Assets.xcassets/AppIcon.appiconset/icon-1024.png"
for size in 16 32 128 256 512; do
  sips -z "$size" "$size" "$source_icon" --out "$iconset/icon_${size}x${size}.png" > /dev/null
  double=$((size * 2))
  sips -z "$double" "$double" "$source_icon" --out "$iconset/icon_${size}x${size}@2x.png" > /dev/null
done
iconutil -c icns "$iconset" -o "$app/Contents/Resources/AppIcon.icns"

version="$(date +%Y%m%d%H%M)"
cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleIdentifier</key><string>dev.dotagent.pair</string>
  <key>CFBundleName</key><string>Dot Pair</string>
  <key>CFBundleDisplayName</key><string>Dot Pair</string>
  <key>CFBundleExecutable</key><string>DotPair</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1.0</string>
  <key>CFBundleVersion</key><string>${version}</string>
  <key>CFBundleDevelopmentRegion</key><string>en</string>
  <key>CFBundleLocalizations</key><array><string>en</string><string>tr</string></array>
  <key>LSMinimumSystemVersion</key><string>26.0</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.utilities</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST

codesign --force --options runtime --timestamp=none --sign "${DOT_PAIR_SIGN:--}" "$app"
codesign --verify --strict "$app"
echo "built $app"
