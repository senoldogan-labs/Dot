//! EMA Lightning: letters in, sound out. It plans how long every letter takes, thinks the whole passage over in four steps
//! and turns the result into sound, a window at a time, so that the first word is there before the last one is made. Every
//! step and every number follows the program the weights were published with (ema-lightning 1.1.2 by Canberk Aslan).

use std::path::Path;

use ptts::flow_lm::{NormalRng, Rng};
use xn::nn::{LayerNorm, Linear, VB};
use xn::{CPU, CpuDevice, Error, Result, Tensor};

use crate::speaker::{RATE, VoiceError};

/// The file with the weights, which `voice/unpack-ema.py` makes.
const WEIGHTS: &str = "ema.safetensors";
/// What it can read, in the order of the numbers it knows the letters by. The first two numbers stand for no letter.
pub const LETTERS: &str = " !\"%&'(),-./:;?abcdefghijklmnopqrstuvwxyzçöüğış";
const NO_LETTERS: usize = 2;

const WIDTH: usize = 224;
/// Numbers a frame is thought of in, and samples it becomes.
const THOUGHT: usize = 64;
const FRAME: usize = RATE / 25;
const STEPS: usize = 4;
/// Frames a word gets at most, should the network ever lose its measure.
const LONGEST_WORD: f32 = 250.0;
/// The same words always sound the same. Of 42 seeds this one was understood best in 200 answers, and it lets words end where
/// others break off in the middle of a breath.
const SEED: u64 = 38;

/// Frames that become sound together. The first ones are few, so that they are heard early; every window after them is
/// twice as long, for which what is heard meanwhile leaves the time.
const FIRST_WINDOW: usize = 10;
const LONGEST_WINDOW: usize = 100;
/// Frames on both sides of a window that are decoded with it, because a frame sounds different without its neighbours.
const NEIGHBOURS: usize = 8;
/// The network ends abruptly.
const FADE: usize = RATE * 15 / 1000;

type Numbers = Tensor<f32, CpuDevice>;
type Layer = Linear<f32, CpuDevice>;
type File = xn::nn::Path<CpuDevice>;

pub struct Ema {
    reader: Reader,
    aligner: Aligner,
    thinker: Thinker,
    decoder: Decoder,
}

impl Ema {
    pub fn open(folder: &Path) -> std::result::Result<Self, VoiceError> {
        let path = folder.join(WEIGHTS);
        let load = || -> Result<_> {
            let file = VB::load(&[&path], CPU)?.root();
            Ok(Self { reader: Reader::load(&file)?, aligner: Aligner::load(&file.pp("aligner"))?, thinker: Thinker::load(&file)?, decoder: Decoder::load(&file.pp("decoder"))? })
        };
        load().map_err(|error| VoiceError::Damaged { path: path.clone(), reason: error.to_string() })
    }

    /// Says a passage and hands over the sound until `take` answers that it is enough; then this answers the same.
    pub fn say(&self, passage: &str, take: &mut dyn FnMut(Vec<f32>) -> bool) -> std::result::Result<bool, VoiceError> {
        let letters: Vec<char> = passage.chars().collect();
        let (meaning, durations) = self.reader.read(&letters)?;
        let plan = Plan::new(&letters, &durations);
        let frames = plan.frames.len();
        let thoughts = self.thinker.think(&self.aligner.align(&meaning, &plan)?)?;
        let (mut from, mut window) = (0, FIRST_WINDOW);
        while from < frames {
            let to = (from + window).min(frames);
            let (first, last) = (from.saturating_sub(NEIGHBOURS), (to + NEIGHBOURS).min(frames));
            let mut sound = self.decoder.decode(&thoughts.narrow(2, first..last)?.contiguous()?)?;
            sound.truncate((to - first) * FRAME);
            sound.drain(..(from - first) * FRAME);
            if to == frames {
                sound.iter_mut().rev().take(FADE).enumerate().for_each(|(at, sample)| *sample *= at as f32 / FADE as f32);
            }
            if !take(sound) {
                return Ok(false);
            }
            (from, window) = (to, (2 * window).min(LONGEST_WINDOW));
        }
        Ok(true)
    }
}

