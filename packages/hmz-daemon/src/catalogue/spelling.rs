//! One model, however whoever counted its tokens spells it.

use std::sync::LazyLock;

use regex::Regex;

fn pattern(said: &str) -> Regex {
    Regex::new(said).expect("a pattern of this file's")
}

static LISTENING: LazyLock<Regex> = LazyLock::new(|| pattern(r":\d+$"));
/// A window of a million tokens, at which a model is the same model at the same price.
static WINDOW: LazyLock<Regex> = LazyLock::new(|| pattern(r"\[1m\]$"));
/// What a hosted deployment writes in front: `us.anthropic.` of `us.anthropic.claude-opus-5`.
static QUALIFIED: LazyLock<Regex> = LazyLock::new(|| pattern(r"^[a-z]+\."));
/// The cloud a gateway routes a model to, written into its id.
static ROUTED: LazyLock<Regex> = LazyLock::new(|| pattern(r"^(?:bedrock|vertex|azure|aws|gcp)-"));
static LATEST: LazyLock<Regex> = LazyLock::new(|| pattern(r"[-@](?:latest|stable)$"));
static VERSIONED: LazyLock<Regex> = LazyLock::new(|| pattern(r"[-@]v\d+$"));
static DATED: LazyLock<Regex> = LazyLock::new(|| pattern(r"[-@_](?:19|20)\d{2}-?\d{2}-?\d{2}$"));

/// A model cut to the letters and digits two spellings of it share.
pub fn squashed(named: &str) -> String {
    let lower = named.to_lowercase();
    lower
        .chars()
        .filter(|one| matches!(one, 'a'..='z' | '0'..='9'))
        .collect()
}

/// Every way a model might be written in a list, squashed, in the order to look them up in: as
/// said before without what stands in front of it, and with a date before without. So a model
/// listed with its date matches itself, and never a shorter neighbor.
pub fn keys(model: &str) -> Vec<String> {
    let cut = |pattern: &Regex, said: &str| pattern.replace(said, "").into_owned();
    let last = |said: &str| said.rsplit('/').next().unwrap_or("").to_owned();
    // The separators of ASCII are spaces to Python, and not to Rust.
    let said =
        model.trim_matches(|one: char| one.is_whitespace() || ('\x1c'..='\x1f').contains(&one));
    let said = cut(&LISTENING, &said.to_lowercase());
    let unwindowed = cut(&WINDOW, &said);
    let mut tries: Vec<String> = Vec::new();
    for whole in [&said, &last(&said), &unwindowed, &last(&unwindowed)] {
        let bare = cut(&QUALIFIED, &cut(&QUALIFIED, whole));
        for one in [whole, &bare, &cut(&ROUTED, &bare)] {
            let undated = cut(&DATED, &cut(&VERSIONED, &cut(&LATEST, one)));
            for cut in [
                one,
                &cut(&LATEST, one),
                &cut(&VERSIONED, one),
                &cut(&DATED, one),
                &undated,
            ] {
                let key = squashed(cut);
                if !key.is_empty() && !tries.contains(&key) {
                    tries.push(key);
                }
            }
        }
    }
    tries
}
