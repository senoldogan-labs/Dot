#!/bin/sh
# How often a chat opens at its end (item 4129): opens a scene again and again and says where each open came to rest, by
# the debug build's `-DotNextEndProbe` (`EndProbe`, App/FrameMeter.swift). .github/workflows/screens.yml runs it on
# GitHub's Mac.
#
# Usage: ios/Next/scripts/opens.sh <udid> <scene> <times>
#   The simulator must be booted and hold the app.
set -eu
udid=${1:?usage: opens.sh <udid> <scene> <times>}
scene=${2:?scene}
times=${3:?times}
bundle=dev.dotagent.phone.next
file="$(xcrun simctl get_app_container "$udid" "$bundle" data)/Library/Caches/dotnext-end.txt"
rm -f "$file"
run=1
while [ "$run" -le "$times" ]; do
    xcrun simctl terminate "$udid" "$bundle" >/dev/null 2>&1 || true
    xcrun simctl launch "$udid" "$bundle" -DotNextScene "$scene" -DotNextEndProbe "open$run" -AppleLanguages "(tr)" -AppleLocale tr >/dev/null
    # The probe writes for eight seconds.
    sleep 11
    run=$((run + 1))
done
xcrun simctl terminate "$udid" "$bundle" >/dev/null 2>&1 || true
grep " end " "$file"
grep " end " "$file" | awk -v times="$times" '
    { for (i = 1; i <= NF; i++) if ($i ~ /^away=/) { away = substr($i, 6) + 0; if (away < 0) away = -away; if (away > 40) short++ } }
    END { printf "%d of %d opens of the chat stood more than 40 pt from its end (%d were read)\n", short, times, NR }'
