//! Turns the published weights into the folder the phone reads: the network in 8 bits without the half that listens to
//! new voices, the pieces of words, and what the network remembers of each voice.
//! usage: pack <published folder> <new folder>

use std::collections::HashMap;
use std::error::Error;
use std::io::BufWriter;
use std::path::{Path, PathBuf};

use dot_voice::pocket::{PIECES, RATE, VOICES, WEIGHTS, network};
use ptts::transformer::LayerAttentionState;
use ptts::tts_model::{MimiEnc, TTSModel};
use safetensors::tensor::{Dtype, TensorView};
use xn::quantized::{GgmlDType, QStorage, QTensor, gguf_file};
use xn::{CPU, CpuDevice, Tensor, TypedTensor, Unquantized};

type Result<T> = std::result::Result<T, Box<dyn Error>>;
type Exact = Unquantized<f32, CpuDevice>;

/// What the network learned to put before a voice, under the name the library looks for.
const SINK: &str = "flow_lm.condition_provider.conditioners.speaker_wavs.sink";

fn name_in_library(name: &str) -> Option<String> {
    let name = ptts::loader::remap_key(name)?;
    Some(if name == "flow_lm.bos_before_voice" { SINK.into() } else { name })
}

/// Only listening to a new voice needs these.
fn is_for_listening(name: &str) -> bool {
    name.starts_with("mimi.encoder") || name.starts_with("mimi.downsample")
}

/// The large matrices; the rest is read as it is.
fn is_large(name: &str) -> bool {
    name.starts_with("flow_lm.transformer.layers.") && ["linear1.weight", "linear2.weight", "self_attn.in_proj.weight", "self_attn.out_proj.weight"].iter().any(|end| name.ends_with(end))
}

fn write_weights(from: &Path, to: &Path) -> Result<()> {
    let tensors = xn::safetensors::load_from_file(from, &CPU)?;
    let mut smaller = Vec::new();
    for (name, tensor) in &tensors {
        let (Some(name), TypedTensor::F32(numbers)) = (name_in_library(name), tensor) else { continue };
        if is_for_listening(&name) {
            continue;
        }
        let tensor = if is_large(&name) {
            QTensor::quantize_f32(&numbers.to_vec()?, tensor.shape(), GgmlDType::Q8_0)?
        } else {
            QTensor::new(QStorage::Cpu(Box::new(numbers.to_vec()?)), tensor.shape().clone())?
        };
        smaller.push((name, tensor));
    }
    smaller.sort_by(|one, other| one.0.cmp(&other.0));
    let mut file = BufWriter::new(std::fs::File::create(to)?);
    gguf_file::write(&mut file, &[], &smaller.iter().map(|(name, tensor)| (name.as_str(), tensor)).collect::<Vec<_>>())?;
    Ok(())
}

/// The pieces in the order of their numbers, out of the protocol buffer SentencePiece writes: field 1, again and again,
/// with the text of the piece in its own field 1.
fn write_pieces(from: &Path, to: &Path) -> Result<()> {
    let known = sentencepiece::SentencePieceProcessor::open(from)?.len();
    let bytes = std::fs::read(from)?;
    let mut pieces = Vec::new();
    let mut left = bytes.as_slice();
    while !left.is_empty() {
        let (field, content) = next_field(&mut left)?;
        if field == 1 {
            let mut piece = content;
            let (1, text) = next_field(&mut piece)? else { return Err("a piece without a text".into()) };
            pieces.push(String::from_utf8(text.to_vec())?);
        }
    }
    if pieces.len() != known {
        return Err(format!("{} pieces instead of {known}", pieces.len()).into());
    }
    std::fs::write(to, serde_json::to_vec(&pieces)?)?;
    Ok(())
}

fn next_field<'a>(left: &mut &'a [u8]) -> Result<(u64, &'a [u8])> {
    let key = next_number(left)?;
    let length = match key & 7 {
        0 => {
            next_number(left)?;
            0
        }
        1 => 8,
        2 => usize::try_from(next_number(left)?)?,
        5 => 4,
        other => return Err(format!("a field of kind {other}").into()),
    };
    let (content, rest) = left.split_at_checked(length).ok_or("the file ends too early")?;
    *left = rest;
    Ok((key >> 3, content))
}

fn next_number(left: &mut &[u8]) -> Result<u64> {
    let mut number = 0;
    for shift in (0..64).step_by(7) {
        let (byte, rest) = left.split_first().ok_or("the file ends too early")?;
        *left = rest;
        number |= u64::from(byte & 127) << shift;
        if byte & 128 == 0 {
            return Ok(number);
        }
    }
    Err("a number that never ends".into())
}

