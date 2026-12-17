#!/bin/bash
# Builds Dot Pair (item 3137) and puts it in /Applications, in place of an older copy, then opens it.
# Usage: pair/install.sh
set -euo pipefail
cd "$(dirname "$0")"
./build.sh
target="/Applications/Dot Pair.app"
staged="/Applications/.Dot Pair.app.new"
rm -rf "$staged"
ditto ".build/app/Dot Pair.app" "$staged"
codesign --verify --strict "$staged"
# Swap by rename: copying over the old bundle would leave its stale files inside the signed one.
if [ -e "$target" ]; then
  osascript -e 'tell application id "dev.dotagent.pair" to quit' > /dev/null 2>&1 || true
  rm -rf "$target"
fi
mv "$staged" "$target"
open "$target"
echo "installed $target"
