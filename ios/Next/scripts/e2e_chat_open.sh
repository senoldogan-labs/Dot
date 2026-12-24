#!/bin/sh
# A chat opens at its newest message (the owner's report of 2026-12-07, item 2748): a throwaway daemon (e2e_daemon.py,
# its scripted model) in three mktemp folders holds three long chats of Dot's (e2e_chat_open_seed.py); then
# ChatOpenLiveUITests opens Dot's chat, switches between them with the Chats button, each left scrolled up, and opens a
# helper's chat from the Agents sheet, and each time checks that the newest row stands in sight over the composer with
# nothing scrolled. It also opens a run's link at the chat already open, after the app was ended and with another chat
# chosen (item 4038), the daemon adding to the chat meanwhile. Nothing touches the owner's Dot; no model is called.
# The test's shots land in <derived data>/chat-open.xcresult.
#
# Usage: ios/Next/scripts/e2e_chat_open.sh <simulator udid> <derived data folder>
set -eu
udid=${1:?usage: e2e_chat_open.sh <simulator udid> <derived data>}
derived=${2:?derived data folder}
here=$(cd "$(dirname "$0")" && pwd)
ios=$(dirname "$(dirname "$here")")
daemon=$(dirname "$ios")
port=$(python3 -c "import socket; s=socket.socket(); s.bind((\"127.0.0.1\", 0)); print(s.getsockname()[1])")
t=$(mktemp -d)
log="$t/daemon.log"
DOT_HOME="$t/home" DOT_LOG_DIR="$t/logs" DOT_CHROME_DIR="$t/chrome" \
    uv run --project "$daemon" python "$here/e2e_daemon.py" "$port" --approvals yolo >"$log" 2>&1 &
pid=$!
trap 'kill $pid 2>/dev/null || true' EXIT
tries=0
until grep -q READY "$log"; do
    tries=$((tries + 1))
    if [ "$tries" -gt 300 ]; then echo "the daemon never said READY:" >&2; cat "$log" >&2; exit 1; fi
    perl -e 'select(undef, undef, undef, 0.2)'
done
base="http://127.0.0.1:$port"
code=$(curl -fsS -X POST -H "Authorization: Bearer dotnext-e2e-token" "$base/api/phone/pairing" | python3 -c 'import json,sys; print(json.load(sys.stdin)["code"])')
key=$(curl -fsS -X POST -H "Content-Type: application/json" -d "{\"code\":\"$code\"}" "$base/api/phone/pair" | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')
uv run --project "$daemon" python "$here/e2e_chat_open_seed.py" "$base"
rm -rf "$derived/chat-open.xcresult"
# The app starts with nothing cached, so no chat of an earlier throwaway daemon at the same address is drawn.
xcrun simctl uninstall "$udid" dev.dotagent.phone.next || true
fail=0
if ! TEST_RUNNER_DOTNEXT_E2E_HOST="$base" TEST_RUNNER_DOTNEXT_E2E_KEY="$key" xcodebuild test -project "$ios/Dot.xcodeproj" -scheme DotNext \
    -destination "id=$udid" -configuration Debug CODE_SIGN_IDENTITY=- -derivedDataPath "$derived" \
    -only-testing:DotNextUITests/ChatOpenLiveUITests -resultBundlePath "$derived/chat-open.xcresult" >"$t/xcodebuild.log" 2>&1; then
    echo "FAIL  ChatOpenLiveUITests (xcodebuild test failed; its log: $t/xcodebuild.log)" >&2
    fail=1
fi
grep -E "error:|Executed|TEST (SUCCEEDED|FAILED)|skipped|chat-open" "$t/xcodebuild.log" | sort -u
exit $fail
