//! How a nous is spelled: `<harness>[@<account>]/<model>[:<effort>]`, or a word for a virtual one.

use std::sync::LazyLock;

use regex::Regex;

use crate::accounts::known::Known;
use crate::harness::spec::{AUTO, Spec, parted};

/// A concrete nous, out of the four things it is. A model whose own name ends as one with an
/// effort does is written with one after it.
pub fn spec(harness: &str, model: &str, account: &str, effort: &str) -> String {
    let at = if account.is_empty() { "" } else { "@" };
    let effort = match effort {
        "" | AUTO if parted(model).1.is_empty() => String::new(),
        "" | AUTO => format!(":{AUTO}"),
        effort => format!(":{effort}"),
    };
    format!("{harness}{at}{account}/{model}{effort}")
}

/// A concrete nous, taken apart.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Parts<'a> {
    pub harness: &'a str,
    pub account: &'a str,
    pub model: &'a str,
    pub effort: &'a str,
}

/// The parts of a nous as it is written down.
pub fn parts(name: &str) -> Parts<'_> {
    let (cli, rest) = name.split_once('/').unwrap_or((name, ""));
    let (harness, account) = cli.split_once('@').unwrap_or((cli, ""));
    let (model, effort) = parted(rest);
    Parts {
        harness,
        account,
        model,
        effort,
    }
}

/// A concrete nous without its effort, or None for one with none to drop.
pub fn bare(name: &str) -> Option<String> {
    let one = name.contains('/').then(|| parts(name))?;
    (!one.effort.is_empty()).then(|| spec(one.harness, one.model, one.account, ""))
}

pub fn is_word(said: &str) -> bool {
    static WORD: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"\A[A-Za-z][A-Za-z0-9_.-]*\z").expect("a pattern"));
    WORD.is_match(said)
}

/// Whether a text can name a virtual nous: a word that is no harness's name.
pub fn is_virtual(known: &Known, name: &str) -> bool {
    is_word(name) && known.named(name).is_none()
}

/// A nous as it is written down: a concrete one in its one spelling, a virtual one's name as it
/// is, and None for a text that is neither.
pub fn reads(known: &Known, said: &str) -> Option<String> {
    let said = said.trim();
    if !said.contains('/') {
        return is_virtual(known, said).then(|| said.to_owned());
    }
    concrete(said, &|name| Some(known.named(name)?.id.clone()))
}

/// A nous as [`reads`] says, or one of a harness there is none of now, by the name it is said by.
pub fn anywhere(known: &Known, said: &str) -> Option<String> {
    let away = || concrete(said.trim(), &|name| is_word(name).then(|| name.to_owned()));
    reads(known, said).or_else(|| said.contains('/').then(away)?)
}

/// Why there is no harness a text names, where that is one of Humanize's own.
pub fn lacks(known: &Known, said: &str) -> Option<String> {
    let harness = said.split(['/', '@']).next().unwrap_or("").trim();
    known.there(harness).err()
}

/// Whether a text is a nous but for its harness, of which there is none now.
pub fn is_away(known: &Known, said: &str) -> bool {
    reads(known, said).is_none() && anywhere(known, said).is_some()
}

/// The one spelling of a concrete nous, `id` saying what a harness of a name is called.
fn concrete(said: &str, id: &dyn Fn(&str) -> Option<String>) -> Option<String> {
    static ROLE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"\A(?:\p{XID_Start}|_)\p{XID_Continue}*\z").expect("a pattern")
    });
    static BRACKETED: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"\[[^\]]*\]").expect("a pattern"));
    // The role an `-a` names is read past, and an `=` in brackets is a model's own.
    let said = match said.split_once('=') {
        Some((role, _)) if role.contains('[') => said,
        Some((role, rest)) => ROLE.is_match(role.trim()).then_some(rest)?,
        None => said,
    };
    if BRACKETED.replace_all(said, "").contains(',') {
        return None;
    }
    let there = |name: &str| Ok(id(name).is_some());
    let one = Spec::read(said, &there).ok()?;
    Some(spec(
        &id(&one.harness)?,
        &one.model,
        &one.provider,
        &one.effort,
    ))
}
