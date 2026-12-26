//! What everybody expects of a voice, whoever it is.
//! DOT_VOICES=<the folder voice/voices.sh made> cargo test --release -- --ignored --nocapture

use std::path::Path;
use std::time::Instant;

use dot_voice::speaker::{RATE, Speaker, has_voice};

#[test]
#[ignore = "needs the published weights"]
fn a_voice_begins_at_once_ends_softly_and_always_sounds_the_same() {
    let folder = std::env::var("DOT_VOICES").expect("DOT_VOICES is missing");
    for voice in ["ema", "female_1", "female_2", "female_3", "male_2", "male_3"] {
        let speaker = Speaker::open(Path::new(&folder), voice, 1).expect("a voice");
        for text in ["Tamam.", "Göndereyim mi?", "Yarın takvimin tamamen boş görünüyor. İstersen sabah için bir hatırlatma ekleyebilirim."] {
            let say = || {
                let (start, mut first, mut sound) = (Instant::now(), None, Vec::new());
                let mut take = |part: &[f32]| {
                    first.get_or_insert_with(|| start.elapsed());
                    sound.extend_from_slice(part);
                    true
                };
                speaker.say(text, &mut take).expect("speech");
                (first.expect("a first word"), sound)
            };
            let ((first, sound), (_, again)) = (say(), say());
            println!("{voice}: first word after {:.0} ms, {:.2} s of \"{text}\"", first.as_secs_f64() * 1e3, sound.len() as f64 / RATE as f64);
            assert!(has_voice(&sound[..RATE * 60 / 1000]), "{voice} lets one wait");
            assert!(sound[sound.len() - RATE / 1000..].iter().all(|sample| sample.abs() < 0.01), "{voice} breaks off");
            assert!(sound == again, "{voice} says it differently");
        }
    }
}

#[test]
#[ignore = "needs the published weights"]
fn a_voice_stops_when_nobody_listens() {
    let folder = std::env::var("DOT_VOICES").expect("DOT_VOICES is missing");
    for voice in ["ema", "female_2"] {
        let mut heard = 0;
        let mut take = |_: &[f32]| {
            heard += 1;
            heard < 2
        };
        Speaker::open(Path::new(&folder), voice, 1).expect("a voice").say(&"Bugün hava çok güzel olacak. ".repeat(9), &mut take).expect("speech");
        assert_eq!(heard, 2, "{voice}");
    }
}
