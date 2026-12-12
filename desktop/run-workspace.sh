#!/bin/bash
# Keep the development bundle separate from the installed desktop and the service app.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.cargo/bin:$PATH"
mode=${1:-run}
case "$mode" in
  run|--verify|--debug|--logs|--telemetry) ;;
  *) echo "usage: $0 [--verify|--debug|--logs|--telemetry]" >&2; exit 2 ;;
esac
app="$PWD/src-tauri/target/debug/bundle/macos/Dot.app"
running() {
  pgrep -f "^$app/Contents/MacOS/"
}
if pid=$(running); then
  kill "$pid"
fi
if [[ ! -x node_modules/.bin/tauri ]]; then npm ci --ignore-scripts --no-audit --no-fund; fi
node_modules/.bin/tauri build --debug --ci --bundles app --no-sign --config '{"identifier":"dev.dot.desktop.local"}'
exe=$(plutil -extract CFBundleExecutable raw "$app/Contents/Info.plist")
test -s "$app/Contents/Frameworks/libDotWorkspace.dylib"
if [[ "$mode" = --debug ]]; then exec lldb -- "$app/Contents/MacOS/$exe"; fi
/usr/bin/open -n "$app"
case "$mode" in
  --verify) sleep 2; running ;;
  --logs) /usr/bin/log stream --info --style compact --predicate "process == '$exe'" ;;
  --telemetry) /usr/bin/log stream --info --style compact --predicate 'subsystem BEGINSWITH "dev.dot"' ;;
esac
