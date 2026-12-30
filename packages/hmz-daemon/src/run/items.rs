//! What `-a`, `-e` and `-p` are given, split into items: any number of occurrences of a flag, each
//! a comma-separated list.

use std::collections::HashSet;
use std::sync::LazyLock;

use crate::wire::pyjson::quoted;
use regex::Regex;

/// The param a run's budget is given under, a limit apiece as `budget.<limit>`.
pub const BUDGET: &str = "budget";

/// What a key is: a param's, or one limit of the budget, or whether one limit is graceful.
const WORD: &str = r"(?:budget\.(?:graceful\.)?)?[A-Za-z_][\w-]*";

fn next_item() -> &'static Regex {
    static NEXT: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(&format!(r"\A\s*{WORD}=")).expect("a pattern"));
    &NEXT
}

/// Whether a text is a key, whole.
pub fn is_key(said: &str) -> bool {
    static KEY: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(&format!(r"\A{WORD}\z")).expect("a pattern"));
    KEY.is_match(said)
}

/// Whether a text is a Python identifier, which a role is.
pub fn is_identifier(said: &str) -> bool {
    let mut chars = said.chars();
    let first = chars
        .next()
        .is_some_and(|one| one == '_' || one.is_alphabetic());
    first && chars.all(|one| one == '_' || one.is_alphanumeric())
}

/// One occurrence of a flag, split at each comma a key and `=` follow, spaces aside. A comma inside
/// `[...]` is never one: a model may carry a `key=value` list of its own there.
fn split(said: &str) -> Vec<&str> {
    let (mut items, mut from) = (Vec::new(), 0);
    for (at, _) in said.match_indices(',') {
        let after = &said[at + 1..];
        let bracket = after.find(['[', ']']);
        let inside = bracket.is_some_and(|one| after[one..].starts_with(']'));
        if at < from || inside || !next_item().is_match(after) {
            continue;
        }
        items.push(&said[from..at]);
        from = at + 1 + (after.len() - after.trim_start().len());
    }
    items.push(&said[from..]);
    items
}

/// Every item of every occurrence of one flag, in the order they were written.
pub fn flag_items<'a>(values: &'a [String], flag: &str) -> Result<Vec<&'a str>, String> {
    let mut items = Vec::new();
    for value in values {
        for item in split(value) {
            if item.trim().is_empty() {
                return Err(format!("{flag} {}: an item is empty", quoted(value)));
            }
            items.push(item);
        }
    }
    Ok(items)
}

/// Every item of a flag that gives roles, with its role, or "" for one that gives none: what comes
/// before the first `=`, where no `[` comes before that.
pub fn role_items<'a>(
    values: &'a [String],
    flag: &str,
    repeated: bool,
) -> Result<Vec<(String, &'a str)>, String> {
    let (mut read, mut roles) = (Vec::new(), HashSet::new());
    for item in flag_items(values, flag)? {
        let role = match item.split_once('=') {
            Some((written, _)) if !written.contains('[') => written.trim(),
            _ => "",
        };
        if !repeated && !role.is_empty() && !roles.insert(role) {
            return Err(format!("{flag}: the role {} is given twice", quoted(role)));
        }
        read.push((role.to_owned(), item));
    }
    Ok(read)
}

/// Every `-p`, the flow's params and the budget's limits alike, by key.
pub fn params(values: &[String]) -> Result<Vec<(String, String)>, String> {
    let mut params: Vec<(String, String)> = Vec::new();
    for item in flag_items(values, "-p")? {
        let read = item.split_once('=').map(|(key, value)| (key.trim(), value));
        let Some((key, value)) = read.filter(|(key, _)| is_key(key)) else {
            return Err(format!("-p {}: expected <key>=<value>", quoted(item)));
        };
        if key == BUDGET {
            let item = quoted(item);
            return Err(format!(
                "-p {item}: a budget is given a limit at a time, as budget.cost=5"
            ));
        }
        if params.iter().any(|one| one.0 == key) {
            return Err(format!("-p: {} is given twice", quoted(key)));
        }
        params.push((key.to_owned(), value.to_owned()));
    }
    Ok(params)
}
