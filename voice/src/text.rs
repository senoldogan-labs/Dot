//! What a text has to look like before a network reads it. Numbers and signs are words already when it comes here.
//! The rules are the ones the makers of the weights found out (github.com/witetech/pocket-tts-turkish, frontend.py, and
//! ema-lightning 1.1.2, frontend.py and chunker.py).

use crate::ema::LETTERS;
use crate::pieces::Pieces;

/// EMA stumbles over a word or two alone, so that shorter sentences share a passage with the one beside them.
const SHORT: usize = 25;
/// Ten seconds, the most it learned from.
const LONGEST: usize = 180;
/// From here on the first words are said before the rest is made. Whoever waits for less does not notice it, and hears no pause
/// at a comma.
const LONG: usize = 120;

/// For Pocket TTS, which learned from single sentences.
pub fn sentences(text: &str, pieces: &Pieces) -> Vec<String> {
    // of a sentence that is longer than what it learned from the network skips words, and in the end it says nothing at all
    let mut found: Vec<String> = split(text).iter().flat_map(|sentence| if sentence.chars().count() > LONGEST { breaths(sentence) } else { vec![sentence.clone()] }).collect();
    if let Some(first) = found.iter().position(|sentence| sentence.chars().any(char::is_alphanumeric))
        && let Some((opening, rest)) = opened(&found[first])
    {
        found.splice(first..=first, [opening, rest]);
    }
    found.iter().map(|sentence| readable(sentence, pieces)).filter(|sentence| sentence.chars().any(char::is_alphanumeric)).collect()
}

/// The first words of a long sentence, which do not wait for the rest of it: cut at the first comma, colon or semicolon that
/// leaves enough on both sides. Two seconds of sound cover the time in which the rest is begun.
fn opened(sentence: &str) -> Option<(String, String)> {
    let count = |text: &str| text.trim().chars().count();
    if count(sentence) < LONG {
        return None;
    }
    sentence.char_indices().filter(|(_, letter)| ",;:".contains(*letter)).map(|(at, _)| sentence.split_at(at + 1)).find_map(|(opening, rest)| {
        // "3,5" and "14:00" have no space after their mark
        (rest.starts_with(char::is_whitespace) && count(opening) >= SHORT && count(rest) >= SHORT).then(|| (opening.to_owned(), rest.to_owned()))
    })
}

/// For EMA, which learned from everything one can say in a breath or two.
pub fn passages(text: &str) -> Vec<String> {
    let mut found: Vec<String> = Vec::new();
    for sentence in split(&small(text)).iter().flat_map(|sentence| breaths(sentence)).filter(|sentence| sentence.chars().any(char::is_alphabetic)) {
        let length = |text: &str| text.chars().count();
        match found.last_mut() {
            Some(last) if length(last).min(length(&sentence)) < SHORT && length(last) + length(&sentence) < LONGEST => {
                last.push(' ');
                last.push_str(&sentence);
            }
            _ => found.push(sentence),
        }
    }
    found
}

/// Only letters EMA knows, all of them small.
fn small(text: &str) -> String {
    let mut fitting = String::new();
    for letter in text.chars() {
        match letter {
            'I' => fitting.push('ı'),
            'İ' => fitting.push('i'),
            '…' => fitting.push('.'),
            '’' | '‘' => fitting.push('\''),
            '“' | '”' | '«' | '»' => fitting.push('"'),
            '–' | '—' => fitting.push('-'),
            '\n' => fitting.push('\n'),
            _ => fitting.extend(letter.to_lowercase().map(|letter| match letter {
                'â' | 'á' | 'à' | 'ä' | 'ã' | 'å' => 'a',
                'é' | 'è' | 'ê' | 'ë' => 'e',
                'î' | 'í' | 'ì' | 'ï' => 'i',
                'ô' | 'ó' | 'ò' | 'õ' | 'ø' => 'o',
                'û' | 'ú' | 'ù' => 'u',
                'ñ' => 'n',
                _ if LETTERS.contains(letter) => letter,
                _ => ' ',
            })),
        }
    }
    fitting
}

/// A sentence that is too long for one breath is cut at a comma or, without one, between two words.
fn breaths(sentence: &str) -> Vec<String> {
    let mut words = sentence.split_whitespace().collect::<Vec<_>>().join(" ");
    let mut found = Vec::new();
    while let Some((end, _)) = words.char_indices().nth(LONGEST) {
        let place = words[..end].rfind([',', ';', ':']).map(|at| at + 1).or_else(|| words[..end].rfind(' ')).unwrap_or(end);
        let rest = words.split_off(place);
        found.push(ended(&words));
        words = rest.trim_start().into();
    }
    found.push(ended(&words));
    found
}

/// The last mark of a text is a full stop unless it has a better one.
fn ended(text: &str) -> String {
    let text = text.trim_end_matches([' ', ',', ';', ':', '-']);
    if text.trim_end_matches(['"', '\'', ')']).ends_with(['.', '!', '?']) { text.into() } else { format!("{text}.") }
}

fn split(text: &str) -> Vec<String> {
    let mut found = Vec::new();
    let mut current = String::new();
    let mut letters = text.chars().peekable();
    while let Some(letter) = letters.next() {
        current.push(letter);
        let is_end = letter == '\n' || ".!?…".contains(letter) && letters.peek().is_none_or(|next| next.is_whitespace());
        if is_end || letters.peek().is_none() {
            found.push(std::mem::take(&mut current));
        }
    }
    found
}

