#!/bin/sh
# A disposable, booted Simulator only. Two controlled setups, one accepted and one refused; no live voice service.
# Usage: ios/Next/scripts/e2e_talk.sh <disposable simulator udid> [derived data]
set -eu
udid=${1:?pass a disposable simulator UDID}
here=$(cd "$(dirname "$0")" && pwd)
ios=$(dirname "$(dirname "$here")")
repo=$(dirname "$ios")
t=$(mktemp -d)
derived=${2:-"$t/build"}
port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
base="http://127.0.0.1:$port"
DOT_HOME="$t/home" DOT_LOG_DIR="$t/log" DOT_CHROME_DIR="$t/chrome" \
    uv run --offline --frozen --project "$repo" python "$here/e2e_daemon.py" "$port" --talk --hold-talk >"$t/daemon.log" 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
tries=0
until grep -q "^READY $port " "$t/daemon.log"; do
    tries=$((tries+1))
    if ! kill -0 "$pid" 2>/dev/null || [ "$tries" -ge 120 ]; then tail -30 "$t/daemon.log"; exit 1; fi
    sleep 1
done
main="Authorization: Bearer dotnext-e2e-token"
json="Content-Type: application/json"
code=$(curl -fsS -X POST -H "$main" "$base/api/phone/pairing" | python3 -c 'import json,sys; print(json.load(sys.stdin)["code"])')
key=$(curl -fsS -H "$json" -d "{\"code\":\"$code\"}" "$base/api/phone/pair" | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')
curl -fsS -H "$main" -H "$json" -d '{"goal":"Voice fixture","goal_mode":false}' "$base/api/runs" >/dev/null
(cd "$ios" && xcodegen generate)
build() {
    xcodebuild "$@" -project "$ios/Dot.xcodeproj" -scheme DotNext -destination "id=$udid" -configuration Debug \
        CODE_SIGN_IDENTITY=- -derivedDataPath "$derived" -only-testing:DotNextUITests/TalkConnectionUITests
}
build build-for-testing
xcrun simctl install "$udid" "$derived/Build/Products/Debug-iphonesimulator/DotNext.app"
xcrun simctl privacy "$udid" grant microphone dev.dotagent.phone.next
export TEST_RUNNER_DOTNEXT_HELD_TALK=1 TEST_RUNNER_DOTNEXT_E2E_HOST="$base" TEST_RUNNER_DOTNEXT_E2E_KEY="$key"
build test-without-building -parallel-testing-enabled NO -resultBundlePath "$t/talk.xcresult"
echo "Voice setup UI result: $t/talk.xcresult"
