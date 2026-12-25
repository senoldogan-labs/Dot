#!/bin/bash
# What the first build on a Mac leaves behind that makes the next one on it two to three times as fast. Usage:
# first.sh <leaves | read>
#   leaves: a first build, a second, one after the memory of read files is dropped, one after the shared caches are
#           removed (the files stay read); each from nothing in a folder of its own.
#   read:   the files a build reads of Xcode are read once, side by side, before the first build.
set -uo pipefail
(cd ios && xcodegen generate > /dev/null) || exit 1
bad=0
build() {
  local out="$RUNNER_TEMP/dd-$RANDOM" began code
  began=$(date +%s)
  xcodebuild build-for-testing -project ios/Dot.xcodeproj -scheme DotNextCI \
    -destination 'generic/platform=iOS Simulator' -configuration Debug \
    ARCHS=arm64 COMPILER_INDEX_STORE_ENABLE=NO CODE_SIGN_IDENTITY=- \
    -derivedDataPath "$out" > "$RUNNER_TEMP/build.log" 2>&1
  code=$?
  echo "app, $1: $(($(date +%s) - began)) s, exit $code" | tee -a "$GITHUB_STEP_SUMMARY"
  if ((code != 0)); then
    bad=1
    grep -E "error:" "$RUNNER_TEMP/build.log" | sort -u | head -20
  fi
  rm -rf "$out"
}
cache=$(getconf DARWIN_USER_CACHE_DIR)
temp=$(getconf DARWIN_USER_TEMP_DIR)
case "$1" in
  leaves)
    build "first"
    echo "What it left outside its own folder, by size:"
    for place in "$HOME/Library/Developer" "$HOME/Library/Caches" "$HOME/.cache" "$cache" "$temp"; do
      if [[ -d "$place" ]]; then
        du -d 2 -k "$place" | sort -rn | head -6
      fi
    done
    vm_stat | grep -E "File-backed|Pages free"
    build "second"
    sudo purge || bad=1
    build "after the memory of read files is dropped"
    rm -rf "$HOME/Library/Developer/Xcode/DerivedData" "$HOME/.cache/clang" "$cache/clang" "$cache/org.llvm.clang"* \
      "$temp/com.apple.dt"* "$cache/com.apple.dt"* "$HOME/Library/Caches/com.apple.dt"* \
      "$HOME/Library/Caches/org.swift"* || bad=1
    build "after the shared caches are removed"
    ;;
  read)
    tools="/Applications/Xcode_$XCODE.app/Contents/Developer"
    began=$(date +%s)
    {
      find "$tools/Toolchains/XcodeDefault.xctoolchain/usr/bin" "$tools/usr/bin" -type f || bad=1
      find "$tools/Toolchains/XcodeDefault.xctoolchain/usr/lib" -type f \
        \( -name '*.dylib' -o -path '*/swift/host/*' -o -path '*/swift/iphonesimulator/*' \) || bad=1
      find "$tools/Platforms/iPhoneSimulator.platform/Developer/SDKs" -type f \
        \( -name '*.swiftmodule' -o -name '*.swiftinterface' -o -name '*.h' -o -name '*.modulemap' -o -name '*.tbd' \) ||
        bad=1
      find "/Applications/Xcode_$XCODE.app/Contents/SharedFrameworks" -type f -size +200k || bad=1
    } > "$RUNNER_TEMP/files.txt"
    tr '\n' '\0' < "$RUNNER_TEMP/files.txt" | xargs -0 -P 8 -n 200 cat > /dev/null || bad=1
    echo "read $(wc -l < "$RUNNER_TEMP/files.txt") files in $(($(date +%s) - began)) s" | tee -a "$GITHUB_STEP_SUMMARY"
    build "first, after its files were read"
    build "second"
    ;;
  *) echo "nothing is named $1"; exit 2 ;;
esac
exit "$bad"
