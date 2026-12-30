#!/bin/zsh
# Usage: voice/listen.sh <output folder> [local checkout of the pinned source]
set -euo pipefail
here=${0:A:h} out=${1:A} revision=c2e03f26442ab2e4b9e14c3919a85eede2f86d84
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p $out $work/package
if (( $# == 2 )); then
    git -C ${2:A} archive $revision src include Cargo.toml models/tr-az.tzf.gz models/silero_vad.onnx.gz LICENSE | tar -x -C $work
else
    git -C $work init -q
    git -C $work remote add origin https://github.com/dkaraush/tinyasr.git
    git -C $work fetch --depth 1 --filter=blob:none origin $revision
    git -C $work checkout FETCH_HEAD -- src include Cargo.toml models/tr-az.tzf.gz models/silero_vad.onnx.gz LICENSE
fi
cd $work
export PATH=~/.cargo/bin:$PATH MACOSX_DEPLOYMENT_TARGET=15.0
for cpu in arm64 x86_64; do
    target=${cpu/arm64/aarch64}-apple-darwin
    cargo +stable build -j 1 --release --features c-api --target $target
    clang -Os -arch $cpu -Iinclude $here/listen.c target/$target/release/libtinyasr.a -o $cpu
done
lipo -create arm64 x86_64 -output package/listen
gzip -dc models/tr-az.tzf.gz > package/tr-az.tzf
gzip -dc models/silero_vad.onnx.gz > package/vad.onnx
cp LICENSE $here/NOTICE.md package/
cd package
zip -X -q $work/listen.zip *
mv $work/listen.zip $out/
shasum -a 256 * $out/listen.zip
