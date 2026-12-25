#!/bin/bash
# Builds the iPhone app and its tests from nothing on a Mac that has just started, and says who else used its processors
# meanwhile. Usage: watch.sh <as it comes | quiet | after a wait>
set -uo pipefail
# The processors' seconds of every program that runs, by its name: "<seconds> <name>".
busiest() {
  ps -Axo time=,comm= | awk '{
    n = split($1, t, ":"); s = 0; for (i = 1; i <= n; i++) s = s * 60 + t[i]
    $1 = ""; sub(/^ +/, ""); k = split($0, path, "/"); by[path[k]] += s
  } END { for (name in by) printf "%.1f %s\n", by[name], name }' | sort -k2
}
# What the programs of the second list used since the first was made, the busiest first.
since() {
  awk 'NR == FNR { s = $1; $1 = ""; had[$0] = s; next }
       { s = $1; $1 = ""; if (s - had[$0] >= 1) printf "%8.1f%s\n", s - had[$0], $0 }' "$1" "$2" | sort -rn
}
told=""
quiet() {
  # What a Mac that lives for one job needs of none: the index of its files, and the look for updates.
  sudo mdutil -a -i off || told="$told; the index was not switched off"
  sudo launchctl bootout system/com.apple.metadata.mds || told="$told; mds was not ended"
  sudo softwareupdate --schedule off || told="$told; the look for updates was not switched off"
}
(cd ios && xcodegen generate > /dev/null) || exit 1
case "$1" in
  "as it comes") ;;
  "quiet") quiet ;;
  "after a wait") sleep 420 ;;
  *) echo "no way is named $1"; exit 2 ;;
esac
uptime
busiest > "$RUNNER_TEMP/before.txt"
echo "The programs' processor seconds before the build:"
sort -rn "$RUNNER_TEMP/before.txt" | head -14
began=$(date +%s)
xcodebuild build-for-testing -project ios/Dot.xcodeproj -scheme DotNextCI \
  -destination 'generic/platform=iOS Simulator' -configuration Debug \
  ARCHS=arm64 COMPILER_INDEX_STORE_ENABLE=NO CODE_SIGN_IDENTITY=- -showBuildTimingSummary \
  -derivedDataPath "$RUNNER_TEMP/dd" > "$RUNNER_TEMP/build.log" 2>&1 &
build=$!
# Every twenty seconds, who is at work: a program that ends before the build does shows here alone.
while kill -0 "$build" 2> /dev/null; do
  echo "at $(($(date +%s) - began)) s, load $(sysctl -n vm.loadavg):" \
    "$(ps -Aro pcpu=,comm= | head -9 |
      awk '{ p = $1; $1 = ""; k = split($0, path, "/"); sub(/^ +/, "", path[k]); printf "%s %s; ", p, path[k] }')"
  sleep 20
done
wait "$build"
code=$?
echo "app, $1$told: $(($(date +%s) - began)) s, exit $code" | tee -a "$GITHUB_STEP_SUMMARY"
busiest > "$RUNNER_TEMP/after.txt"
echo "The programs' processor seconds during the build, of those that still run:"
since "$RUNNER_TEMP/before.txt" "$RUNNER_TEMP/after.txt" | head -25
sed -n '/Build Timing Summary/,$p' "$RUNNER_TEMP/build.log" | grep -E "seconds" | head -4
if ((code != 0)); then
  grep -E "error:" "$RUNNER_TEMP/build.log" | sort -u | head -20
fi
exit "$code"
