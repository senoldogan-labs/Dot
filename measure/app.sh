#!/bin/bash
# Builds the iPhone app and its tests from nothing, once for each way named, and says how long each took and when each
# target's files were done. Ends red when a build failed.
set -uo pipefail
(cd ios && xcodegen generate > /dev/null) || exit 1
common=(ARCHS=arm64 COMPILER_INDEX_STORE_ENABLE=NO CODE_SIGN_IDENTITY=- -showBuildTimingSummary)
bad=0
for way in "$@"; do
  case "$way" in
    plain) flags=() ;;
    whole) flags=(SWIFT_COMPILATION_MODE=wholemodule SWIFT_OPTIMIZATION_LEVEL=-Onone) ;;
    bare) flags=(GCC_GENERATE_DEBUGGING_SYMBOLS=NO DEBUG_INFORMATION_FORMAT=dwarf) ;;
    small) flags=("OTHER_SWIFT_FLAGS=\$(inherited) -driver-batch-size-limit 8") ;;
    nodylib) flags=(ENABLE_DEBUG_DYLIB=NO ENABLE_PREVIEWS=NO) ;;
    *) echo "no way is named $way"; exit 2 ;;
  esac
  out="$RUNNER_TEMP/dd-$way"
  iostat -w 10 -c 200 > "$RUNNER_TEMP/$way.cpu" &
  meter=$!
  began=$(date +%s)
  xcodebuild build-for-testing -project ios/Dot.xcodeproj -scheme DotNextCI \
    -destination 'generic/platform=iOS Simulator' -configuration Debug "${common[@]}" ${flags[@]+"${flags[@]}"} \
    -derivedDataPath "$out" 2>&1 | python3 -u measure/stamp.py > "$RUNNER_TEMP/$way.log"
  code=${PIPESTATUS[0]}
  took=$(($(date +%s) - began))
  kill "$meter"
  echo "app $way: $took s, exit $code" | tee -a "$GITHUB_STEP_SUMMARY"
  python3 measure/targets.py "$RUNNER_TEMP/$way.log" "$RUNNER_TEMP/$way.cpu"
  if ((code != 0)); then
    bad=1
    grep -E "error:" "$RUNNER_TEMP/$way.log" | sort -u | head -20
  fi
  rm -rf "$out"
done
exit "$bad"
