//! What a slip of the hand left in the settings that there is one fix for.

use crate::wire::pyjson::quoted;
use serde_json::{Map, Value, json};

/// Where the file says how it spells an environment.
pub const SPELLED: &str = "spelling";
/// Since an `@` is written before a saved machine alone.
pub const SPELLING: u64 = 2;

/// The keys the table of an added CLI may have.
const CLI_KEYS: [&str; 3] = ["command", "hosts", "state"];

/// Fixes a reading, and says what of the CLIs added was, a line each.
pub fn fix(held: &mut Map<String, Value>) -> Vec<String> {
    let mut done = Vec::new();
    for (name, entry) in held
        .get_mut("clis")
        .and_then(Value::as_object_mut)
        .into_iter()
        .flatten()
    {
        if let Some(entry) = entry.as_object_mut() {
            mend(name, entry, &mut done);
        }
    }
    done
}

/// Mends what a hand-written CLI has one obvious fix for: a key one slip away from one there is,
/// and one string in place of a list of them. A command is never mended.
fn mend(name: &str, entry: &mut Map<String, Value>, done: &mut Vec<String>) {
    let odd = |key: &&String| !CLI_KEYS.contains(&key.as_str());
    let others: Vec<String> = entry.keys().filter(odd).cloned().collect();
    for key in others {
        let Some(meant) = closest(&key, &CLI_KEYS).filter(|one| !entry.contains_key(*one)) else {
            continue;
        };
        let said = entry.shift_remove(&key).expect("one of its keys");
        entry.insert(meant.to_owned(), said);
        done.push(format!(
            "clis.{name}: {} renamed to {}",
            quoted(&key),
            quoted(meant)
        ));
    }
    for key in ["hosts", "state"] {
        if let Some(one) = entry.get_mut(key)
            && let Some(said) = one.as_str().map(str::to_owned)
        {
            done.push(format!("clis.{name}.{key}: {} made a list", quoted(&said)));
            *one = json!([said]);
        }
    }
}

/// The word most like one, where any is at all: Python's `difflib.get_close_matches` for one, at
/// its own cutoff.
pub fn closest<'a>(word: &str, words: &[&'a str]) -> Option<&'a str> {
    let word: Vec<char> = word.chars().collect();
    let mut best: Option<(f64, &str)> = None;
    for one in words {
        let letters: Vec<char> = one.chars().collect();
        let of = letters.len() + word.len();
        #[expect(clippy::cast_precision_loss, reason = "words are short")]
        let ratio = 2.0 * matched(&letters, &word) as f64 / of as f64;
        if ratio >= 0.6 && best.is_none_or(|best| (ratio, *one) > best) {
            best = Some((ratio, one));
        }
    }
    best.map(|(_, one)| one)
}

/// How many letters two words share, longest run first, then so on either side of it.
fn matched(one: &[char], other: &[char]) -> usize {
    let mut longest = (0, 0, 0);
    for at in 0..one.len() {
        for of in 0..other.len() {
            let run = one[at..].iter().zip(&other[of..]);
            let run = run.take_while(|(one, other)| one == other).count();
            if run > longest.2 {
                longest = (at, of, run);
            }
        }
    }
    let (at, of, run) = longest;
    if run == 0 {
        return 0;
    }
    run + matched(&one[..at], &other[..of]) + matched(&one[at + run..], &other[of + run..])
}
