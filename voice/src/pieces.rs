//! Cuts a text into the pieces of words the network knows, the way SentencePiece does for a byte pair model.

use std::collections::HashMap;

/// Stands for a space; every word begins with it.
const SPACE: char = '▁';

pub struct Pieces {
    /// A piece and its number. The smaller the number, the earlier it was learned and the earlier it is joined.
    numbers: HashMap<String, u32>,
}

impl Pieces {
    /// The pieces in the order of their numbers.
    pub fn new(pieces: Vec<String>) -> Self {
        Self { numbers: pieces.into_iter().zip(0..).collect() }
    }

    pub fn len(&self) -> usize {
        self.numbers.len()
    }

    pub fn is_empty(&self) -> bool {
        self.numbers.is_empty()
    }

    pub fn knows(&self, letter: char) -> bool {
        letter == ' ' || self.numbers.contains_key(letter.encode_utf8(&mut [0; 4]) as &str)
    }

    /// The numbers of the pieces of a text. Letters nobody taught the network are left out.
    pub fn cut(&self, text: &str) -> Vec<u32> {
        let words = text.split_whitespace().collect::<Vec<_>>().join(&SPACE.to_string());
        if words.is_empty() {
            return Vec::new();
        }
        let mut parts: Vec<String> = std::iter::once(SPACE).chain(words.chars()).map(String::from).collect();
        // the pair that was learned first is joined first, until nothing can be joined
        while let Some((_, at)) = parts.windows(2).enumerate().filter_map(|(at, pair)| Some((self.numbers.get(&pair.concat())?, at))).min() {
            let right = parts.remove(at + 1);
            parts[at].push_str(&right);
        }
        parts.iter().filter_map(|part| self.numbers.get(part).copied()).collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pieces() -> Pieces {
        Pieces::new(["ar", "▁y", "▁yar", "ın", "▁", "y", "a", "r", "ı", "n"].map(String::from).to_vec())
    }

    #[test]
    fn what_was_learned_first_is_joined_first() {
        assert_eq!(pieces().cut("yarın"), [2, 3]);
        assert_eq!(pieces().cut("ay"), [4, 6, 5]);
    }

    #[test]
    fn spaces_count_once_and_unknown_letters_not_at_all() {
        assert_eq!(pieces().cut("  yar   yar "), pieces().cut("yar yar"));
        assert_eq!(pieces().cut("yarq"), [2]);
        assert!(pieces().cut(" ").is_empty());
    }
}