/// When every letter is said. Places are counted in letters, so that a frame in the middle of a word of four letters is
/// two letters behind its beginning.
#[derive(Debug, PartialEq)]
struct Plan {
    /// Where each word begins, and the end of the last one. The space after a word belongs to it.
    words: Vec<usize>,
    /// The middle of every letter.
    letters: Vec<f32>,
    /// The word of every frame and its place.
    frames: Vec<(usize, f32)>,
}

impl Plan {
    /// From how many frames every letter takes. A word gets whole frames.
    fn new(letters: &[char], durations: &[f32]) -> Self {
        let begins = (1..letters.len()).filter(|&at| letters[at] != ' ' && letters[at - 1] == ' ');
        let mut plan = Self { words: std::iter::once(0).chain(begins).chain([letters.len()]).collect(), letters: Vec::new(), frames: Vec::new() };
        for (word, ends) in plan.words.windows(2).enumerate() {
            let (begin, length) = (ends[0] as f32, (ends[1] - ends[0]) as f32);
            let durations = &durations[ends[0]..ends[1]];
            let all: f32 = durations.iter().sum();
            let mut before = 0.0;
            for duration in durations {
                plan.letters.push(begin + (before + duration / 2.0) / all * length);
                before += duration;
            }
            let frames = all.round().clamp(1.0, LONGEST_WORD);
            plan.frames.extend((0..frames as usize).map(|frame| (word, begin + frame as f32 / frames * length)));
        }
        plan
    }
}

/// Makes numbers of letters that know about the letters around them, and says how many frames each letter takes.
struct Reader {
    letters: Numbers,
    blocks: Vec<ReadingBlock>,
    norm: LayerNorm<f32, CpuDevice>,
    timing: [(Convolution, Numbers, Numbers); 2],
    duration: Layer,
}

struct ReadingBlock {
    around: Convolution,
    norm: LayerNorm<f32, CpuDevice>,
    widen: Layer,
    narrow: Layer,
    share: Numbers,
}

impl Reader {
    fn load(file: &File) -> Result<Self> {
        let block = |at: usize| -> Result<_> {
            let file = file.pp("text.conv").pp(at);
            Ok(ReadingBlock { around: Convolution::load(&file.pp("dw"), 1)?, norm: norm(&file.pp("norm"))?, widen: layer(&file.pp("pw1"))?, narrow: layer(&file.pp("pw2"))?, share: numbers(&file, "gamma")? })
        };
        let timing = |at: usize| -> Result<_> {
            let (file, norm) = (file.pp("chardur.net").pp(at), file.pp("chardur.net").pp(at + 2));
            let along = |name: &str| numbers(&norm, name)?.reshape((1, (), 1));
            Ok((Convolution::load(&file, 1)?, along("weight")?, along("bias")?))
        };
        Ok(Self {
            letters: numbers(file, "text.emb.weight")?,
            blocks: (0..4).map(block).collect::<Result<_>>()?,
            norm: norm(&file.pp("text.norm"))?,
            timing: [timing(0)?, timing(4)?],
            duration: layer(&file.pp("chardur.out"))?,
        })
    }

    fn read(&self, letters: &[char]) -> Result<(Numbers, Vec<f32>)> {
        let known = |letter: &char| LETTERS.chars().position(|known| known == *letter).map_or(1, |at| at + NO_LETTERS) as i64;
        let letters: Vec<i64> = letters.iter().map(known).collect();
        let meaning = self.letters.index_select(&Tensor::from_vec(letters, ((),), &CPU)?, 0)?.unsqueeze(0)?;
        for block in &self.blocks {
            let near = block.norm.forward(&turned(&block.around.over(&turned(&meaning)?)?)?)?;
            meaning.inplace_add(&block.narrow.forward(&block.widen.forward(&near)?.gelu_erf()?)?.broadcast_mul(&block.share)?)?;
        }
        let meaning = self.norm.forward(&meaning)?;
        let mut timing = turned(&meaning)?;
        for (convolution, weight, bias) in &self.timing {
            timing = evened(&convolution.over(&timing)?.silu()?)?.broadcast_mul(weight)?.broadcast_add(bias)?;
        }
        let durations = self.duration.forward(&turned(&timing)?)?.to_vec()?;
        Ok((meaning, durations.iter().map(|duration| duration.min(6.0).exp_m1().max(1e-3)).collect()))
    }
}