/// A sample ends on 80 ms of silence: one that ends on speech is continued, a long silence delays the first word.
/// The numbers are the ones of `end_on_pause` in Kyutai's pocket-tts.
fn end_on_pause(sound: &[f32]) -> Vec<f32> {
    let loudness: Vec<f32> = sound.chunks_exact(RATE / 50).map(|part| (part.iter().map(|sample| sample * sample).sum::<f32>() / part.len() as f32).sqrt()).collect();
    let loudest = loudness.iter().copied().fold(0.0, f32::max);
    // 35 decibels below the loudest part
    let end = loudness.iter().rposition(|part| *part > loudest * 0.017_78).map_or(sound.len(), |last| (last + 1) * RATE / 50);
    let mut trimmed = sound[..end].to_vec();
    let fade = (RATE / 50).min(end);
    trimmed[end - fade..].iter_mut().enumerate().for_each(|(at, sample)| *sample *= 1.0 - at as f32 / (fade - 1) as f32);
    trimmed.extend(std::iter::repeat_n(0.0, RATE * 80 / 1000));
    trimmed
}

/// 16 bit samples of one channel, 24 000 a second, as the voices were published.
fn read_sound(path: &Path) -> Result<Vec<f32>> {
    let bytes = std::fs::read(path)?;
    let mut at = 12;
    while at + 8 <= bytes.len() {
        let size = u32::from_le_bytes(bytes[at + 4..at + 8].try_into()?) as usize;
        let content = &bytes[at + 8..(at + 8 + size).min(bytes.len())];
        if &bytes[at..at + 4] == b"fmt " && content[..16] != [1, 0, 1, 0, 0xc0, 0x5d, 0, 0, 0x80, 0xbb, 0, 0, 2, 0, 16, 0] {
            return Err(format!("{} is not 16 bit, one channel, 24 kHz", path.display()).into());
        }
        if &bytes[at..at + 4] == b"data" {
            return Ok(content.as_chunks::<2>().0.iter().map(|sample| f32::from(i16::from_le_bytes(*sample)) / 32768.0).collect());
        }
        at += 8 + size + size % 2;
    }
    Err(format!("{} has no sound in it", path.display()).into())
}

struct Deaf;

impl ptts::Tokenizer for Deaf {
    fn encode(&self, _: &str) -> xn::Result<Vec<u32>> {
        Err(xn::Error::msg("nothing is read while listening"))
    }

    fn decode(&self, _: &[u32]) -> xn::Result<String> {
        Err(xn::Error::msg("nothing is read while listening"))
    }
}

/// Lets the network hear every sample and saves what it remembers.
fn write_voices(weights: &Path, samples: &Path, to: &Path) -> Result<()> {
    let weights = xn::nn::VB::load_with_key_map(&[weights], CPU, name_in_library)?.root();
    let settings = network()?;
    let network = TTSModel::<Exact>::load(&weights, Box::new(Deaf), &settings, &HashMap::new())?;
    let ear = MimiEnc::<Exact>::load(&weights, &settings)?;
    std::fs::create_dir_all(to)?;
    let mut samples: Vec<PathBuf> = std::fs::read_dir(samples)?.filter_map(|file| Some(file.ok()?.path())).filter(|path| path.extension().is_some_and(|kind| kind == "wav")).collect();
    samples.sort();
    for sample in samples {
        let sound = end_on_pause(&read_sound(&sample)?);
        let length = sound.len();
        let heard = ear.encode_audio(&Tensor::from_vec(sound, (1, 1, length), &CPU)?)?;
        let mut state = network.init_flow_lm_state(1, network.voice_prompt_len(heard.dim(1usize)?))?;
        network.prompt_audio(&mut state, &heard)?;
        let mut layers = Vec::new();
        for layer in &state.flow_lm_state.transformer_state.layer_states {
            let LayerAttentionState::FlowLm(layer) = layer else { return Err("a layer that remembers nothing".into()) };
            let (_, _, heads, width) = layer.k_cache.dims4()?;
            let mut bytes = Vec::new();
            for cache in [&layer.k_cache, &layer.v_cache] {
                bytes.extend(cache.narrow(1, 0..layer.current_end)?.contiguous()?.to_vec()?.iter().flat_map(|number| number.to_le_bytes()));
            }
            layers.push((vec![2, 1, layer.current_end, heads, width], bytes));
        }
        let views = layers.iter().enumerate().map(|(at, (shape, bytes))| Ok((format!("layer.{at}"), TensorView::new(Dtype::F32, shape.clone(), bytes)?))).collect::<Result<Vec<_>>>()?;
        safetensors::serialize_to_file(views, None, &to.join(sample.with_extension("safetensors").file_name().ok_or("no name")?))?;
        println!("heard {}", sample.display());
    }
    Ok(())
}

fn main() -> Result<()> {
    let arguments: Vec<PathBuf> = std::env::args_os().skip(1).map(PathBuf::from).collect();
    let [published, new] = arguments.as_slice() else { return Err("usage: pack <published folder> <new folder>".into()) };
    std::fs::create_dir_all(new)?;
    write_pieces(&published.join("tokenizer.model"), &new.join(PIECES))?;
    write_weights(&published.join("model.safetensors"), &new.join(WEIGHTS))?;
    write_voices(&published.join("model.safetensors"), &published.join("voices"), &new.join(VOICES))
}
