#!/bin/bash
# Exercise the real transport without accessing the installed service or a model provider.
set -euo pipefail
cd "$(dirname "$0")/.."
temp=$(mktemp -d)
export DOT_HOME="$temp/home" DOT_LOG_DIR="$temp/logs" DOT_CHROME_DIR="$temp/chrome" DOT_TAILSCALE="$temp/no-tailnet"
port=$(uv run python -c 'import socket
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    print(sock.getsockname()[1])')
export DOT_WORKSPACE_FIXTURE="http://127.0.0.1:$port"
uv run python ios/Next/scripts/e2e_daemon.py "$port" --seed --seed-activity --seed-work > "$temp/service.log" 2>&1 &
service=$!
cleanup() {
  if kill -0 "$service" 2>/dev/null; then kill "$service"; fi
  wait "$service" || test "$?" -eq 143
  rm -rf "$temp"
}
trap cleanup EXIT
# A cold runner takes about 50 seconds to start the daemon (uv sync, the seed): wait up to three minutes.
for ((i = 0; i < 900; i++)); do
  if grep -q '^READY ' "$temp/service.log"; then
    (umask 077; awk '/^READY / {print $3; exit}' "$temp/service.log" > "$DOT_HOME/api-token")
    swift test --package-path desktop
    exit 0
  fi
  kill -0 "$service" 2>/dev/null || break
  sleep 0.2
done
grep -v '^READY ' "$temp/service.log" >&2
exit 1