/// Tells every frame what it is to sound like: a mixture of the letters of its own word and of the words beside it, the
/// nearest ones most.
struct Aligner {
    question: Vec<f32>,
    keys: Layer,
    values: Layer,
    out: Layer,
    /// What being away costs, for every head, and how much the rest counts.
    distance: Vec<f32>,
    likeness: f32,
}

impl Aligner {
    const HEADS: usize = 4;
    const HEAD: usize = WIDTH / Self::HEADS;

    fn load(file: &File) -> Result<Self> {
        let exp = |name: &str| -> Result<Vec<f32>> { Ok(numbers(file, name)?.to_vec()?.into_iter().map(f32::exp).collect()) };
        let distance = numbers(file, "bias_w")?.to_vec()?.iter().zip(exp("log_sigma")?).map(|(cost, width)| cost / (2.0 * width * width)).collect();
        Ok(Self {
            question: layer(&file.pp("q"))?.forward(&numbers(file, "frame_q")?)?.to_vec()?,
            keys: layer(&file.pp("k"))?,
            values: layer(&file.pp("v"))?,
            out: layer(&file.pp("o"))?,
            distance,
            likeness: exp("log_temp")?.iter().sum::<f32>() / (Self::HEAD as f32).sqrt(),
        })
    }

    fn align(&self, meaning: &Numbers, plan: &Plan) -> Result<Numbers> {
        let frames: Vec<f32> = plan.frames.iter().map(|frame| frame.1).collect();
        let questions = Self::placed(&Tensor::from_vec(self.question.repeat(frames.len()), (1, (), WIDTH), &CPU)?, &frames)?;
        let keys = Self::placed(&self.keys.forward(meaning)?, &plan.letters)?;
        let values = self.values.forward(meaning)?.to_vec()?;
        let mut mixed = vec![0.0; frames.len() * WIDTH];
        for (at, mixed) in mixed.chunks_mut(Self::HEAD).enumerate() {
            let (frame, head) = (at / Self::HEADS, at % Self::HEADS);
            let (word, place) = plan.frames[frame];
            let near = plan.words[word.saturating_sub(1)]..plan.words[(word + 2).min(plan.words.len() - 1)];
            let question = &questions[(head * frames.len() + frame) * Self::HEAD..][..Self::HEAD];
            let scores = near.clone().map(|letter| {
                let key = &keys[(head * plan.letters.len() + letter) * Self::HEAD..];
                question.iter().zip(key).map(|(one, other)| one * other).sum::<f32>() * self.likeness - self.distance[head] * (place - plan.letters[letter]).powi(2)
            });
            let scores: Vec<f32> = scores.collect();
            let best = scores.iter().copied().fold(f32::NEG_INFINITY, f32::max);
            let all: f32 = scores.iter().map(|score| (score - best).exp()).sum();
            for (letter, score) in near.zip(scores) {
                let share = (score - best).exp() / all;
                mixed.iter_mut().zip(&values[letter * WIDTH + head * Self::HEAD..]).for_each(|(mixed, value)| *mixed += share * value);
            }
        }
        self.out.forward(&Tensor::from_vec(mixed, (1, (), WIDTH), &CPU)?)
    }

    /// Head by head, turned by the place of each row.
    fn placed(rows: &Numbers, places: &[f32]) -> Result<Vec<f32>> {
        let places: Vec<f32> = places.iter().map(|place| place * 4.0).collect();
        let (cos, sin) = turns(&places, Self::HEAD)?;
        heads(rows, Self::HEADS)?.rope(&cos, &sin, 0)?.to_vec()
    }
}

