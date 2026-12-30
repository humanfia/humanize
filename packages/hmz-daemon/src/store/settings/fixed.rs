//! What an older Humanize, or a slip of the hand, left in the settings that there is one fix for.

use crate::wire::pyjson::quoted;
use serde_json::{Map, Value, json};

use crate::store::machines::{DRIVERS, is_name};

/// Where the file says how it spells an environment.
pub const SPELLED: &str = "spelling";
/// Since an `@` is written before a saved machine alone. What says no such number was kept before.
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
    if held.get(SPELLED) != Some(&json!(SPELLING)) {
        respell(held);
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

/// Respells every environment a workspace kept before the file said how it spells one.
fn respell(held: &mut Map<String, Value>) {
    let tables: Vec<Value> = ["machines", "runtimes"]
        .iter()
        .filter_map(|one| held.get(*one).cloned())
        .collect();
    let saved = |driver: &str, name: &str| {
        let mut tables = tables.iter();
        is_name(name) && tables.any(|one| one[driver].get(name).is_some())
    };
    let workspaces = held.get_mut("workspaces").and_then(Value::as_object_mut);
    for (_, workspace) in workspaces.into_iter().flatten() {
        let flows = workspace.get_mut("flows").and_then(Value::as_object_mut);
        for (_, flow) in flows.into_iter().flatten() {
            let envs = flow.get_mut("envs").and_then(Value::as_object_mut);
            for (_, spec) in envs.into_iter().flatten() {
                if let Some(said) = spec.as_str() {
                    *spec = json!(respelled(said, &saved));
                }
            }
        }
    }
}

/// An `-e` kept from before an `@` was a saved machine's alone, as `-e` spells it now.
///
/// `ssh@gpu/x` is the machine `gpu` where one is saved, and otherwise the host ssh was handed,
/// `ssh@[gpu]/x`; `docker@local/x` and its like are the driver's own default, `docker/x`, unless a
/// machine is saved as `local`; and `local@/x` is `local/x`.
pub fn respelled(spec: &str, saved: &dyn Fn(&str, &str) -> bool) -> String {
    let said = spec.trim();
    let Some((driver, rest)) = said.split_once('@').filter(|(one, _)| !one.contains('/')) else {
        return spec.to_owned();
    };
    let driver = driver.trim();
    let (machine, at) = match rest.find('/') {
        Some(slash) => rest.split_at(slash),
        None => (rest, ""),
    };
    let machine = machine.trim();
    if driver == "local" && machine.is_empty() && !at.is_empty() {
        return format!("{driver}{at}");
    }
    let old = DRIVERS.contains(&driver) && !machine.is_empty() && !machine.starts_with('[');
    if !old || saved(driver, machine) {
        return spec.to_owned();
    }
    match (driver, machine) {
        ("ssh", _) => format!("{driver}@[{machine}]{at}"),
        (_, "local") => format!("{driver}{at}"),
        _ => spec.to_owned(),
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
