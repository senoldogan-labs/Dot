//! Says texts on the Mac, writes each to a file and tells how long it took.
//! usage: try <folder> <cores> < lines of voice, file.wav and text with tabs between them

use std::error::Error;
use std::path::Path;
use std::time::Instant;

use dot_voice::speaker::{RATE, Speaker};

fn wav(samples: &[f32]) -> Vec<u8> {
    let bytes = samples.len() as u32 * 2;
    let mut file = b"RIFF".to_vec();
    file.extend((36 + bytes).to_le_bytes());
    file.extend(b"WAVEfmt \x10\0\0\0\x01\0\x01\0");
    file.extend((RATE as u32).to_le_bytes());
    file.extend((RATE as u32 * 2).to_le_bytes());
    file.extend(b"\x02\0\x10\0data");
    file.extend(bytes.to_le_bytes());
    file.extend(samples.iter().flat_map(|sample| ((sample.clamp(-1.0, 1.0) * 32767.0) as i16).to_le_bytes()));
    file
}

fn main() -> Result<(), Box<dyn Error>> {
    let arguments: Vec<String> = std::env::args().skip(1).collect();
    let [folder, cores] = arguments.as_slice() else { return Err("usage: try <folder> <cores> < lines".into()) };
    let mut opened: Option<(String, Speaker)> = None;
    for line in std::io::stdin().lines() {
        let line = line?;
        let [voice, file, text] = line.splitn(3, '\t').collect::<Vec<_>>()[..] else { return Err(format!("not a line: {line}").into()) };
        let speaker = match &mut opened {
            Some((name, speaker)) if name == voice => speaker,
            other => {
                let start = Instant::now();
                let speaker = Speaker::open(Path::new(folder), voice, cores.parse()?)?;
                println!("opened {voice} in {:.0} ms", start.elapsed().as_secs_f64() * 1e3);
                &mut other.insert((voice.into(), speaker)).1
            }
        };
        let start = Instant::now();
        let (mut sound, mut first) = (Vec::new(), None);
        speaker.say(text, &mut |part| {
            first.get_or_insert_with(|| start.elapsed());
            sound.extend_from_slice(part);
            true
        })?;
        let (all, seconds) = (start.elapsed().as_secs_f64(), sound.len() as f64 / RATE as f64);
        println!("{file}: first word after {:.0} ms, {seconds:.2} s of speech {:.1} times as fast", first.unwrap_or_default().as_secs_f64() * 1e3, seconds / all);
        std::fs::write(file, wav(&sound))?;
    }
    Ok(())
}