/// Makes thoughts out of noise in a few steps.
struct Thinker {
    into: Layer,
    blocks: Vec<ThinkingBlock>,
    /// How the last layer is bent in every step.
    last: Vec<Bend>,
    out: Layer,
}

struct ThinkingBlock {
    /// How each half is bent in every step, and how much of it counts.
    attending: Vec<(Bend, Numbers)>,
    mixing: Vec<(Bend, Numbers)>,
    questions_keys_values: Layer,
    attended: Layer,
    gate: Layer,
    widen: Layer,
    narrow: Layer,
}

/// A norm whose scale and shift depend on the step.
struct Bend {
    scale: Numbers,
    shift: Numbers,
}

impl Bend {
    /// Out of rows of numbers: the shift, and in the next row the scale.
    fn new(rows: &Numbers, shift: usize) -> Result<Self> {
        Ok(Self { scale: row(rows, shift + 1)?.add_scalar(1.0)?, shift: row(rows, shift)? })
    }

    fn over(&self, x: &Numbers) -> Result<Numbers> {
        x.layer_norm(&self.scale, &self.shift, 1e-6)
    }
}

impl Thinker {
    const HEADS: usize = 8;

    fn load(file: &File) -> Result<Self> {
        let clock = [layer(&file.pp("t_embed.mlp.0"))?, layer(&file.pp("t_embed.mlp.2"))?];
        let moment = |step: usize| -> Result<_> {
            let angle = |at: usize| time(step) * 1000.0 * 10_000f32.powf(-(at as f32) / 128.0);
            let waves = (0..128).map(|at| angle(at).cos()).chain((0..128).map(|at| angle(at).sin())).collect();
            clock[1].forward(&clock[0].forward(&Tensor::from_vec(waves, (1, 256), &CPU)?)?.silu()?)?.silu()
        };
        let moments = (0..STEPS).map(moment).collect::<Result<Vec<_>>>()?;
        // six rows for every step, which each block moves a little
        let rows = |name: &str| -> Result<Vec<Numbers>> {
            let layer = layer(&file.pp(name))?;
            moments.iter().map(|moment| layer.forward(moment)?.reshape(((), WIDTH))).collect()
        };
        let shared = rows("ada_shared.1")?;
        let block = |at: usize| -> Result<_> {
            let file = file.pp("blocks").pp(at);
            let moved = numbers(&file, "ada_offset")?;
            let half = |first: usize| -> Result<_> {
                shared.iter().map(|rows| rows.add(&moved).and_then(|rows| Ok((Bend::new(&rows, first)?, row(&rows, first + 2)?)))).collect()
            };
            Ok(ThinkingBlock {
                attending: half(0)?,
                mixing: half(3)?,
                questions_keys_values: layer(&file.pp("attn.qkv"))?,
                attended: layer(&file.pp("attn.proj"))?,
                gate: layer(&file.pp("ff.w1"))?,
                widen: layer(&file.pp("ff.w3"))?,
                narrow: layer(&file.pp("ff.w2"))?,
            })
        };
        Ok(Self {
            into: layer(&file.pp("in_proj"))?,
            blocks: (0..6).map(block).collect::<Result<_>>()?,
            last: rows("ada_out.1")?.iter().map(|rows| Bend::new(rows, 0)).collect::<Result<_>>()?,
            out: layer(&file.pp("out_proj"))?,
        })
    }

    /// The thoughts, one row for each of their numbers and in it every frame.
    fn think(&self, wanted: &Numbers) -> Result<Numbers> {
        let frames = wanted.dim(1usize)?;
        let places: Vec<f32> = (0..frames).map(|frame| frame as f32).collect();
        let turns = turns(&places, WIDTH / Self::HEADS)?;
        let mut chance = NormalRng::new(1.0, SEED)?;
        let mut noise = || Tensor::from_vec((0..frames * THOUGHT).map(|_| chance.sample()).collect(), (1, frames, THOUGHT), &CPU);
        let mut thoughts = noise()?;
        for step in 0..STEPS {
            thoughts = thoughts.add(&self.direction(&thoughts, wanted, step, &turns)?.scale(1.0 - time(step))?)?;
            if step + 1 < STEPS {
                // a step back, to come from another side
                thoughts = thoughts.scale(time(step + 1))?.add(&noise()?.scale(1.0 - time(step + 1))?)?;
            }
        }
        turned(&thoughts)
    }

