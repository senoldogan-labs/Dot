//! A voice that is ready to speak: text in, sound out, piece by piece. Two networks can do it, Pocket TTS with five voices
//! and EMA Lightning with one of its own.

use std::path::{Path, PathBuf};

use crate::ema::Ema;
use crate::pocket::Pocket;
use crate::text;

/// Samples in a second, whoever speaks: a loudspeaker that has to change with the voice would come later.
pub const RATE: usize = 48_000;

const PAUSE_BETWEEN_SENTENCES: usize = RATE * 150 / 1000;
/// A sentence begins with a small click, which 5 ms of fading in hide.
const FADE: usize = RATE / 200;
/// The networks breathe in for up to a fifth of a second before the first word. Nobody has to wait for that. How loud 20 ms
/// are tells breath and noise (0.001 to 0.003) from a word; a soft F or S comes just before that.
const BLOCK: usize = RATE / 50;
const VOICE: f32 = 0.004;
const BEFORE_THE_FIRST_WORD: usize = 2 * BLOCK;

#[derive(Debug, thiserror::Error)]
pub enum VoiceError {
    #[error("cannot read {path}: {source}")]
    File { path: PathBuf, source: std::io::Error },
    #[error("{path} is not what it should be: {reason}")]
    Damaged { path: PathBuf, reason: String },
    #[error("the network failed: {0}")]
    Network(#[from] xn::Error),
}

pub enum Speaker {
    Pocket(Box<Pocket>),
    Ema(Box<Ema>),
}

impl Speaker {
    /// Reads what a voice needs from the folder `voice/voices.sh` made. It works on as many processor cores as it is given.
    pub fn open(folder: &Path, voice: &str, cores: usize) -> Result<Self, VoiceError> {
        xn::set_num_threads(cores);
        Ok(match voice {
            "ema" => Self::Ema(Box::new(Ema::open(folder)?)),
            _ => Self::Pocket(Box::new(Pocket::open(folder, voice)?)),
        })
    }

    /// Says a text and hands over every piece of sound as soon as it is there, until `take` answers that it is enough.
    pub fn say(&self, text: &str, take: &mut dyn FnMut(&[f32]) -> bool) -> Result<(), VoiceError> {
        let sentences = match self {
            Self::Pocket(network) => text::sentences(text, network.pieces()),
            Self::Ema(_) => text::passages(text),
        };
        for (at, sentence) in sentences.iter().enumerate() {
            if at > 0 && !take(&[0.0; PAUSE_BETWEEN_SENTENCES]) {
                break;
            }
            let mut beginning = Beginning::default();
            let mut hand_over = |sound: Vec<f32>| {
                let sound = beginning.pass(sound);
                sound.is_empty() || take(&sound)
            };
            let is_heard = match self {
                Self::Pocket(network) => network.say(sentence, &mut hand_over)?,
                Self::Ema(network) => network.say(sentence, &mut hand_over)?,
            };
            if !is_heard {
                break;
            }
        }
        Ok(())
    }
}

/// Holds back what comes before the first word.
#[derive(Default)]
struct Beginning {
    silence: Vec<f32>,
    is_over: bool,
}

impl Beginning {
    /// What is to be heard of the next piece of sound: nothing until a word begins, then everything.
    fn pass(&mut self, sound: Vec<f32>) -> Vec<f32> {
        if self.is_over {
            return sound;
        }
        let word = sound.chunks(BLOCK).position(is_voice);
        let word_or_end = self.silence.len() + word.map_or(sound.len(), |word| word * BLOCK);
        self.silence.extend(sound);
        self.silence.drain(..word_or_end.saturating_sub(BEFORE_THE_FIRST_WORD));
        if word.is_none() {
            return Vec::new();
        }
        self.is_over = true;
        let mut sound = std::mem::take(&mut self.silence);
        sound.iter_mut().take(FADE).enumerate().for_each(|(at, sample)| *sample *= at as f32 / FADE as f32);
        sound
    }
}

pub fn has_voice(sound: &[f32]) -> bool {
    sound.chunks(BLOCK).any(is_voice)
}

fn is_voice(block: &[f32]) -> bool {
    block.iter().map(|sample| sample * sample).sum::<f32>() > VOICE * VOICE * block.len() as f32
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn nobody_waits_for_the_silence_before_the_first_word() {
        let (silence, word) = (vec![0.001; 5 * BLOCK], vec![0.1; BLOCK]);
        let mut beginning = Beginning::default();
        assert!(beginning.pass(silence.clone()).is_empty());
        let heard = beginning.pass([silence.clone(), word].concat());
        assert_eq!(heard.len(), BEFORE_THE_FIRST_WORD + BLOCK);
        assert!(heard[0].abs() < 1e-6 && heard[BEFORE_THE_FIRST_WORD] > 0.09);
        // later silence belongs to what is said
        assert_eq!(beginning.pass(silence).len(), 5 * BLOCK);
    }

    #[test]
    fn a_word_at_once_loses_nothing() {
        assert_eq!(Beginning::default().pass(vec![0.1; 3 * BLOCK]).len(), 3 * BLOCK);
    }
}
