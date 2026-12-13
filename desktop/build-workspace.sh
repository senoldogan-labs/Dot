#!/bin/bash
# The release bundle is universal. A development shell only needs its own architecture.
# Swift Build, named rather than left to the Xcode's default: it compiles DotLook's icon catalog, which the older
# native build system only copies, leaving the icons unloadable.
set -euo pipefail
cd "$(dirname "$0")"
case "$1" in
  debug)
    swift build --build-system swiftbuild --product DotWorkspace
    binary=$(swift build --build-system swiftbuild --show-bin-path)
    ;;
  release)
    swift build --build-system swiftbuild -c release --arch arm64 --arch x86_64 --product DotWorkspace
    binary=$(swift build --build-system swiftbuild -c release --arch arm64 --arch x86_64 --show-bin-path)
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
# DotLook's resources (the mascot's clips, the icons, their licence) ship in the app's Resources, where its own lookup
# finds them (ios/DotLook, LookResources). The bundle holds no code, so the copy drops SwiftPM's ad hoc signature and
# the app's signature seals it as resources.
rm -rf .build/bundle/DotLook_DotLook.bundle
cp -R "$binary/DotLook_DotLook.bundle" .build/bundle/
rm -rf .build/bundle/DotLook_DotLook.bundle/Contents/_CodeSignature