    fn direction(&self, thoughts: &Numbers, wanted: &Numbers, step: usize, (cos, sin): &(Numbers, Numbers)) -> Result<Numbers> {
        let frames = wanted.dim(1usize)?;
        let x = self.into.forward(thoughts)?.add(wanted)?;
        for block in &self.blocks {
            let (bend, share) = &block.attending[step];
            let all = block.questions_keys_values.forward(&bend.over(&x)?)?;
            let part = |at: usize| heads(&all.narrow(2, at * WIDTH..(at + 1) * WIDTH)?.contiguous()?, Self::HEADS);
            let (questions, keys, values) = (part(0)?.rope(cos, sin, 0)?, part(1)?.rope(cos, sin, 0)?, part(2)?);
            let likeness = questions.scale(1.0 / ((WIDTH / Self::HEADS) as f32).sqrt())?.matmul_t(&keys)?;
            let attended = likeness.softmax()?.matmul(&values)?.transpose(1, 2)?.contiguous()?.reshape((1, frames, WIDTH))?;
            x.inplace_add(&block.attended.forward(&attended)?.broadcast_mul(share)?)?;
            let (bend, share) = &block.mixing[step];
            let bent = bend.over(&x)?;
            let mixed = block.narrow.forward(&block.gate.forward(&bent)?.silu()?.mul(&block.widen.forward(&bent)?)?)?;
            x.inplace_add(&mixed.broadcast_mul(share)?)?;
        }
        self.out.forward(&self.last[step].over(&x)?)
    }
}

/// How far a step is on the way from noise to a thought.
fn time(step: usize) -> f32 {
    step as f32 / STEPS as f32
}

/// Turns thoughts into sound, by stretching them in six stages and smoothing them after each.
struct Decoder {
    into: Convolution,
    stages: Vec<Stage>,
    out: Convolution,
}

struct Stage {
    stretch: Convolution,
    times: usize,
    /// Three smoothers that look differently far, of which the average counts.
    smoothers: Vec<[(Convolution, Convolution); 3]>,
}

impl Decoder {
    fn load(file: &File) -> Result<Self> {
        let stage = |(at, times): (usize, usize)| -> Result<_> {
            let smoother = |number: usize| -> Result<_> {
                let file = file.pp("blocks").pp(number);
                let pair = |at: usize| -> Result<_> { Ok((Convolution::load(&file.pp("convs1").pp(at), 2 * at + 1)?, Convolution::load(&file.pp("convs2").pp(at), 1)?)) };
                Ok([pair(0)?, pair(1)?, pair(2)?])
            };
            Ok(Stage { stretch: Convolution::load(&file.pp("ups").pp(at), 1)?, times, smoothers: (3 * at..3 * at + 3).map(smoother).collect::<Result<_>>()? })
        };
        Ok(Self {
            into: Convolution::load(&file.pp("pre"), 1)?,
            stages: [8, 6, 5, 2, 2, 2].into_iter().enumerate().map(stage).collect::<Result<_>>()?,
            out: Convolution::load(&file.pp("post"), 1)?,
        })
    }

    fn decode(&self, thoughts: &Numbers) -> Result<Vec<f32>> {
        let mut sound = self.into.over(thoughts)?;
        for stage in &self.stages {
            let Convolution { weight, bias, .. } = &stage.stretch;
            let stretched = leaked(&sound, 0.1)?.conv_transpose1d(weight, Some(bias), stage.times, (weight.dim(2usize)? - stage.times) / 2, 0, 1)?;
            sound = stretched.zeros_like()?;
            for smoother in &stage.smoothers {
                let smooth = stretched.copy()?;
                for (one, other) in smoother {
                    smooth.inplace_add(&other.over(&leaked(&one.over(&leaked(&smooth, 0.1)?)?, 0.1)?)?)?;
                }
                sound.inplace_add(&smooth)?;
            }
            sound = sound.scale(1.0 / stage.smoothers.len() as f32)?;
        }
        self.out.over(&leaked(&sound, 0.01)?)?.tanh()?.to_vec()
    }
}

