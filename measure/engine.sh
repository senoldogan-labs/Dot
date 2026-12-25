#!/bin/bash
# Builds the engine's package and its tests from nothing, once for each way named, and says how long each took. Ends red
# when a build or the tests of one failed.
set -uo pipefail
cd ios/DotEngine || exit 1
swift package describe > /dev/null
bad=0
for way in "$@"; do
  case "$way" in
    plain) flags=() ;;
    index) flags=(--disable-index-store) ;;
    whole) flags=(--disable-index-store -Xswiftc -whole-module-optimization) ;;
    threads) flags=(--disable-index-store -Xswiftc -whole-module-optimization -Xswiftc -num-threads -Xswiftc 4) ;;
    bare) flags=(--disable-index-store -Xswiftc -gnone) ;;
    *) echo "no way is named $way"; exit 2 ;;
  esac
  scratch="$RUNNER_TEMP/engine-$way-$RANDOM"
  began=$(date +%s)
  swift build --build-tests --scratch-path "$scratch" ${flags[@]+"${flags[@]}"} > "$RUNNER_TEMP/$way.log" 2>&1
  code=$?
  took=$(($(date +%s) - began))
  echo "engine $way: $took s, exit $code" | tee -a "$GITHUB_STEP_SUMMARY"
  if ((code != 0)); then
    bad=1
    tail -20 "$RUNNER_TEMP/$way.log"
  elif [[ "$way" == whole ]]; then
    swift test --skip-build --scratch-path "$scratch" ${flags[@]+"${flags[@]}"} > "$RUNNER_TEMP/tests.log" 2>&1 || bad=1
    grep -E "Executed [0-9]{3,}|Test run with|error:" "$RUNNER_TEMP/tests.log" | tail -3
  fi
  rm -rf "$scratch"
done
exit "$bad"
