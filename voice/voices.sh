#!/bin/zsh
# Makes the files of Dot's Turkish voices from the published weights and prints them as ios/Next/Data/OwnVoiceFiles.swift
# lists them: the files of the release `turkish-voices-1`. Each published file is fetched once, at a fixed revision, and checked.
# Usage: voice/voices.sh <folder>
set -euo pipefail
here=${0:A:h} out=${1:A}
export PATH=~/.cargo/bin:$PATH CARGO_TARGET_DIR=~/Library/Caches/dot-voice/target
published=~/Library/Caches/dot-voice/published
pocket=https://huggingface.co/wite-tech/pocket-tts-turkish/resolve/fcbd37c74dc127be846face0ff36062e9a939f7b
ema=https://huggingface.co/canberkkkkkk/ema-lightning/resolve/1ff3873991abec587ec6fc68e95df4e72b9d297a
mkdir -p $published/pocket/voices $published/ema
fetch() { [ -s $2 ] || curl -fL --progress-bar -o $2 $1 }
for file in model.safetensors tokenizer.model voices/{female_1,female_2,female_3,male_2,male_3}.wav; do
  fetch $pocket/$file $published/pocket/$file
done
for file in ema.pt decoder.pt; do fetch $ema/$file $published/ema/$file; done
shasum -a 256 -c --quiet <<SUMS
c43b72ed336b64c66adceba8fbbb059e869f753b60de086e3f32bf1b118d5a77  $published/pocket/model.safetensors
95aec03dafbe0e1d69bca774ab597c779464729a14bc99bfcb52480090c7dfe6  $published/ema/ema.pt
9595819b173f411340f63d11332695121a97f8bf1f6d8b6fef0b21cf99c7ad67  $published/ema/decoder.pt
SUMS
(cd $here && cargo +stable build --release --locked --features pack --bin pack)
rm -rf $out && $CARGO_TARGET_DIR/release/pack $published/pocket $out
# The published weights of Ema are pickles, which unpack-ema.py reads as numbers and nothing else.
python3 -I $here/unpack-ema.py $published/ema $out/ema.safetensors
cd $out && for file in $(find . -type f | sed 's|^\./||' | sort); do
  echo "$file $(stat -f %z $file) $(shasum -a 256 $file | cut -d' ' -f1)"
done
