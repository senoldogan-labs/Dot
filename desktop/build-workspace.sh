#!/bin/bash
# The release bundle is universal. A development shell only needs its own architecture.
set -euo pipefail
cd "$(dirname "$0")"
case "$1" in
  debug)
    swift build --product DotWorkspace
    binary=$(swift build --show-bin-path)
    ;;
  release)
    swift build -c release --arch arm64 --arch x86_64 --product DotWorkspace
    binary=$(swift build -c release --arch arm64 --arch x86_64 --show-bin-path)
    archs=" $(lipo -archs "$binary/libDotWorkspace.dylib") "
    if [[ "$archs" != *" arm64 "* || "$archs" != *" x86_64 "* ]]; then
      echo "libDotWorkspace.dylib is not universal: it has$archs" >&2
      exit 1
    fi
    ;;
  *) echo "usage: $0 debug|release" >&2; exit 2 ;;
esac
mkdir -p .build/bundle
cp "$binary/libDotWorkspace.dylib" .build/bundle/