/// Mixes every place with those around it and leaves as many as there were.
struct Convolution {
    weight: Numbers,
    bias: Numbers,
    /// From one place it looks at to the next.
    distance: usize,
}

impl Convolution {
    fn load(file: &File, distance: usize) -> Result<Self> {
        Ok(Self { weight: numbers(file, "weight")?, bias: numbers(file, "bias")?, distance })
    }

    fn over(&self, x: &Numbers) -> Result<Numbers> {
        let (_, inputs, size) = self.weight.dims3()?;
        x.conv1d(&self.weight, Some(&self.bias), 1, (size - 1) * self.distance / 2, self.distance, x.dim(1usize)? / inputs)
    }
}

/// A tensor in the shape the file has it in.
fn numbers(file: &File, name: &str) -> Result<Numbers> {
    let shape = file.shape(name).ok_or_else(|| Error::msg(format!("no {}.{name} in it", file.prefix())))?;
    file.tensor(name, shape.clone())
}

fn layer(file: &File) -> Result<Layer> {
    let layer = Layer::new(numbers(file, "weight")?);
    Ok(if file.contains("bias") { layer.with_bias(numbers(file, "bias")?) } else { layer })
}

fn norm(file: &File) -> Result<LayerNorm<f32, CpuDevice>> {
    LayerNorm::new(numbers(file, "weight")?, numbers(file, "bias")?, 1e-5)
}

fn row(rows: &Numbers, at: usize) -> Result<Numbers> {
    rows.narrow(0, at..at + 1)?.contiguous()?.reshape(WIDTH)
}

fn turned(x: &Numbers) -> Result<Numbers> {
    x.t()?.contiguous()
}

/// Cuts every row into parts that are looked at one by one.
fn heads(rows: &Numbers, count: usize) -> Result<Numbers> {
    rows.reshape((1, (), count, WIDTH / count))?.transpose(1, 2)?.contiguous()
}

/// The angles by which the numbers of each place are turned, so that likeness depends on the distance.
fn turns(places: &[f32], width: usize) -> Result<(Numbers, Numbers)> {
    let half = width / 2;
    let angles = places.iter().flat_map(|place| (0..half).map(move |at| place / 10_000f32.powf(at as f32 / half as f32))).collect();
    let angles = Tensor::from_vec(angles, ((), half), &CPU)?;
    Ok((angles.cos()?, angles.sin()?))
}

/// Brings all numbers together to an average of nothing and a spread of one.
fn evened(x: &Numbers) -> Result<Numbers> {
    let all = x.to_vec()?;
    let mean = all.iter().sum::<f32>() / all.len() as f32;
    let spread = (all.iter().map(|number| (number - mean).powi(2)).sum::<f32>() / all.len() as f32 + 1e-5).sqrt();
    x.scale_add(1.0 / spread, -mean / spread)
}

/// Lets only a part of what is below nothing through.
fn leaked(x: &Numbers, part: f32) -> Result<Numbers> {
    let leaked = x.copy()?;
    leaked.storage_mut()?.iter_mut().for_each(|number| *number *= if *number < 0.0 { part } else { 1.0 });
    Ok(leaked)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_word_gets_whole_frames_and_its_letters_their_part_of_them() {
        let plan = Plan::new(&['o', ' ', 'v', 'e'], &[1.4, 1.0, 1.0, 2.0]);
        assert_eq!(plan.words, [0, 2, 4]);
        assert_eq!(plan.frames, [(0, 0.0), (0, 1.0), (1, 2.0), (1, 2.0 + 2.0 / 3.0), (1, 2.0 + 4.0 / 3.0)]);
        assert!(plan.letters.iter().zip([0.583, 1.583, 2.333, 3.333]).all(|(is, wanted)| (is - wanted).abs() < 0.001), "{:?}", plan.letters);
    }
}
