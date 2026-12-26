//! Pocket TTS: one sentence in, sound out, 80 ms at a time.

use std::collections::HashMap;
use std::f32::consts::PI;
use std::path::Path;
use std::sync::Arc;

use ptts::flow_lm::{FlowLMState, NormalRng, StepInput};
use ptts::transformer::{LayerAttentionState, StreamingMHAState, StreamingTransformerState};
use ptts::tts_model::{TTSConfig, TTSModel, TTSState};
use safetensors::SafeTensors;
use xn::quantized::Q80F32;
use xn::{CPU, CpuDevice, Tensor};

use crate::pieces::Pieces;
use crate::speaker::{VoiceError, has_voice};

/// Samples in a second, as the network makes them.
pub const RATE: usize = 24_000;
/// The files the folder of a voice holds.
pub const WEIGHTS: &str = "model.gguf";
pub const PIECES: &str = "pieces.json";
pub const VOICES: &str = "voices";

const FRAMES_A_SECOND: f32 = 12.5;
/// How freely it speaks; the value the weights were published with.
const TEMPERATURE: f32 = 0.3;
/// The same words always sound the same. Of six seeds none was understood better than this one.
const SEED: u64 = 42;
/// The network sometimes wants to stop before it has begun.
const FEWEST_FRAMES: usize = 6;

/// What the network remembers after it has heard a voice; every sentence begins there.
type Memory = StreamingTransformerState<f32, CpuDevice>;

pub struct Pocket {
    network: TTSModel<Q80F32>,
    pieces: Arc<Pieces>,
    voice: Memory,
}

struct Shared(Arc<Pieces>);

impl ptts::Tokenizer for Shared {
    fn encode(&self, text: &str) -> xn::Result<Vec<u32>> {
        Ok(self.0.cut(text))
    }

    fn decode(&self, _: &[u32]) -> xn::Result<String> {
        Err(xn::Error::msg("pieces are never read back"))
    }
}

pub fn network() -> Result<TTSConfig, VoiceError> {
    serde_json::from_str(include_str!("../model.json")).map_err(|error| VoiceError::Damaged { path: "model.json".into(), reason: error.to_string() })
}

fn read(path: &Path) -> Result<Vec<u8>, VoiceError> {
    std::fs::read(path).map_err(|source| VoiceError::File { path: path.into(), source })
}

impl Pocket {
    /// Reads the network and one of the voices out of the folder `pack` made.
    pub fn open(folder: &Path, voice: &str) -> Result<Self, VoiceError> {
        let path = folder.join(PIECES);
        let list: Vec<String> = serde_json::from_slice(&read(&path)?).map_err(|error| VoiceError::Damaged { path, reason: error.to_string() })?;
        let pieces = Arc::new(Pieces::new(list));
        let weights = ptts::loader::load_weights::<Q80F32>(&folder.join(WEIGHTS), &CPU).map_err(|error| VoiceError::Damaged { path: folder.join(WEIGHTS), reason: error.to_string() })?;
        let network = TTSModel::load(&weights, Box::new(Shared(pieces.clone())), &network()?, &HashMap::new())?;
        Ok(Self { network, pieces, voice: memory(&folder.join(VOICES).join(format!("{voice}.safetensors")))? })
    }

    pub fn pieces(&self) -> &Pieces {
        &self.pieces
    }

