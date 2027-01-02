//! What is read of the words that name a role, an entry or a flow.

use std::sync::LazyLock;

use regex::Regex;

pub use crate::catalog::names::plain;

/// Whether a word is a Python identifier, which each role of a flow is.
pub fn is_identifier(word: &str) -> bool {
    static WORD: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"^[\p{XID_Start}_]\p{XID_Continue}*$").expect("a pattern"));
    WORD.is_match(word)
}

/// Whether Python takes a character for a space, which four separators are to it alone.
pub fn is_space(one: char) -> bool {
    one.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&one)
}

/// Text without the spaces around it, as Python has them.
pub fn stripped(said: &str) -> &str {
    said.trim_matches(is_space)
}
