#!/bin/zsh
# Builds the voice for the iPhone, its simulator and the Mac into one DotVoice.xcframework and its zip, and prints the
# checksum ios/DotVoice/Package.swift names. Needs rustup (`rustup target add` runs by itself). Usage: voice/build.sh <folder>
set -euo pipefail
here=${0:A:h} out=${1:A}
export PATH=~/.cargo/bin:$PATH CARGO_TARGET_DIR=~/Library/Caches/dot-voice/target
export IPHONEOS_DEPLOYMENT_TARGET=26.0 MACOSX_DEPLOYMENT_TARGET=15.0
targets=(aarch64-apple-ios aarch64-apple-ios-sim x86_64-apple-ios aarch64-apple-darwin x86_64-apple-darwin)
rustup target add --toolchain stable $targets >/dev/null 2>&1
mkdir -p $out && rm -rf $out/DotVoice.xcframework $out/sim $out/mac && mkdir -p $out/sim $out/mac
cd $here
for target in $targets; do cargo +stable build --release --lib --locked --target $target; done
built() { echo $CARGO_TARGET_DIR/$1/release/libdot_voice.a }
lipo -create $(built aarch64-apple-ios-sim) $(built x86_64-apple-ios) -output $out/sim/libdot_voice.a
lipo -create $(built aarch64-apple-darwin) $(built x86_64-apple-darwin) -output $out/mac/libdot_voice.a
mkdir -p $out/ios && cp $(built aarch64-apple-ios) $out/ios/libdot_voice.a
# What the linker does not need: names for a debugger, which make the library six times as large.
for library in $out/{ios,sim,mac}/libdot_voice.a; do strip -S -x $library 2>/dev/null; done
xcodebuild -create-xcframework $(for part in ios sim mac; do echo -library $out/$part/libdot_voice.a -headers $here/include; done) \
  -output $out/DotVoice.xcframework >/dev/null
rm -rf $out/{ios,sim,mac} $out/DotVoice.xcframework.zip
(cd $out && ditto -c -k --keepParent DotVoice.xcframework DotVoice.xcframework.zip)
swift package compute-checksum $out/DotVoice.xcframework.zip