/// Only letters Pocket TTS knows, a small one first and a full stop at the end: a capital at the beginning is often
/// swallowed, and without an end the last word is repeated.
fn readable(sentence: &str, pieces: &Pieces) -> String {
    let mut fitting = String::new();
    for letter in sentence.chars() {
        match letter {
            'w' => fitting.push('v'),
            'W' => fitting.push('V'),
            'x' => fitting.push_str("ks"),
            'X' => fitting.push_str("Ks"),
            'q' => fitting.push('k'),
            'Q' => fitting.push('K'),
            '’' | '\'' => {}
            '…' => fitting.push('.'),
            _ => fitting.push(if pieces.knows(letter) { letter } else { ' ' }),
        }
    }
    let mut words = fitting.split_whitespace().collect::<Vec<_>>().join(" ");
    for mark in [".", ",", "!", "?", ":", ";"] {
        words = words.replace(&format!(" {mark}"), mark);
    }
    let mut letters = words.chars();
    let first = match (letters.next(), letters.clone().next()) {
        // "TRT" and "A" stay as they are
        (Some(first), Some(second)) if first.is_uppercase() && second.is_lowercase() => match first {
            'I' => "ı".to_string(),
            'İ' => "i".to_string(),
            other => other.to_lowercase().collect(),
        },
        (Some(first), _) => first.to_string(),
        (None, _) => return words,
    };
    let sentence = format!("{first}{}", letters.as_str());
    match sentence.chars().last() {
        Some('.' | '!' | '?') => sentence,
        Some(',' | ';' | ':' | '-') => format!("{}.", &sentence[..sentence.len() - 1]),
        _ => format!("{sentence}."),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pieces() -> Pieces {
        Pieces::new("abcçdefgğhıijklmnoöprsştuüvyzABCÇDEFGĞHIİJKLMNOÖPRSŞTUÜVYZ.,!?:;-".chars().map(String::from).collect())
    }

    #[test]
    fn every_sentence_stands_alone_and_ends() {
        assert_eq!(sentences("Tamam. Alarmı kurdum", &pieces()), ["tamam.", "alarmı kurdum."]);
        assert_eq!(sentences("İyi mi? Işık açık:", &pieces()), ["iyi mi?", "ışık açık."]);
        assert_eq!(sentences("TRT açıldı.", &pieces()), ["TRT açıldı."]);
    }

    #[test]
    fn the_first_words_of_a_long_sentence_stand_alone() {
        let day = "Bugün: on ekip toplantısı, on dört diş doktoru, on beş müşteri görüşmesi, on sekiz spor salonu, on dokuz otuz akşam yemeği annemle.";
        assert_eq!(sentences(day, &pieces()), [
            "bugün: on ekip toplantısı.",
            "on dört diş doktoru, on beş müşteri görüşmesi, on sekiz spor salonu, on dokuz otuz akşam yemeği annemle.",
        ]);
        // nobody waits long for this, and a pause would only be in the way
        for short in ["Tamam, kurdum.", "Ali yarın gelemiyorum, özür dilerim, öbür gün uğrarım yazmış."] {
            assert_eq!(sentences(short, &pieces()).len(), 1, "{short}");
        }
        assert_eq!(sentences("Dolar bugün tam 41,5 lira oldu ve bu hafta hiç düşmedi.", &pieces()).len(), 1);
        for long in ["süt, yumurta, ekmek, ".repeat(30), "süt yumurta ekmek ".repeat(30)] {
            let cut = sentences(&long, &pieces());
            assert!(cut.len() > 2 && cut.iter().all(|sentence| sentence.chars().count() <= LONGEST + 1), "{cut:?}");
        }
    }

    #[test]
    fn foreign_letters_become_turkish_ones() {
        assert_eq!(sentences("WhatsApp'ı açtım 🎉", &pieces()), ["vhatsAppı açtım."]);
        assert!(sentences("  \n ... ", &pieces()).is_empty());
        assert_eq!(passages("Kâğıt I. İnönü’ye “Café” – 🎉 …"), ["kağıt ı. inönü'ye \"cafe\" - ."]);
        assert!(passages("  \n ... ").is_empty());
    }

    #[test]
    fn a_short_sentence_is_not_said_alone() {
        assert_eq!(passages("Tamam. Alarmı yarın sabah yediye kurdum. Başka bir isteğin var mı? Hatırlatayım mı"), [
            "tamam. alarmı yarın sabah yediye kurdum.",
            "başka bir isteğin var mı? hatırlatayım mı.",
        ]);
        assert_eq!(passages("Bitti."), ["bitti."]);
    }

    #[test]
    fn nobody_speaks_longer_than_a_breath() {
        let with_commas = passages(&"önce bunu yaptım, ".repeat(20));
        assert!(with_commas.len() == 2 && with_commas.iter().all(|passage| passage.ends_with("yaptım.") && passage.chars().count() <= LONGEST), "{with_commas:?}");
        let without = passages(&"bunu yaptım ".repeat(20));
        assert!(without.len() == 2 && without.iter().all(|passage| passage.starts_with("bunu ") || passage.starts_with("yaptım ")), "{without:?}");
        assert_eq!(passages(&"a".repeat(200)).len(), 2);
    }
}
