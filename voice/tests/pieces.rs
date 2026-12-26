//! The pieces must be the ones the network was taught with. Compared with the original on every line of a text.
//! DOT_TOKENIZER=<tokenizer.model> DOT_PIECES=<pieces.json> DOT_TEXT=<file> cargo test --features pack -- --ignored
#![cfg(feature = "pack")]

use dot_voice::pieces::Pieces;
use dot_voice::text::sentences;

#[test]
#[ignore = "needs the published weights"]
fn a_text_is_cut_as_the_original_does() {
    let file = |name: &str| std::env::var(name).unwrap_or_else(|_| panic!("{name} is missing"));
    let original = sentencepiece::SentencePieceProcessor::open(file("DOT_TOKENIZER")).expect("the original");
    let pieces = Pieces::new(serde_json::from_slice(&std::fs::read(file("DOT_PIECES")).expect("pieces")).expect("a list"));
    let text = std::fs::read_to_string(file("DOT_TEXT")).expect("a text");
    let (mut same, mut different) = (0, Vec::new());
    for sentence in sentences(&text, &pieces) {
        let expected: Vec<u32> = original.encode(&sentence).expect("pieces").iter().map(|piece| piece.id).collect();
        if pieces.cut(&sentence) == expected { same += 1 } else { different.push(sentence) }
    }
    println!("{same} sentences the same, {} different", different.len());
    assert!(different.is_empty(), "{:?}", &different[..different.len().min(5)]);
}