    /// Says a sentence and hands over the sound until `take` answers that it is enough; then this answers the same.
    pub fn say(&self, sentence: &str, take: &mut dyn FnMut(Vec<f32>) -> bool) -> Result<bool, VoiceError> {
        let pieces = self.pieces.cut(sentence);
        let most_frames = ((pieces.len() as f32 / 3.0 + 2.0) * FRAMES_A_SECOND).ceil() as usize;
        let heard = self.voice.layer_states.first().map_or(0, |layer| if let LayerAttentionState::FlowLm(state) = layer { state.current_end } else { 0 });
        let transformer_state = self.voice.with_seq_budget(heard + pieces.len() + most_frames)?;
        let mut state = TTSState { flow_lm_state: FlowLMState { transformer_state, conditions: None } };
        self.network.prompt_text(&mut state, &pieces)?;
        let mut decoder = self.network.init_mimi_state(1)?;
        let mut chance = NormalRng::new(TEMPERATURE, SEED)?;
        let mut doubler = Doubler::new();
        // a short answer needs a little longer to fade away
        let after_the_end = if sentence.split_whitespace().count() <= 4 { 5 } else { 3 };
        let (mut last, mut end) = (None, None);
        for frame in 0..most_frames {
            let input = last.as_ref().map_or(StepInput::Bos { batch: 1 }, StepInput::Latent);
            let (latent, is_end) = self.network.generate_step(&mut state, input, &mut chance)?;
            if is_end && end.is_none() && frame >= FEWEST_FRAMES {
                end = Some(frame);
            }
            let sound = doubler.double(&self.network.decode_latent(&latent, &mut decoder)?.to_vec()?);
            last = Some(latent);
            if end.is_some_and(|end| !has_voice(&sound) || frame >= end + after_the_end) {
                break;
            }
            if !take(sound) {
                return Ok(false);
            }
        }
        Ok(true)
    }
}

/// Puts a sample between every two, so that this voice plays at the same rate as the other. The new one lies on the curve
/// through the 32 samples around it.
struct Doubler {
    curve: [f32; 32],
    past: Vec<f32>,
}

impl Doubler {
    fn new() -> Self {
        let curve = std::array::from_fn(|at| {
            let distance = (at as f32 - 15.5) * PI;
            distance.sin() / distance * (distance / 32.0).cos().powi(2)
        });
        Self { curve, past: vec![0.0; 31] }
    }

    fn double(&mut self, sound: &[f32]) -> Vec<f32> {
        self.past.extend_from_slice(sound);
        let doubled = self.past.windows(32).flat_map(|near| [near[15], near.iter().zip(&self.curve).map(|(sample, share)| sample * share).sum()]).collect();
        self.past.drain(..sound.len());
        doubled
    }
}

/// Reads what `pack` saved after the network had heard a voice.
fn memory(path: &Path) -> Result<Memory, VoiceError> {
    let damaged = |reason: String| VoiceError::Damaged { path: path.into(), reason };
    let bytes = read(path)?;
    let file = SafeTensors::deserialize(&bytes).map_err(|error| damaged(error.to_string()))?;
    let mut layer_states = Vec::new();
    while let Ok(cache) = file.tensor(&format!("layer.{}", layer_states.len())) {
        let [2, 1, heard, heads, width] = *cache.shape() else { return Err(damaged(format!("a layer of shape {:?}", cache.shape()))) };
        let numbers: Vec<f32> = cache.data().as_chunks::<4>().0.iter().map(|bytes| f32::from_le_bytes(*bytes)).collect();
        let (keys, values) = numbers.split_at(numbers.len() / 2);
        let tensor = |numbers: &[f32]| Tensor::from_vec(numbers.to_vec(), (1, heard, heads, width), &CPU);
        layer_states.push(LayerAttentionState::FlowLm(StreamingMHAState { k_cache: tensor(keys)?, v_cache: tensor(values)?, current_end: heard }));
    }
    if layer_states.is_empty() { Err(damaged("no layers".into())) } else { Ok(StreamingTransformerState { layer_states }) }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn twice_the_samples_are_the_same_sound() {
        let tone = |rate: usize, count: usize| (0..count).map(|at| (at as f32 * 2.0 * PI * 3_000.0 / rate as f32).sin()).collect::<Vec<_>>();
        let mut doubler = Doubler::new();
        // however the sound is cut
        let doubled: Vec<f32> = tone(RATE, 2_000).chunks(700).flat_map(|part| doubler.double(part)).collect();
        assert_eq!(doubled.len(), 4_000);
        for (made, wanted) in doubled[32 + 64..].iter().zip(&tone(2 * RATE, 4_000)[64..]) {
            assert!((made - wanted).abs() < 0.002, "{made} instead of {wanted}");
        }
    }
}
